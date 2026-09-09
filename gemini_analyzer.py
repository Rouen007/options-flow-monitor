import os
import json
import base64
import requests
from typing import Optional, Dict

class GeminiImageAnalyzer:
    """
    通过 Google Gemini 官方 API 解析 FL0WG0D 等推特期权大单截屏图片。
    提取：标的 (Ticker)、看涨/看跌 (Call/Put)、到期日 (Exp)、行权价 (Strike)、
    总金额 (Premium/Size)、订单细节 (Sweep/Split, Spot, Ask/Bid) 及简要观点。
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")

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

    def analyze_image_url(self, image_url: str, tweet_text: str = "") -> Dict:
        try:
            r = requests.get(image_url, timeout=10)
            if r.status_code == 200:
                return self.analyze_image_bytes(r.content, "image/jpeg", tweet_text)
            return {"error": f"下载图片失败: HTTP {r.status_code}"}
        except Exception as e:
            return {"error": f"下载图片异常: {e}"}
