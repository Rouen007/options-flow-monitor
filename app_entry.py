"""Packaged desktop entry point and offline smoke check."""
import os
import sys
from pathlib import Path

if getattr(sys, 'frozen', False):
    root = Path(sys._MEIPASS)
    os.environ['TESSDATA_PREFIX'] = str(root / 'tessdata')
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = str(root / 'ocr' / 'tesseract')

if '--gateway-smoke-test' in sys.argv:
    # Exercise the frozen transport and system proxy without sending a token.
    import asyncio
    import json
    import websockets
    from discord_listener import DiscordGatewayClient

    async def check_gateway():
        async with websockets.connect(
            DiscordGatewayClient.GATEWAY_URL, ping_interval=None,
            open_timeout=15, close_timeout=3,
        ) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            assert hello.get('op') == 10, 'Discord Gateway did not send Hello'
            print('GATEWAY_OK: Discord Hello received through configured transport')

    asyncio.run(check_gateway())
elif '--smoke-test' in sys.argv:
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    from PyQt6.QtWidgets import QApplication
    from PIL import Image
    import pytesseract
    from ui_window import AggregatedOrderCard
    from parser import parse_order_info
    app = QApplication([])
    card = AggregatedOrderCard('TEST', 'CALL')
    assert parse_order_info('$NVDA $500K call')['direction'] == 'CALL'
    pytesseract.image_to_string(Image.new('RGB', (100, 100), 'white'), timeout=15)
    print('SMOKE_OK: Qt, parser, bundled OCR')
else:
    from ui_window import main
    main()
