import re
import json
from typing import Dict, Optional

def parse_order_info(content: str = "", embeds: list = None, ai_data: dict = None) -> Optional[Dict]:
    """
    统一解析提取大单的核心三要素：
    如果无法识别出真实标的 (Ticker) 或权利金，直接返回 None 丢弃，避免显示无用占位脏数据。
    """
    ticker = ""
    premium = ""
    expiration = ""
    direction = "CALL"
    details = ""

    # 1. 优先使用图像 OCR / Gemini AI 解析出来的图表关键要素
    if ai_data and not ai_data.get("error"):
        raw_tick = str(ai_data.get("ticker", "")).replace("$", "").upper().strip()
        if raw_tick and raw_tick != "OPTION" and raw_tick != "UNKNOWN":
            ticker = raw_tick

        prem_raw = str(ai_data.get("premium", "")).strip()
        if prem_raw and prem_raw != "大单":
            premium = prem_raw

        direction = str(ai_data.get("direction", "CALL")).upper().strip()
        strike = str(ai_data.get("strike", "")).strip()
        exp = str(ai_data.get("expiration", "")).strip()
        avg = str(ai_data.get("avg_price", "")).strip()
        
        # 整理到期日/合约形态: 10/09/26 或 2026-10-09
        # 统一把 2026/2027 简化为 26/27，形如 06/17/27
        exp_clean = re.sub(r'20(\d{2})[-/](\d{1,2})[-/](\d{1,2})', r'\2/\3/\1', exp)
        exp_clean = re.sub(r'(\d{1,2})[-/](\d{1,2})[-/]20(\d{2})', r'\1/\2/\3', exp_clean)
        cp_letter = 'C' if 'CALL' in direction else 'P'
        if exp_clean and strike:
            expiration = f"{exp_clean} {strike}{cp_letter}"
        elif exp_clean:
            expiration = f"{exp_clean} {cp_letter}"

        if avg:
            details = f"均价 {avg}"

    # 2. 如果是 Discord AlphaAgent 格式
    if (not ticker or not expiration) and embeds:
        for emb in embeds:
            desc = (emb.get("description") or "").strip()
            title = (emb.get("title") or "").strip()
            full_desc = f"{title}\n{desc}".strip()

            lines = [l.strip() for l in full_desc.split("\n") if l.strip()]
            if lines:
                # 第一行: CAH 250 C 2026-10-16
                line0 = lines[0]
                m_t = re.search(r'([A-Z]{1,5})\s+(\d+(?:\.\d+)?)\s+([CP])\s+(\d{4}-\d{2}-\d{2})', line0)
                if m_t:
                    ticker = m_t.group(1)
                    strike = m_t.group(2)
                    cp = m_t.group(3)
                    exp_date = m_t.group(4)
                    direction = "CALL" if cp == "C" else "PUT"
                    # 2026-10-16 => 10/16/26 250C
                    m_d = re.match(r'20(\d{2})-(\d{2})-(\d{2})', exp_date)
                    if m_d:
                        exp_short = f"{m_d.group(2)}/{m_d.group(3)}/{m_d.group(1)}"
                    else:
                        exp_short = exp_date
                    expiration = f"{exp_short} {strike}{cp}"

                # 第二行: $275K AVG$4.63 38DTE
                if len(lines) > 1:
                    line1 = lines[1]
                    m_prem = re.search(r'(\$\d+(?:\.\d+)?[KMBkmb])', line1)
                    if m_prem and not premium:
                        premium = m_prem.group(1).upper()

                    m_dte = re.search(r'(\d+DTE)', line1)
                    if m_dte and expiration:
                        expiration += f" ({m_dte.group(1)})"

                    m_avg = re.search(r'(AVG\$?\d+(?:\.\d+)?)', line1)
                    if m_avg and not details:
                        details = m_avg.group(1)

    # 3. 兜底纯文本正则（推特正文，如 "$GFS - $534K Call buyer"）
    raw_text = (content or "") + " " + json.dumps(embeds or [], ensure_ascii=False)
    if not ticker:
        m_tick = re.search(r'\$([A-Z]{1,5})\b', raw_text)
        if m_tick:
            ticker = m_tick.group(1)

    if not premium:
        m_mil = re.search(r'\$(\d+(?:\.\d+)?)\s*(?:million|M)\b', raw_text, re.IGNORECASE)
        if m_mil:
            premium = f"${m_mil.group(1)}M"
        else:
            m_k = re.search(r'(\$\d+(?:\.\d+)?\s*[Kk])\b', raw_text)
            if m_k:
                premium = m_k.group(1).replace(" ", "").upper()

    if any(w in raw_text.upper() for w in ["PUT", "卖出", "做空", "SHORT"]):
        direction = "PUT"

    if not expiration:
        m_month = re.search(r'for\s+([A-Za-z]+(?:\s+\d{4})?)', raw_text, re.IGNORECASE)
        if m_month:
            expiration = f"到期: {m_month.group(1)}"
        else:
            expiration = "CALL" if direction == "CALL" else "PUT"

    # 严格过滤：如果没有识别到真实股票代码或没有明确权利金金额，视为无用/噪音数据，直接丢弃
    if not ticker or ticker in ["OPTION", "UNKNOWN", "大单提醒"]:
        return None
    if not premium or premium in ["大额异动", "大单"]:
        return None

    return {
        "ticker": ticker,
        "premium": premium,
        "expiration": expiration,
        "direction": direction,
        "details": details
    }
