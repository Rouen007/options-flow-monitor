import json
import time
import subprocess
import threading
from typing import Callable, Optional, List, Dict
from gemini_analyzer import GeminiImageAnalyzer
from ocr_engine import fetch_and_parse_image
from market_timer import is_market_monitoring_time

OPENCLI_PATH = "/Users/rouen/.npm-global/bin/opencli"

class TwitterFlowgodMonitor:
    def __init__(self, gemini_api_key: str, on_tweet_callback: Callable[[Dict], None], on_status_callback: Optional[Callable[[str], None]] = None, check_interval_sec: int = 60, force_monitor: bool = False):
        self.analyzer = GeminiImageAnalyzer(gemini_api_key)
        self.on_tweet_callback = on_tweet_callback
        self.on_status_callback = on_status_callback
        self.check_interval_sec = check_interval_sec
        self.force_monitor = force_monitor
        self.is_running = False
        self._thread: Optional[threading.Thread] = None
        self.seen_tweet_ids = set()

    def update_key(self, key: str):
        self.analyzer.api_key = key

    def update_force_monitor(self, force: bool):
        self.force_monitor = force

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.is_running = False

    def _notify_status(self, msg: str):
        if self.on_status_callback:
            self.on_status_callback(msg)

    def fetch_recent_tweets(self) -> List[Dict]:
        cmd = [OPENCLI_PATH, "twitter", "tweets", "FL0WG0D", "-f", "json", "--keep-tab", "false", "--window", "background"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            if p.returncode == 0:
                raw_out = p.stdout.strip()
                if "[" in raw_out and "]" in raw_out:
                    start_idx = raw_out.find("[")
                    end_idx = raw_out.rfind("]") + 1
                    return json.loads(raw_out[start_idx:end_idx])
            else:
                self._notify_status(f"Twitter 抓取报错: {p.stderr[:50]}")
        except Exception as e:
            self._notify_status(f"Twitter 轮询异常: {e}")
        return []

    def _poll_loop(self):
        first_run = True
        while self.is_running:
            active, desc = is_market_monitoring_time(self.force_monitor)

            # 首次启动依然拉取最新 10 条展示已有大单，后续若非交易时间则休眠
            if not active and not first_run:
                self._notify_status(f"💤 {desc} 休眠中...")
                # 休眠 60 秒后再次检查
                for _ in range(60):
                    if not self.is_running:
                        break
                    time.sleep(1)
                continue

            tweets = self.fetch_recent_tweets()
            if tweets:
                process_list = reversed(tweets[:10]) if first_run else reversed(tweets)
                for tw in process_list:
                    tid = tw.get("id")
                    if not tid or tid in self.seen_tweet_ids:
                        continue
                    self.seen_tweet_ids.add(tid)

                    text = tw.get("text", "")
                    media_urls = tw.get("media_urls", [])

                    ai_analysis = None
                    if media_urls:
                        ai_analysis = fetch_and_parse_image(media_urls[0])
                        if self.analyzer.api_key and (not ai_analysis or not ai_analysis.get("expiration")):
                            self._notify_status("🤖 Gemini 视觉模型解析中...")
                            gemini_res = self.analyzer.analyze_image_url(media_urls[0], tweet_text=text)
                            if gemini_res and not gemini_res.get("error"):
                                ai_analysis = gemini_res

                    payload = {
                        "source": "twitter",
                        "author": "@FL0WG0D",
                        "text": text,
                        "tweet_id": tid,
                        "url": tw.get("url"),
                        "media_urls": media_urls,
                        "created_at": tw.get("created_at"),
                        "ai_analysis": ai_analysis
                    }
                    self.on_tweet_callback(payload)
                
                if first_run:
                    first_run = False
                    self._notify_status(f"🟢 {desc} 监控中")

            for _ in range(self.check_interval_sec):
                if not self.is_running:
                    break
                time.sleep(1)
