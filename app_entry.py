"""Packaged desktop entry point and offline smoke check."""
import os
import sys
from pathlib import Path

if getattr(sys, 'frozen', False):
    root = Path(sys._MEIPASS)
    os.environ['TESSDATA_PREFIX'] = str(root / 'tessdata')
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = str(root / 'ocr' / 'tesseract')

if '--smoke-test' in sys.argv:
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
