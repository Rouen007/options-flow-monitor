#!/usr/bin/env python3
"""
期权大单异动模拟注入工具 (Options Order Simulation Trigger)
用于测试贴边栏 HUD 弹出气泡和未读角标联动
"""
import json
import os
import sys
import time

def send_mock_order(ticker="NVDA", direction="CALL", premium="$1.8M", expiration="26-10-18", details="$145 CALL"):
    payload = {
        "ticker": ticker,
        "direction": direction,
        "premium": premium,
        "expiration": expiration,
        "details": details
    }
    trigger_path = os.path.expanduser("~/.discord_order_monitor_mock.json")
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    print(f"✅ 模拟异动已发送: {ticker} {direction} {premium} ({expiration} {details})")

if __name__ == "__main__":
    t = sys.argv[1] if len(sys.argv) > 1 else "NVDA"
    d = sys.argv[2] if len(sys.argv) > 2 else "CALL"
    p = sys.argv[3] if len(sys.argv) > 3 else "$1.8M"
    exp = sys.argv[4] if len(sys.argv) > 4 else "26-10-18"
    dtl = sys.argv[5] if len(sys.argv) > 5 else "$145 CALL"
    send_mock_order(ticker=t, direction=d, premium=p, expiration=exp, details=dtl)
