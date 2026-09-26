import re
import requests
from io import BytesIO
from typing import Dict, Optional
from PIL import Image
import pytesseract

def parse_chart_image(image_bytes: bytes, filename_hint: str = "") -> Dict:
    """
    通用 OCR 解析器：
    支持 FlowGod / Bullflow 截屏，以及 黄金蛙🐸 / BubbleSeek 期权预警图片。
    """
    try:
        img = Image.open(BytesIO(image_bytes))
        ocr_text = pytesseract.image_to_string(img, timeout=15)
    except Exception as e:
        return {"error": str(e)}

    ticker = ""
    strike = ""
    direction = "UNKNOWN"
    expiration = ""
    premium = ""
    avg_price = ""

    # 0. 如果文件名带提示，如 "options_alert_CLSK_..."
    if filename_hint:
        m_fn = re.search(r'options_alert_([A-Z]{1,5})_', filename_hint)
        if m_fn:
            ticker = m_fn.group(1)

    # 1. 匹配到期日: 
    # 格式 A: "12/18/2026 (101D)" 或 "12/18/26"
    m_exp_frog = re.search(r'(\d{1,2}/\d{1,2}/\d{2,4})\s*(?:\((\d+D)\))?', ocr_text)
    if m_exp_frog:
        exp_date = re.sub(r"(\d{1,2})/(\d{1,2})/20(\d{2})", r"\1/\2/\3", m_exp_frog.group(1))
        dte = m_exp_frog.group(2)
        expiration = exp_date
        if dte:
            expiration += f" ({dte})"
    # 格式 B: "Exp. 10/09/26"
    m_exp = re.search(r'Exp\.?\s*(\d{1,2}/\d{1,2}/\d{2,4})', ocr_text, re.IGNORECASE)
    if m_exp:
        expiration = re.sub(r"(\d{1,2})/(\d{1,2})/20(\d{2})", r"\1/\2/\3", m_exp.group(1))

    # 2. 匹配标的与方向
    # 格式 A: FlowGod - "MU 1110 Call"
    m_head = re.search(r'([A-Z]{1,5})\s+(\d+(?:\.\d+)?)\s+(Call|Put)', ocr_text, re.IGNORECASE)
    if m_head:
        if not ticker:
            ticker = m_head.group(1).upper()
        strike = m_head.group(2)
        direction = m_head.group(3).upper()

    # 格式 B: 黄金蛙/BubbleSeek 单独的行权价行 "$16"
    if not strike:
        m_strike = re.search(r'^\$(\d+(?:\.\d+)?)\s*$', ocr_text, re.MULTILINE)
        if m_strike:
            strike = m_strike.group(1)

    if not ticker:
        # 寻找大写单独股票代码
        m_t = re.search(r'\b([A-Z]{2,5})\b', ocr_text)
        if m_t and m_t.group(1) not in ["CALL", "PUT", "EXP", "PREM", "OTM", "VOL", "ASK", "BID"]:
            ticker = m_t.group(1)

    if direction == "UNKNOWN":
        types = set(re.findall(r'\b(CALL|PUT)S?\b', ocr_text.upper()))
        if len(types) == 1:
            direction = types.pop()

    # 3. 匹配权利金
    # 格式 A: "$1,061,554" => "$1.06M"
    m_exact_dollar = re.search(r'\$([\d,]{4,12})', ocr_text)
    if m_exact_dollar:
        raw_num = float(m_exact_dollar.group(1).replace(",", ""))
        if raw_num >= 1000000:
            premium = f"${raw_num / 1000000.0:.2f}M"
        elif raw_num >= 1000:
            premium = f"${raw_num / 1000.0:.0f}K"
        else:
            premium = f"${raw_num:.0f}"

    # 格式 B: "Prem: $1.0M"
    if not premium:
        m_prem = re.search(r'Prem(?:ium)?[:\s]*(\$\d+(?:\.\d+)?[KMBkmb])', ocr_text, re.IGNORECASE)
        if m_prem:
            premium = m_prem.group(1).upper()

    # 4. 匹配均价
    m_avg = re.search(r'(?:AVG(?:\s*fill)?|fill)\s*(\$?\d+(?:\.\d+)?)', ocr_text, re.IGNORECASE)
    if m_avg:
        val = m_avg.group(1)
        if not val.startswith("$"):
            val = "$" + val
        avg_price = val

    return {
        "ticker": ticker,
        "strike": strike,
        "direction": direction,
        "expiration": expiration,
        "premium": premium,
        "avg_price": avg_price,
        "raw_ocr": ocr_text[:200]
    }

def fetch_and_parse_image(url: str, filename_hint: str = "") -> Dict:
    try:
        r = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=12)
        if r.status_code == 200:
            return parse_chart_image(r.content, filename_hint=filename_hint)
    except Exception as e:
        return {"error": str(e)}
    return {}
