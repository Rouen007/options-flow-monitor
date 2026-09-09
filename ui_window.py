import sys
import json
import os
import re
import requests
from datetime import datetime, timezone, timedelta
from PyQt6.QtCore import Qt, QPoint, QRect, pyqtSignal, QObject, QTimer
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QScrollArea, QFrame, QPushButton, QLineEdit, QDialog, 
    QFormLayout, QGraphicsDropShadowEffect, QSlider, QCheckBox,
    QSizeGrip
)
from PyQt6.QtGui import QColor, QFont, QCursor

try:
    import objc
    from Cocoa import (
        NSWindowCollectionBehaviorCanJoinAllSpaces,
        NSWindowCollectionBehaviorFullScreenAuxiliary,
        NSWindowCollectionBehaviorMoveToActiveSpace,
        NSScreenSaverWindowLevel,
        NSStatusWindowLevel
    )
    HAS_COCOA = True
except Exception:
    HAS_COCOA = False

from discord_listener import DiscordGatewayClient
from twitter_monitor import TwitterFlowgodMonitor
from parser import parse_order_info
from market_timer import is_market_monitoring_time, get_market_status_text

CONFIG_PATH = os.path.expanduser("~/.discord_order_monitor_config.json")

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "token": "",
        "channel_id": "",
        "filter_keyword": "",
        "opacity": 0.92,
        "gemini_api_key": "",
        "only_market_hours": True,
        "enable_image_ocr": True,
        "width": 345,
        "height": 580
    }

def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class Bridge(QObject):
    new_discord_message = pyqtSignal(dict)
    new_twitter_message = pyqtSignal(dict)
    status_update = pyqtSignal(str)


class SettingsDialog(QDialog):
    def __init__(self, parent=None, config=None):
        super().__init__(parent)
        self.setWindowTitle("大单监控配置")
        self.setFixedWidth(460)
        self.config = config or {}

        # 深色现代风设置面板
        self.setStyleSheet("""
            QDialog {
                background-color: #12141A;
                color: #E2E8F0;
                font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, sans-serif;
            }
            QLabel {
                color: #94A3B8;
                font-size: 12px;
            }
            QLineEdit {
                background-color: #1E222B;
                border: 1px solid #334155;
                border-radius: 6px;
                color: #F8FAFC;
                padding: 6px 10px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #6366F1;
                background-color: #242936;
            }
            QCheckBox {
                color: #E2E8F0;
                font-size: 12px;
                spacing: 6px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid #475569;
                background: #1E222B;
            }
            QCheckBox::indicator:checked {
                background-color: #6366F1;
                border: 1px solid #6366F1;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #334155;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #6366F1;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                width: 14px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 7px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(12)
        self.token_input = QLineEdit(self.config.get("token", ""))
        self.token_input.setPlaceholderText("Discord User Token")
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.channel_input = QLineEdit(self.config.get("channel_id", ""))
        self.channel_input.setPlaceholderText("频道 ID（多个用逗号隔开）")

        self.gemini_key_input = QLineEdit(self.config.get("gemini_api_key", ""))
        self.gemini_key_input.setPlaceholderText("Gemini API Key（用于解析截屏图片）")
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.filter_input = QLineEdit(self.config.get("filter_keyword", ""))
        self.filter_input.setPlaceholderText("过滤股票代码 (如: NVDA, MU, TSLA)")

        self.market_hours_check = QCheckBox("仅交易时段监控（盘前5分至盘后15分，其余休眠）")
        self.market_hours_check.setChecked(self.config.get("only_market_hours", True))

        self.image_ocr_check = QCheckBox("启用图片智能解析（识别 Twitter 截图 / 黄金蛙等带图大单）")
        self.image_ocr_check.setChecked(self.config.get("enable_image_ocr", True))

        current_op = int(self.config.get("opacity", 0.92) * 100)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setValue(current_op)
        self.opacity_val_lbl = QLabel(f"{current_op}%")
        self.opacity_val_lbl.setStyleSheet("color: #6366F1; font-weight: bold;")
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_val_lbl.setText(f"{v}%"))

        op_layout = QHBoxLayout()
        op_layout.addWidget(self.opacity_slider)
        op_layout.addWidget(self.opacity_val_lbl)

        form.addRow("Discord Token:", self.token_input)
        form.addRow("Discord 频道 ID:", self.channel_input)
        form.addRow("Gemini API Key:", self.gemini_key_input)
        form.addRow("标的过滤:", self.filter_input)
        form.addRow("时段策略:", self.market_hours_check)
        form.addRow("图文解析:", self.image_ocr_check)
        form.addRow("窗口透明度:", op_layout)

        layout.addLayout(form)

        hint = QLabel("💡 提示：窗口右下角可直接拖拽缩放大小，支持自由收起/展开，自动记忆。")
        hint.setStyleSheet("color: #64748B; font-size: 11px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        save_btn = QPushButton("保存生效")
        save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366F1, stop:1 #4F46E5);
                color: white;
                padding: 6px 18px;
                border-radius: 6px;
                font-weight: bold;
                border: none;
            }
            QPushButton:hover {
                background: #4F46E5;
            }
        """)
        save_btn.clicked.connect(self.accept)

        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #1E222B;
                color: #94A3B8;
                padding: 6px 14px;
                border-radius: 6px;
                border: 1px solid #334155;
            }
            QPushButton:hover {
                background: #2D3342;
                color: white;
            }
        """)
        cancel_btn.clicked.connect(self.reject)

        btn_box.addStretch()
        btn_box.addWidget(cancel_btn)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)

    def get_data(self):
        return {
            "token": self.token_input.text().strip(),
            "channel_id": self.channel_input.text().strip(),
            "gemini_api_key": self.gemini_key_input.text().strip(),
            "filter_keyword": self.filter_input.text().strip(),
            "only_market_hours": self.market_hours_check.isChecked(),
            "enable_image_ocr": self.image_ocr_check.isChecked(),
            "opacity": self.opacity_slider.value() / 100.0
        }


def normalize_contract_key(s: str) -> str:
    s = re.sub(r'\(.*?\)', '', s)
    s = re.sub(r'(\d{2})[/.-](\d{2})(?:[/.-]\d{2,4})?', r'\1-\2', s)
    return re.sub(r'[\s/\-]', '', s).upper()

def parse_premium_val(p: str) -> float:
    m = re.search(r'(\d+(?:\.\d+)?)\s*([KMBkmb])?', p)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = (m.group(2) or '').upper()
    if unit == 'K': return val * 1000.0
    if unit == 'M': return val * 1000000.0
    if unit == 'B': return val * 1000000000.0
    return val


class AggregatedOrderCard(QFrame):
    """
    极客/量化终极审美卡片：
    - 精致的半透明玻璃态暗色背景
    - 细微的边框与渐变侧条指示 Call/Put
    - 标签化 Source 气泡
    - 等宽金融字体呈现权利金
    """
    def __init__(self, ticker: str, direction: str):
        super().__init__()
        self.ticker = ticker
        self.direction = direction
        self.orders = []
        self.is_collapsed = False

        is_call = "CALL" in direction
        self.badge_color = "#10B981" if is_call else "#F43F5E"  # Emerald vs Rose
        self.border_color = "rgba(16, 185, 129, 0.25)" if is_call else "rgba(244, 63, 94, 0.25)"
        self.badge_text = "CALL" if is_call else "PUT"
        self.dir_bg = "rgba(16, 185, 129, 0.12)" if is_call else "rgba(244, 63, 94, 0.12)"
        
        self.setStyleSheet(f"""
            QFrame#AggCard {{
                background-color: rgba(18, 21, 28, 0.78);
                border: 1px solid rgba(255, 255, 255, 0.07);
                border-left: 3px solid {self.badge_color};
                border-radius: 8px;
            }}
            QFrame#AggCard:hover {{
                background-color: rgba(24, 28, 38, 0.90);
                border: 1px solid rgba(255, 255, 255, 0.14);
                border-left: 3px solid {self.badge_color};
            }}
        """)
        self.setObjectName("AggCard")

        self.card_layout = QVBoxLayout(self)
        self.card_layout.setContentsMargins(6, 4, 6, 4)
        self.card_layout.setSpacing(5)

        # 头部导航栏
        self.header_layout = QHBoxLayout()
        self.header_layout.setSpacing(5)

        self.collapse_btn = QPushButton("▼")
        self.collapse_btn.setFixedSize(16, 16)
        self.collapse_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.collapse_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #64748B;
                border: none;
                font-size: 9px;
                font-weight: bold;
            }
            QPushButton:hover {
                color: #CBD5E1;
            }
        """)
        self.collapse_btn.clicked.connect(self.toggle_collapse)

        # 股票代号
        self.tick_lbl = QLabel(f"${self.ticker}")
        self.tick_lbl.setStyleSheet(f"color: #FFFFFF; font-size: 13px; font-weight: 800; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif; letter-spacing: 0.5px;")

        # 方向胶囊标签
        self.dir_badge = QLabel(self.badge_text)
        self.dir_badge.setStyleSheet(f"background-color: {self.dir_bg}; color: {self.badge_color}; font-size: 9px; font-weight: 700; padding: 1px 5px; border-radius: 4px; border: 1px solid {self.border_color};")

        # 异动频次气泡
        self.count_badge = QLabel("1 笔")
        self.count_badge.setStyleSheet("color: #FBBF24; font-size: 9px; font-weight: 700; background-color: rgba(251, 191, 36, 0.10); padding: 1px 5px; border: 1px solid rgba(251, 191, 36, 0.25); padding: 2px 6px; border-radius: 4px;")

        # 最新成交时间
        self.latest_time_lbl = QLabel("")
        self.latest_time_lbl.setStyleSheet("color: #64748B; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

        self.header_layout.addWidget(self.collapse_btn)
        self.header_layout.addWidget(self.tick_lbl)
        self.header_layout.addWidget(self.dir_badge)
        self.header_layout.addWidget(self.count_badge)
        self.header_layout.addWidget(self.latest_time_lbl)
        self.header_layout.addStretch()

        self.card_layout.addLayout(self.header_layout)

        # 挂载各个订单行的容器
        self.orders_container = QWidget()
        self.orders_rows_layout = QVBoxLayout(self.orders_container)
        self.orders_rows_layout.setContentsMargins(0, 2, 0, 0)
        self.orders_rows_layout.setSpacing(3)

        self.card_layout.addWidget(self.orders_container)

    def toggle_collapse(self):
        self.is_collapsed = not self.is_collapsed
        self.orders_container.setVisible(not self.is_collapsed)
        self.collapse_btn.setText("▶" if self.is_collapsed else "▼")

    def get_latest_time(self) -> str:
        if self.orders:
            return self.orders[0].get("time_str", "")
        return ""

    def get_max_strike(self) -> float:
        strikes = []
        for o in self.orders:
            exp = o.get("expiration", "")
            m = re.search(r'\b(\d+(?:\.\d+)?)[CPcp]\b', exp)
            if m:
                try:
                    strikes.append(float(m.group(1)))
                except ValueError:
                    pass
        return max(strikes) if strikes else 0.0

    def add_order(self, order_item: dict) -> bool:
        new_exp = order_item.get("expiration", "").strip()
        new_prem = order_item.get("premium", "").strip()
        new_key = normalize_contract_key(new_exp)
        new_val = parse_premium_val(new_prem)

        for existing in self.orders:
            exist_key = normalize_contract_key(existing.get("expiration", ""))
            exist_val = parse_premium_val(existing.get("premium", ""))

            if new_key and exist_key and new_key == exist_key:
                val_diff = abs(new_val - exist_val) / max(new_val, exist_val) if max(new_val, exist_val) > 0 else 0
                if val_diff <= 0.30 or not new_val or not exist_val:
                    curr_src = existing.get("source_badge", "")
                    new_src = order_item.get("source_badge", "")
                    if new_src and new_src not in curr_src:
                        existing["source_badge"] = f"{curr_src}+{new_src}"

                    if "(10DTE)" in new_exp or len(new_exp) > len(existing.get("expiration", "")):
                        existing["expiration"] = new_exp
                    if order_item.get("details"):
                        existing["details"] = order_item.get("details")
                    if new_val > exist_val:
                        existing["premium"] = new_prem
                    existing["time_str"] = max(existing.get("time_str", ""), order_item.get("time_str", ""))

                    self.orders.sort(key=lambda x: x.get("time_str", ""), reverse=True)
                    self.refresh_display()
                    return False

        self.orders.insert(0, order_item)
        self.orders.sort(key=lambda x: x.get("time_str", ""), reverse=True)
        self.refresh_display()
        return True

    def refresh_display(self):
        count = len(self.orders)
        self.count_badge.setText(f"{count} 笔异动")

        if self.orders:
            self.latest_time_lbl.setText(self.orders[0].get("time_str", ""))

        while self.orders_rows_layout.count():
            child = self.orders_rows_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        display_orders = self.orders[:5]
        for idx, item in enumerate(display_orders):
            row_frame = QFrame()
            row_frame.setStyleSheet("""
                QFrame {
                    background: rgba(255, 255, 255, 0.025);
                    border: 1px solid rgba(255, 255, 255, 0.035);
                    border-radius: 5px;
                }
                QFrame:hover {
                    background: rgba(255, 255, 255, 0.055);
                    border: 1px solid rgba(255, 255, 255, 0.07);
                }
            """)
            r_layout = QHBoxLayout(row_frame)
            r_layout.setContentsMargins(4, 2, 4, 2)
            r_layout.setSpacing(5)

            # 来源胶囊
            src_tag = item.get("source_badge", "DC")
            if "DC+X" in src_tag:
                src_style = "background: rgba(99, 102, 241, 0.15); color: #818CF8; border: 1px solid rgba(99, 102, 241, 0.3);"
            elif "X" in src_tag:
                src_style = "background: rgba(14, 165, 233, 0.15); color: #38BDF8; border: 1px solid rgba(14, 165, 233, 0.3);"
            else:
                src_style = "background: rgba(99, 102, 241, 0.15); color: #818CF8; border: 1px solid rgba(99, 102, 241, 0.3);"

            src_lbl = QLabel(src_tag)
            src_lbl.setStyleSheet(f"{src_style} font-size: 8px; font-weight: 700; padding: 1px 3px; border-radius: 3px;")

            # 权利金 (等宽金融高亮)
            prem = item.get("premium", "")
            prem_lbl = QLabel(prem)
            prem_lbl.setStyleSheet("color: #FBBF24; font-size: 12px; font-weight: 800; font-family: 'SF Mono', Menlo, Monaco, Consolas, monospace;")

            # 到期日 / 行权价
            exp = item.get("expiration", "")
            exp_lbl = QLabel(exp if exp else self.badge_text)
            exp_lbl.setStyleSheet("color: #E2E8F0; font-size: 11px; font-weight: 500; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

            # 均价 / 细节
            details = item.get("details", "")
            det_lbl = QLabel(details)
            det_lbl.setStyleSheet("color: #94A3B8; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

            # 时间 (仅时分秒)
            time_sub = QLabel(item.get("time_str", "").split(" ")[-1])
            time_sub.setStyleSheet("color: #64748B; font-size: 10px; font-family: 'SF Mono', Menlo, monospace;")

            r_layout.addWidget(src_lbl)
            r_layout.addWidget(time_sub)
            r_layout.addWidget(prem_lbl)
            r_layout.addWidget(exp_lbl)
            if details:
                r_layout.addWidget(det_lbl)
            r_layout.addStretch()

            self.orders_rows_layout.addWidget(row_frame)

        if count > 5:
            more_lbl = QLabel(f"... 还有 {count - 5} 笔历史异动")
            more_lbl.setStyleSheet("color: #475569; font-size: 10px; margin-left: 6px; padding: 2px;")
            self.orders_rows_layout.addWidget(more_lbl)


class FloatingWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.config = load_config()
        self.drag_position = QPoint()
        self.dc_client = None
        self.twitter_client = None

        self.bridge = Bridge()
        self.bridge.new_discord_message.connect(self.handle_incoming_dc)
        self.bridge.new_twitter_message.connect(self.handle_incoming_twitter)
        self.bridge.status_update.connect(self.update_status)
        
        self.seen_message_ids = set()
        self.cards_map = {}
        self.sort_mode = "time"

        self.init_ui()
        self.load_session_messages()
        self.start_monitoring()

        self.market_check_timer = QTimer(self)
        self.market_check_timer.timeout.connect(self.check_market_status)
        self.market_check_timer.start(60000)

    def init_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | 
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        
        init_w = self.config.get("width", 345)
        init_h = self.config.get("height", 580)
        self.setMinimumWidth(300)
        self.setMaximumWidth(500)
        self.resize(init_w, init_h)

        self.setWindowOpacity(self.config.get("opacity", 0.92))

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)

        # 主卡片外框 - 现代化磨砂太空灰
        self.card = QFrame(self)
        self.card.setStyleSheet("""
            QFrame#MainCard {
                background-color: rgba(13, 16, 23, 0.94);
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 14px;
            }
        """)
        self.card.setObjectName("MainCard")

        # 弥散柔和阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setColor(QColor(0, 0, 0, 200))
        shadow.setOffset(0, 6)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(14, 12, 14, 10)
        card_layout.setSpacing(8)

        # 顶部精致标题栏
        title_bar = QHBoxLayout()
        title_bar.setSpacing(8)

        # 脉冲呼吸感状态绿点
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 11px;")

        self.title_lbl = QLabel("OPTIONS FLOW")
        self.title_lbl.setStyleSheet("""
            color: #F8FAFC; 
            font-weight: 800; 
            font-size: 13px; 
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif;
            letter-spacing: 1px;
        """)

        self.status_text = QLabel("初始化...")
        self.status_text.setStyleSheet("color: #64748B; font-size: 11px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;")

        # 模式切换胶囊按钮
        self.sort_btn = QPushButton("⏱ 最新时间")
        self.sort_btn.setFixedHeight(22)
        self.sort_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.sort_btn.setStyleSheet("""
            QPushButton {
                background: rgba(255, 255, 255, 0.05);
                color: #94A3B8;
                border: 1px solid rgba(255, 255, 255, 0.10);
                font-size: 10px;
                font-weight: 600;
                padding: 0 8px;
                border-radius: 11px;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 0.10);
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.18);
            }
        """)
        self.sort_btn.clicked.connect(self.toggle_sort_mode)

        # ⚙️ 设置按钮
        cfg_btn = QPushButton("⚙")
        cfg_btn.setFixedSize(22, 22)
        cfg_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        cfg_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #64748B;
                border: none;
                font-size: 14px;
                border-radius: 11px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.08);
                color: #CBD5E1;
            }
        """)
        cfg_btn.clicked.connect(self.show_settings)

        # ✕ 关闭按钮
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(22, 22)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #64748B;
                border: none;
                font-weight: bold;
                font-size: 11px;
                border-radius: 11px;
            }
            QPushButton:hover {
                background-color: rgba(244, 63, 94, 0.85);
                color: white;
            }
        """)
        close_btn.clicked.connect(self.close)

        title_bar.addWidget(self.status_dot)
        title_bar.addWidget(self.title_lbl)
        title_bar.addWidget(self.status_text)
        title_bar.addStretch()
        title_bar.addWidget(self.sort_btn)
        title_bar.addWidget(cfg_btn)
        title_bar.addWidget(close_btn)

        card_layout.addLayout(title_bar)

        # 滚动区域 (极细隐形滚动条)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                width: 4px;
                background: transparent;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 0.15);
                min-height: 24px;
                border-radius: 2px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(255, 255, 255, 0.30);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self.orders_container = QWidget()
        self.orders_container.setStyleSheet("background: transparent;")
        self.orders_layout = QVBoxLayout(self.orders_container)
        self.orders_layout.setContentsMargins(0, 0, 0, 0)
        self.orders_layout.setSpacing(6)
        self.orders_layout.addStretch()

        self.scroll.setWidget(self.orders_container)
        card_layout.addWidget(self.scroll)

        # 底部状态栏 + 尺寸伸缩拉手
        bottom_bar = QHBoxLayout()
        bottom_bar.setContentsMargins(2, 4, 0, 0)

        self.market_lbl = QLabel(get_market_status_text())
        self.market_lbl.setStyleSheet("color: #475569; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;")

        size_grip = QSizeGrip(self)
        size_grip.setFixedSize(14, 14)
        size_grip.setStyleSheet("background: transparent;")

        bottom_bar.addWidget(self.market_lbl)
        bottom_bar.addStretch()
        bottom_bar.addWidget(size_grip)

        card_layout.addLayout(bottom_bar)
        main_layout.addWidget(self.card)

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.x() + geo.width() - init_w - 20, geo.y() + 40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.config["width"] = self.width()
        self.config["height"] = self.height()
        save_config(self.config)

    def check_market_status(self):
        self.market_lbl.setText(get_market_status_text())
        only_market = self.config.get("only_market_hours", True)
        if self.twitter_client:
            self.twitter_client.update_force_monitor(not only_market)

    def apply_macos_fullscreen_behavior(self):
        if not HAS_COCOA:
            return
        try:
            win_id = int(self.winId())
            ns_view = objc.objc_object(c_void_p=win_id)
            ns_window = ns_view.window()
            if ns_window:
                behavior = (
                    NSWindowCollectionBehaviorCanJoinAllSpaces | 
                    NSWindowCollectionBehaviorFullScreenAuxiliary |
                    NSWindowCollectionBehaviorMoveToActiveSpace
                )
                ns_window.setCollectionBehavior_(behavior)
                ns_window.setLevel_(NSScreenSaverWindowLevel)
                ns_window.orderFrontRegardless()
        except Exception:
            pass

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_position)
            event.accept()

    def show_settings(self):
        dialog = SettingsDialog(self, self.config)
        if dialog.exec():
            new_cfg = dialog.get_data()
            self.config.update(new_cfg)
            save_config(self.config)
            self.setWindowOpacity(self.config.get("opacity", 0.92))
            if self.twitter_client:
                self.twitter_client.update_key(self.config.get("gemini_api_key", ""))
                self.twitter_client.update_force_monitor(not self.config.get("only_market_hours", True))
            self.start_monitoring()

    def load_session_messages(self):
        token = self.config.get("token")
        raw_channels = self.config.get("channel_id", "")
        if not token or not raw_channels:
            return

        channels = [c.strip() for c in raw_channels.replace(",", " ").split() if c.strip()]
        all_msgs = []

        for cid in channels:
            try:
                r = requests.get(
                    f"https://discord.com/api/v9/channels/{cid}/messages?limit=50",
                    headers={"Authorization": token},
                    timeout=5
                )
                if r.status_code == 200:
                    msgs = r.json()
                    all_msgs.extend(msgs)
            except Exception:
                pass

        if not all_msgs:
            return

        all_msgs.sort(key=lambda m: m.get("timestamp", ""))
        for msg in all_msgs:
            self.add_dc_card(msg)

        self.re_sort_cards()

    def start_monitoring(self):
        token = self.config.get("token", "")
        channel_id = self.config.get("channel_id", "")
        if token and channel_id:
            if self.dc_client:
                self.dc_client.stop()
            channels = [c.strip() for c in channel_id.replace(",", " ").split() if c.strip()]
            self.dc_client = DiscordGatewayClient(
                token=token,
                target_channel_ids=channels,
                on_message_callback=lambda msg: self.bridge.new_discord_message.emit(msg),
                on_status_callback=lambda st: self.bridge.status_update.emit(st)
            )
            self.dc_client.start()

        if not self.twitter_client:
            gemini_key = self.config.get("gemini_api_key", "")
            only_market = self.config.get("only_market_hours", True)
            self.twitter_client = TwitterFlowgodMonitor(
                gemini_api_key=gemini_key,
                on_tweet_callback=lambda tw: self.bridge.new_twitter_message.emit(tw),
                on_status_callback=lambda st: self.bridge.status_update.emit(st),
                check_interval_sec=60,
                force_monitor=not only_market
            )
            self.twitter_client.start()

    def update_status(self, text: str):
        self.status_text.setText(text)
        if "🟢" in text or "已连接" in text or "实时监控中" in text or "交易进行中" in text:
            self.status_dot.setStyleSheet("color: #10B981; font-size: 11px;")
        elif "🟡" in text or "重连" in text or "Gemini" in text or "准备" in text:
            self.status_dot.setStyleSheet("color: #FBBF24; font-size: 11px;")
        else:
            self.status_dot.setStyleSheet("color: #64748B; font-size: 11px;")

    def toggle_sort_mode(self):
        if self.sort_mode == "time":
            self.sort_mode = "strike"
            self.sort_btn.setText("🎯 行权价")
            self.sort_btn.setStyleSheet("""
                QPushButton {
                    background: rgba(99, 102, 241, 0.25);
                    color: #818CF8;
                    border: 1px solid rgba(99, 102, 241, 0.45);
                    font-size: 10px;
                    font-weight: 700;
                    padding: 0 8px;
                    border-radius: 11px;
                }
                QPushButton:hover {
                    background: rgba(99, 102, 241, 0.35);
                }
            """)
        else:
            self.sort_mode = "time"
            self.sort_btn.setText("⏱ 最新时间")
            self.sort_btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.05);
                    color: #94A3B8;
                    border: 1px solid rgba(255, 255, 255, 0.10);
                    font-size: 10px;
                    font-weight: 600;
                    padding: 0 8px;
                    border-radius: 11px;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.10);
                    color: #F8FAFC;
                    border: 1px solid rgba(255, 255, 255, 0.18);
                }
            """)
        self.re_sort_cards()

    def re_sort_cards(self):
        cards = list(self.cards_map.values())
        if self.sort_mode == "time":
            cards.sort(key=lambda c: c.get_latest_time(), reverse=True)
        elif self.sort_mode == "strike":
            cards.sort(key=lambda c: c.get_max_strike(), reverse=True)

        for card in cards:
            self.orders_layout.removeWidget(card)
        for card in cards:
            self.orders_layout.addWidget(card)

    def push_aggregated_order(self, parsed: dict, time_str: str, author: str, source_badge: str):
        ticker = parsed.get("ticker", "UNKNOWN")
        direction = parsed.get("direction", "CALL")
        key = (ticker, direction)

        order_item = {
            "time_str": time_str,
            "premium": parsed.get("premium", ""),
            "expiration": parsed.get("expiration", ""),
            "details": parsed.get("details", ""),
            "source_badge": source_badge,
            "author": author
        }

        if key in self.cards_map:
            card = self.cards_map[key]
            card.add_order(order_item)
        else:
            card = AggregatedOrderCard(ticker, direction)
            card.add_order(order_item)
            self.cards_map[key] = card

        self.re_sort_cards()

    def add_dc_card(self, data: dict):
        msg_id = data.get("id")
        if msg_id and msg_id in self.seen_message_ids:
            return
        if msg_id:
            self.seen_message_ids.add(msg_id)

        content = data.get("content", "")
        author = data.get("author", {}).get("username", "Bot")
        embeds = data.get("embeds", [])
        ts_raw = data.get("timestamp")

        if ts_raw:
            try:
                dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                time_str = dt.astimezone().strftime("%m-%d %H:%M:%S")
            except Exception:
                time_str = datetime.now().strftime("%m-%d %H:%M:%S")
        else:
            time_str = datetime.now().strftime("%m-%d %H:%M:%S")

        ai_data = None
        attachments = data.get("attachments", [])
        if self.config.get("enable_image_ocr", True) and not embeds and attachments:
            from ocr_engine import fetch_and_parse_image
            att_url = attachments[0].get("url")
            att_fn = attachments[0].get("filename", "")
            if att_url:
                ai_data = fetch_and_parse_image(att_url, filename_hint=att_fn)

        parsed = parse_order_info(content=content, embeds=embeds, ai_data=ai_data)
        if not parsed:
            return

        filter_kw = self.config.get("filter_keyword", "").strip()
        if filter_kw:
            kws = [k.strip() for k in re.split(r"[,，| ]+", filter_kw) if k.strip()]
            full_search = f"{parsed['ticker']} {parsed['premium']} {parsed['expiration']}"
            if not any(kw.lower() in full_search.lower() for kw in kws):
                return

        self.push_aggregated_order(parsed, time_str, author, source_badge="DC")

    def handle_incoming_dc(self, data: dict):
        self.add_dc_card(data)

    def handle_incoming_twitter(self, data: dict):
        tid = data.get("tweet_id")
        if tid and tid in self.seen_message_ids:
            return
        if tid:
            self.seen_message_ids.add(tid)

        author = data.get("author", "@FL0WG0D")
        text = data.get("text", "")
        ai = data.get("ai_analysis") if self.config.get("enable_image_ocr", True) else None

        raw_tw_time = data.get("created_at", "")
        if raw_tw_time:
            try:
                from email.utils import parsedate_to_datetime
                dt = parsedate_to_datetime(raw_tw_time)
                time_str = dt.astimezone().strftime("%m-%d %H:%M:%S")
            except Exception:
                time_str = datetime.now().strftime("%m-%d %H:%M:%S")
        else:
            time_str = datetime.now().strftime("%m-%d %H:%M:%S")

        parsed = parse_order_info(content=text, ai_data=ai)
        if not parsed:
            return

        filter_kw = self.config.get("filter_keyword", "").strip()
        if filter_kw:
            kws = [k.strip() for k in re.split(r"[,，| ]+", filter_kw) if k.strip()]
            full_search = f"{parsed['ticker']} {parsed['premium']} {parsed['expiration']}"
            if not any(kw.lower() in full_search.lower() for kw in kws):
                return

        self.push_aggregated_order(parsed, time_str, author, source_badge="X")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("全景期权大单监控")
    window = FloatingWindow()
    window.show()
    QTimer.singleShot(100, window.apply_macos_fullscreen_behavior)
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
