"""Canonical values for parsing, display and conservative duplicate detection."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation


def clean_text(value):
    if value is None or isinstance(value, (dict, list, bool)):
        return ''
    text = str(value).strip()
    return '' if text.lower() in ('none', 'null', 'unknown', 'nan') else text


def parse_premium_val(value):
    text = clean_text(value).replace('$', '').strip()
    if not re.fullmatch(r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*[KMBkmb]?', text):
        return 0.0
    match = re.fullmatch(r'([\d,.]+)\s*([KMBkmb]?)', text)
    try:
        amount = Decimal(match[1].replace(',', '')) * {'': 1, 'K': 1000, 'M': 1000000, 'B': 1000000000}[match[2].upper()]
        return float(amount) if amount > 0 else 0.0
    except (InvalidOperation, OverflowError):
        return 0.0


def normalize_contract_key(value):
    text = re.sub(r'\(.*?\)', '', clean_text(value)).strip()
    match = re.fullmatch(r'(\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4})\s+(\d+(?:\.\d+)?)\s*([CP])', text, re.I)
    if not match:
        return ''  # Incomplete contracts must never be fuzzy-merged.
    date = match[1].replace('.', '/').replace('-', '/')
    for fmt in ('%Y/%m/%d', '%m/%d/%Y', '%m/%d/%y'):
        try:
            expiry = datetime.strptime(date, fmt).date().isoformat()
            return f'{expiry}:{Decimal(match[2]).normalize()}:{match[3].upper()}'
        except ValueError:
            continue
    return ''


def same_cross_source_order(a, b):
    """Only exact amount/contract within 120 seconds; no same-source merging."""
    sources_a = set(a.get('source_badge', '').split('+')) - {''}
    sources_b = set(b.get('source_badge', '').split('+')) - {''}
    if not sources_a or not sources_b or sources_a & sources_b:
        return False
    key = normalize_contract_key(a.get('expiration'))
    amount = parse_premium_val(a.get('premium'))
    if a.get('timestamp_known') is False or b.get('timestamp_known') is False:
        return False
    ta, tb = a.get('timestamp'), b.get('timestamp')
    return bool(key and key == normalize_contract_key(b.get('expiration'))
                and amount > 0 and amount == parse_premium_val(b.get('premium'))
                and ta is not None and tb is not None and abs(ta - tb) <= 120)
