import json
import asyncio
import threading
import random
from contextlib import suppress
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
        self.session_id = None
        self.seq = None
        self.resume_url = None
        self._main_task = None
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
            with suppress(RuntimeError):
                self._loop.call_soon_threadsafe(self._cancel_main)

    def _cancel_main(self):
        if self._main_task:
            self._main_task.cancel()

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._main_task = self._loop.create_task(self._connect_gateway())
            self._loop.run_until_complete(self._main_task)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._notify_status(f"连接终止: {type(e).__name__}")
        finally:
            self.is_running = False
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.close()

    async def _connect_gateway(self):
        while self.is_running:
            self._notify_status("正在连接 Discord Gateway...")
            try:
                url = (self.resume_url.rstrip("/") + "/?v=9&encoding=json") if self.session_id and self.resume_url else self.GATEWAY_URL
                async with websockets.connect(url, ping_interval=None, open_timeout=15, close_timeout=3) as ws:
                    heartbeat_task = None
                    try:
                        hello_raw = await asyncio.wait_for(ws.recv(), timeout=15)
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
                        if self.session_id and self.seq is not None:
                            identify_payload = {"op": 6, "d": {"token": self.token, "session_id": self.session_id, "seq": self.seq}}
                        await ws.send(json.dumps(identify_payload))
                        acknowledged = True


                        async def send_heartbeat():
                            nonlocal acknowledged
                            acknowledged = False
                            await ws.send(json.dumps({"op": 1, "d": self.seq}))

                        async def heartbeat_loop():
                            await asyncio.sleep(heartbeat_interval * random.random())
                            while self.is_running:
                                if not acknowledged:
                                    self._notify_status("🟡 心跳未确认，恢复连接中...")
                                    await ws.close(code=4000)
                                    return
                                try:
                                    await send_heartbeat()
                                except Exception:
                                    await ws.close(code=4000)
                                    return
                                await asyncio.sleep(heartbeat_interval)

                        heartbeat_task = asyncio.create_task(heartbeat_loop())

                        while self.is_running:
                            raw_msg = await ws.recv()
                            msg = json.loads(raw_msg)
                            op = msg.get("op")
                            s = msg.get("s")
                            t = msg.get("t")

                            if s is not None:
                                self.seq = s

                            if op == 11:
                                acknowledged = True
                            elif op == 1:
                                await send_heartbeat()
                            elif op == 0 and t == "READY":
                                self.session_id = msg["d"]["session_id"]
                                self.resume_url = msg["d"].get("resume_gateway_url")
                                self._notify_status("🟢 已连接，实时监控中...")
                            elif op == 0 and t == "RESUMED":
                                self._notify_status("🟢 会话已恢复，实时监控中...")
                            elif op == 0 and t == "MESSAGE_CREATE":
                                data = msg.get("d", {})
                                channel_id = str(data.get("channel_id", ""))
                                # 如果未指定频道，或者在目标频道集合中
                                if not self.target_channels or channel_id in self.target_channels:
                                    self.on_message_callback(data)

                            elif op in (7, 9):
                                self._notify_status("🟡 收到重新鉴权信号，重连中...")
                                if op == 9:
                                    if not msg.get("d"):
                                        self.session_id = self.seq = self.resume_url = None
                                        self._notify_status("🟡 会话失效，断线期间消息可能缺失")
                                    await asyncio.sleep(random.uniform(1, 5))
                                break

                    finally:
                        if heartbeat_task:
                            heartbeat_task.cancel()
                            with suppress(asyncio.CancelledError):
                                await heartbeat_task

            except Exception as e:
                code = getattr(getattr(e, 'rcvd', None), 'code', None)
                if code == 4004:
                    self._notify_status("🔴 Discord 鉴权失败，请更新 Token")
                    self.is_running = False
                    return
                if code in (4007, 4009):
                    self.session_id = self.seq = self.resume_url = None
                    self._notify_status("🟡 会话失效，断线期间消息可能缺失")
                self._notify_status(f"🔴 断开 ({type(e).__name__})，5秒后重试...")
                await asyncio.sleep(5)
