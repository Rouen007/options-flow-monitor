import os
import json
import base64
import requests
from typing import Optional, Dict
from model_providers import vision_dispatcher, analyze_option_image

class GeminiImageAnalyzer:
    """
    期权大单截屏多模态解析器。
    默认首选本地 `agy` (Antigravity gemini-3.8-flash-high) 模型，免 API Key 依赖；
    支持扩展至 `codex` 等其他本地模型；
    在配置了 API Key 且本地引擎不可用时平滑降级至 Google REST API。
    """
    def __init__(self, api_key: Optional[str] = None, preferred_provider: str = "agy"):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self.preferred_provider = preferred_provider

    def analyze_image_url(self, image_url: str, tweet_text: str = "") -> Dict:
        # 1. 优先使用本地模型引擎 (agy / codex)
        provider = vision_dispatcher.get_provider(self.preferred_provider)
        if provider.is_available():
            res = provider.analyze_image(image_url, tweet_text=tweet_text)
            if res and not res.get("error"):
                return res

        # 2. 若本地引擎失败或不可用，且配置了 GEMINI_API_KEY，降级使用官方 REST API
        if self.api_key:
            try:
                r = requests.get(image_url, timeout=10)
                if r.status_code == 200:
                    return self.analyze_image_bytes(r.content, "image/jpeg", tweet_text)
                return {"error": f"下载图片失败: HTTP {r.status_code}"}
            except Exception as e:
                return {"error": f"下载图片异常: {e}"}

        return {"error": "本地视觉模型解析失败且未配置后备 GEMINI_API_KEY"}

    def analyze_image_bytes(self, image_bytes: bytes, mime_type: str = "image/jpeg", tweet_text: str = "") -> Dict:
        if not self.api_key:
            return {"error": "未配置 GEMINI_API_KEY"}

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={self.api_key}"
        b64_data = base64.b64encode(image_bytes).decode("utf-8")

        prompt = f"""
这是一张期权大单或衍生品交易截屏，推特附带文字为: "{tweet_text}"。
请从图片中提取出关键的期权大单交易要素，并直接返回 JSON 格式（不要包含任何 markdown 代码块标识如 ```json）：
{{
  "ticker": "标的代码，如 MU, GFS, INTC",
  "direction": "CALL 或 PUT",
  "strike": "行权价，如 110",
  "expiration": "到期日，如 2026-10-09",
  "premium": "总金额，如 $1.0M, $534K",
  "avg_price": "均价或权利金价格，如 $51.59",
  "sentiment": "BULLISH 或 BEARISH",
  "summary": "一句话中文提炼（如：MU 110C 巨单100万美元，看涨买入）"
}}
"""
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": b64_data
                            }
                        }
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "response_mime_type": "application/json"
            }
        }

        try:
            resp = requests.post(url, json=payload, timeout=20)
            if resp.status_code == 200:
                res_json = resp.json()
                text = res_json["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text)
            else:
                return {"error": f"API Error: {resp.status_code} - {resp.text}"}
        except Exception as e:
            return {"error": str(e)}
