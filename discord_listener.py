import json
import asyncio
import threading
from typing import Callable, Optional, List, Union
import websockets

class DiscordGatewayClient:
    """
    轻量级 Discord Gateway 客户端，专门用于通过用户 Token 实时接收指定频道的消息。
    支持同时监控多个频道 (target_channels: list/set/string)。
    支持自动心跳保持、会话恢复与掉线重连。
    """
    GATEWAY_URL = "wss://gateway.discord.gg/?v=9&encoding=json"

    def __init__(self, token: str, target_channel_ids: Union[str, List[str]], on_message_callback: Callable[[dict], None], on_status_callback: Optional[Callable[[str], None]] = None):
        self.token = token.strip()
        if isinstance(target_channel_ids, str):
            # 支持逗号、空格分隔的多个频道
            parts = [c.strip() for c in target_channel_ids.replace(",", " ").split() if c.strip()]
            self.target_channels = set(parts)
        else:
            self.target_channels = set(str(c).strip() for c in target_channel_ids if str(c).strip())

        self.on_message_callback = on_message_callback
        self.on_status_callback = on_status_callback
        self.is_running = False
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def _notify_status(self, msg: str):
        if self.on_status_callback:
            self.on_status_callback(msg)

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.is_running = False
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._connect_gateway())
        except Exception as e:
            self._notify_status(f"连接终止: {e}")
        finally:
            self._loop.close()

    async def _connect_gateway(self):
        while self.is_running:
            self._notify_status("正在连接 Discord Gateway...")
            try:
                async with websockets.connect(self.GATEWAY_URL, ping_interval=None) as ws:
                    seq = None
                    heartbeat_task = None
                    try:
                        hello_raw = await ws.recv()
                        hello = json.loads(hello_raw)
                        if hello.get("op") != 10:
                            self._notify_status("接收握手失败，重新尝试")
                            await asyncio.sleep(3)
                            continue

                        interval_ms = hello["d"]["heartbeat_interval"]
                        heartbeat_interval = interval_ms / 1000.0

                        identify_payload = {
                            "op": 2,
                            "d": {
                                "token": self.token,
                                "capabilities": 8189,
                                "properties": {
                                    "os": "Mac OS X",
                                    "browser": "Discord Client",
                                    "release_channel": "stable",
                                    "client_version": "1.0.9168",
                                    "os_version": "23.6.0",
                                    "os_arch": "x64"
                                },
                                "presence": {
                                    "status": "online",
                                    "since": 0,
                                    "activities": [],
                                    "afk": False
                                }
                            }
                        }
                        await ws.send(json.dumps(identify_payload))

                        async def heartbeat_loop():
                            nonlocal seq
                            while self.is_running:
                                await asyncio.sleep(heartbeat_interval)
                                try:
                                    await ws.send(json.dumps({"op": 1, "d": seq}))
                                except Exception:
                                    break

                        heartbeat_task = asyncio.create_task(heartbeat_loop())
                        self._notify_status("🟢 已连接，实时监控中...")

                        while self.is_running:
                            raw_msg = await ws.recv()
                            msg = json.loads(raw_msg)
                            op = msg.get("op")
                            s = msg.get("s")
                            t = msg.get("t")

                            if s is not None:
                                seq = s

                            if op == 0 and t == "MESSAGE_CREATE":
                                data = msg.get("d", {})
                                channel_id = str(data.get("channel_id", ""))
                                # 如果未指定频道，或者在目标频道集合中
                                if not self.target_channels or channel_id in self.target_channels:
                                    self.on_message_callback(data)

                            elif op in (7, 9):
                                self._notify_status("🟡 收到重新鉴权信号，重连中...")
                                break

                    finally:
                        if heartbeat_task:
                            heartbeat_task.cancel()

            except Exception as e:
                self._notify_status(f"🔴 断开 ({type(e).__name__})，5秒后重试...")
                await asyncio.sleep(5)
