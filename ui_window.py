import sys
import json
import os
import re
import requests
from concurrent.futures import ThreadPoolExecutor
from order_utils import same_cross_source_order
from datetime import datetime, timezone, timedelta, time as dt_time
from zoneinfo import ZoneInfo
from PyQt6.QtCore import Qt, QPoint, QRect, QRectF, pyqtSignal, QObject, QTimer, QPropertyAnimation, QEvent
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QScrollArea, QFrame, QPushButton, QLineEdit, QDialog, 
    QFormLayout, QGraphicsDropShadowEffect, QSlider, QCheckBox,
    QSizeGrip, QGridLayout, QSizePolicy, QComboBox
)
from PyQt6.QtGui import QColor, QFont, QCursor, QPixmap, QPainter, QPainterPath, QPen

def get_asset_path(filename: str) -> str:
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            p = os.path.join(sys._MEIPASS, "assets", filename)
            if os.path.exists(p):
                return p
        p2 = os.path.join(os.path.dirname(sys.executable), "assets", filename)
        if os.path.exists(p2):
            return p2
        p3 = os.path.join(os.path.dirname(sys.executable), "..", "Resources", "assets", filename)
        if os.path.exists(p3):
            return p3
    base = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(base, "assets", filename)
    if os.path.exists(p):
        return p
    return ""

try:
    import objc
    from ctypes import c_void_p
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
NY_TZ = ZoneInfo("America/New_York")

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
        "enable_twitter": True,
        "twitter_interval": 45,
        "theme": "dark",
        "fixed_expanded": False,
        "vision_provider": "agy",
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
    prepared_discord_message = pyqtSignal(dict)


class SettingsDialog(QDialog):
    def __init__(self, parent=None, config=None):
        super().__init__(parent)
        self.setWindowTitle("大单监控配置")
        self.setFixedWidth(460)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Dialog)
        self.setModal(True)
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

        self.vision_combo = QComboBox()
        self.vision_combo.addItem("agy (本地 Antigravity 视觉模型 · 推荐)", "agy")
        self.vision_combo.addItem("codex (本地 OpenAI Codex CLI 模型)", "codex")
        cur_prov = self.config.get("vision_provider", "agy")
        idx = self.vision_combo.findData(cur_prov)
        if idx >= 0:
            self.vision_combo.setCurrentIndex(idx)

        self.gemini_key_input = QLineEdit(self.config.get("gemini_api_key", ""))
        self.gemini_key_input.setPlaceholderText("可选后备 Gemini API Key（默认优先使用本地模型）")
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.filter_input = QLineEdit(self.config.get("filter_keyword", ""))
        self.filter_input.setPlaceholderText("过滤股票代码 (如: NVDA, MU, TSLA)")

        self.market_hours_check = QCheckBox("仅交易时段监控（盘前5分至盘后15分，其余休眠）")
        self.market_hours_check.setChecked(self.config.get("only_market_hours", True))

        self.image_ocr_check = QCheckBox("启用图片智能解析（识别 Twitter 截图 / 黄金蛙等带图大单）")
        self.image_ocr_check.setChecked(self.config.get("enable_image_ocr", True))

        self.twitter_check = QCheckBox("启用 X / Twitter 异动监控 (@FL0WG0D · opencli)")
        self.twitter_check.setChecked(self.config.get("enable_twitter", True))

        self.theme_check = QCheckBox("深色奇犽模式 (取消勾选即切换为高亮银白模式)")
        self.theme_check.setChecked(self.config.get("theme", "dark") == "dark")

        self.fixed_expanded_check = QCheckBox("固定展开常驻（不自动收起为贴边条）")
        self.fixed_expanded_check.setChecked(self.config.get("fixed_expanded", False))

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
        form.addRow("视觉解析引擎:", self.vision_combo)
        form.addRow("Gemini Key (后备):", self.gemini_key_input)
        form.addRow("标的过滤:", self.filter_input)
        form.addRow("时段策略:", self.market_hours_check)
        form.addRow("图文解析:", self.image_ocr_check)
        form.addRow("X / Twitter:", self.twitter_check)
        form.addRow("黑白模式:", self.theme_check)
        form.addRow("展开模式:", self.fixed_expanded_check)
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
            "enable_twitter": self.twitter_check.isChecked(),
            "vision_provider": self.vision_combo.currentData() or "agy",
            "theme": "dark" if self.theme_check.isChecked() else "light",
            "fixed_expanded": self.fixed_expanded_check.isChecked(),
            "opacity": self.opacity_slider.value() / 100.0
        }

    def center_on_screen(self):
        screen = self.screen() or (self.parent().screen() if self.parent() else QApplication.primaryScreen())
        if screen:
            geo = screen.availableGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
            self.move(x, y)

    def showEvent(self, event):
        super().showEvent(event)
        self.center_on_screen()
        if HAS_COCOA:
            def _apply():
                try:
                    win_id = int(self.winId())
                    ns_view = objc.objc_object(c_void_p=win_id)
                    ns_window = ns_view.window()
                    if ns_window:
                        behavior = (
                            NSWindowCollectionBehaviorCanJoinAllSpaces | 
                            NSWindowCollectionBehaviorFullScreenAuxiliary
                        )
                        ns_window.setCollectionBehavior_(behavior)
                        ns_window.setLevel_(NSScreenSaverWindowLevel + 10)
                        ns_window.setHidesOnDeactivate_(False)
                        ns_window.orderFrontRegardless()
                        ns_window.makeKeyAndOrderFront_(None)
                except Exception:
                    pass
            QTimer.singleShot(0, _apply)
            QTimer.singleShot(40, _apply)




class KilluaBackgroundCard(QFrame):
    """
    奇犽主题专属底图容器：
    - 渲染黑曜石（深色）或极简银白（浅色）底色
    - 在背景中以柔和半透明（18%~22%）渲染奇犽与电芒水墨/图表水印底图
    - 外层叠加抗锯齿圆角电光外框
    """
    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self.setObjectName("MainCard")
        self.theme = theme
        self._dark_pixmap = None
        self._light_pixmap = None
        self.setStyleSheet("QFrame#MainCard { background: transparent; border: none; }")
        self._load_images()

    def _load_images(self):
        dark_file = get_asset_path("killua_dark.jpg")
        light_file = get_asset_path("killua_light.jpg")
        if dark_file and os.path.exists(dark_file):
            self._dark_pixmap = QPixmap(dark_file)
        if light_file and os.path.exists(light_file):
            self._light_pixmap = QPixmap(light_file)

    def set_theme(self, theme: str):
        self.theme = theme
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        
        rect = QRectF(self.rect())
        radius = 14.0
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip_path)
        
        # 1. 底色
        if self.theme == "light":
            painter.fillRect(rect, QColor("#F8FAFC"))
            pixmap = self._light_pixmap
            img_opacity = 0.22
            border_color = QColor(2, 132, 199, 90) # Electric Sky Blue
        else:
            painter.fillRect(rect, QColor("#07090E"))
            pixmap = self._dark_pixmap
            img_opacity = 0.20
            border_color = QColor(0, 240, 255, 65) # Electric Cyan
            
        # 2. 奇犽专属水印底图
        if pixmap and not pixmap.isNull():
            painter.save()
            painter.setOpacity(img_opacity)
            scaled = pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) / 2
            y = (self.height() - scaled.height()) / 2
            painter.drawPixmap(int(x), int(y), scaled)
            painter.restore()
            
        # 3. 外层发光边框
        painter.setClipping(False)
        pen = QPen(border_color, 1.5)
        painter.setPen(pen)
        painter.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)


class AggregatedOrderCard(QFrame):
    """
    极客/量化终极审美卡片：
    - 精致的半透明玻璃态暗色/浅色背景
    - 细微的边框与渐变侧条指示 Call/Put
    - 标签化 Source 气泡
    - 等宽金融字体呈现权利金
    """
    def __init__(self, ticker: str, direction: str, theme: str = "dark"):
        super().__init__()
        self.ticker = ticker
        self.direction = direction
        self.orders = []
        self.is_collapsed = False
        self.theme = theme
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

        # 方向胶囊标签
        self.dir_badge = QLabel("")

        # 异动频次气泡
        self.count_badge = QLabel("1 笔")

        # 最新成交时间
        self.latest_time_lbl = QLabel("")
        self.latest_time_lbl.setToolTip("最新成交时间 (美东 ET)")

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
        self.apply_theme_style()

    def set_theme(self, theme: str):
        self.theme = theme
        self.apply_theme_style()
        self.refresh_display()

    def apply_theme_style(self):
        is_call = "CALL" in self.direction
        is_dark = self.theme == "dark"
        
        if is_call:
            self.badge_color = "#10B981" if is_dark else "#059669"
            self.dir_bg = "rgba(16, 185, 129, 0.16)" if is_dark else "rgba(16, 185, 129, 0.12)"
            self.border_color = "rgba(16, 185, 129, 0.45)" if is_dark else "rgba(16, 185, 129, 0.35)"
        elif "PUT" in self.direction:
            self.badge_color = "#FF0055" if is_dark else "#E11D48"
            self.dir_bg = "rgba(255, 0, 85, 0.16)" if is_dark else "rgba(225, 29, 72, 0.12)"
            self.border_color = "rgba(255, 0, 85, 0.45)" if is_dark else "rgba(225, 29, 72, 0.35)"
        else:
            self.badge_color = "#94A3B8"
            self.dir_bg = "rgba(148, 163, 184, 0.15)"
            self.border_color = "rgba(148, 163, 184, 0.35)"

        self.badge_text = f"⚡ {self.direction}" if self.direction in ("CALL", "PUT") else "未知"

        if is_dark:
            self.setStyleSheet(f"""
                QFrame#AggCard {{
                    background-color: rgba(7, 9, 14, 0.78);
                    border: 1px solid rgba(0, 240, 255, 0.12);
                    border-left: 3px solid {self.badge_color};
                    border-radius: 8px;
                }}
                QFrame#AggCard:hover {{
                    background-color: rgba(13, 17, 26, 0.90);
                    border: 1px solid rgba(0, 240, 255, 0.28);
                    border-left: 3px solid {self.badge_color};
                }}
            """)
            self.tick_lbl.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 800; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif; letter-spacing: 0.5px;")
            self.count_badge.setStyleSheet("color: #FCEE0A; font-size: 9px; font-weight: 700; background-color: rgba(252, 238, 10, 0.12); padding: 1px 5px; border: 1px solid rgba(252, 238, 10, 0.30); border-radius: 4px;")
            self.latest_time_lbl.setStyleSheet("color: #64748B; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")
        else:
            self.setStyleSheet(f"""
                QFrame#AggCard {{
                    background-color: rgba(255, 255, 255, 0.86);
                    border: 1px solid rgba(0, 0, 0, 0.08);
                    border-left: 3px solid {self.badge_color};
                    border-radius: 8px;
                }}
                QFrame#AggCard:hover {{
                    background-color: rgba(255, 255, 255, 0.96);
                    border: 1px solid rgba(0, 0, 0, 0.16);
                    border-left: 3px solid {self.badge_color};
                }}
            """)
            self.tick_lbl.setStyleSheet("color: #0F172A; font-size: 13px; font-weight: 800; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif; letter-spacing: 0.5px;")
            self.count_badge.setStyleSheet("color: #B45309; font-size: 9px; font-weight: 700; background-color: rgba(245, 158, 11, 0.14); padding: 1px 5px; border: 1px solid rgba(245, 158, 11, 0.30); border-radius: 4px;")
            self.latest_time_lbl.setStyleSheet("color: #64748B; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

        self.dir_badge.setText(self.badge_text)
        self.dir_badge.setStyleSheet(f"background-color: {self.dir_bg}; color: {self.badge_color}; font-size: 9px; font-weight: 700; padding: 1px 5px; border-radius: 4px; border: 1px solid {self.border_color};")

    def toggle_collapse(self):
        self.is_collapsed = not self.is_collapsed
        self.orders_container.setVisible(not self.is_collapsed)
        self.collapse_btn.setText("▶" if self.is_collapsed else "▼")

    def get_latest_time(self) -> float:
        if self.orders:
            return self.orders[0].get("timestamp", 0)
        return 0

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
        for existing in self.orders:
            if same_cross_source_order(existing, order_item):
                existing["source_badge"] += "+" + order_item["source_badge"]
                if order_item.get("details"):
                    existing["details"] = order_item["details"]
                if order_item["timestamp"] > existing["timestamp"]:
                    existing["time_str"] = order_item["time_str"]
                    existing["timestamp"] = order_item["timestamp"]
                self.orders.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
                self.refresh_display()
                return False

        self.orders.insert(0, order_item)
        self.orders.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
        self.refresh_display()
        return True

    def refresh_display(self):
        count = len(self.orders)
        self.count_badge.setText(f"{count} 笔异动")

        if self.orders:
            self.latest_time_lbl.setText(self.orders[0].get("time_str", ""))
            self.latest_time_lbl.setToolTip("最新成交时间 (美东 ET)")

        while self.orders_rows_layout.count():
            child = self.orders_rows_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        is_dark = self.theme == "dark"
        row_bg = "rgba(255, 255, 255, 0.025)" if is_dark else "rgba(0, 0, 0, 0.025)"
        row_border = "rgba(255, 255, 255, 0.035)" if is_dark else "rgba(0, 0, 0, 0.05)"
        row_hover = "rgba(255, 255, 255, 0.055)" if is_dark else "rgba(0, 0, 0, 0.055)"
        prem_color = "#FCEE0A" if is_dark else "#D97706"
        exp_color = "#E2E8F0" if is_dark else "#1E293B"
        det_color = "#94A3B8" if is_dark else "#64748B"
        time_color = "#64748B" if is_dark else "#94A3B8"

        display_orders = self.orders[:5]
        for idx, item in enumerate(display_orders):
            row_frame = QFrame()
            row_frame.setObjectName("OrderRow")
            row_frame.setStyleSheet(f"""
                QFrame#OrderRow {{
                    background: {row_bg};
                    border: 1px solid {row_border};
                    border-radius: 5px;
                }}
                QFrame#OrderRow:hover {{
                    background: {row_hover};
                }}
            """)
            r_layout = QGridLayout(row_frame)
            r_layout.setContentsMargins(4, 2, 4, 2)
            r_layout.setHorizontalSpacing(6)
            r_layout.setVerticalSpacing(3)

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
            prem_lbl.setStyleSheet(f"color: {prem_color}; font-size: 12px; font-weight: 800; font-family: 'SF Mono', Menlo, Monaco, Consolas, monospace;")

            # 到期日 / 行权价
            exp = item.get("expiration", "")
            compact_exp = re.sub(r'\s*\((\d+)D(?:TE)?\)', r' · \1D', exp)
            exp_lbl = QLabel(compact_exp if compact_exp else self.badge_text)
            exp_lbl.setWordWrap(True)
            exp_lbl.setMinimumWidth(0)
            exp_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            exp_lbl.setToolTip(exp)
            exp_lbl.setStyleSheet(f"color: {exp_color}; font-size: 11px; font-weight: 500; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

            # 均价 / 细节
            details = re.sub(r"(?:均价|AVG)\s*[:：]?\s*\$?\s*(\d+(?:\.\d+)?)", r"AVG $\1", item.get("details", ""), flags=re.I)
            det_lbl = QLabel(details)
            det_lbl.setWordWrap(True)
            det_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            det_lbl.setStyleSheet(f"color: {det_color}; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Text', sans-serif;")

            # 时间 (仅时分秒，美东时间)
            time_sub = QLabel(item.get("time_str", "").split(" ")[-1])
            time_sub.setStyleSheet(f"color: {time_color}; font-size: 10px; font-family: 'SF Mono', Menlo, monospace;")
            time_sub.setToolTip(f"美东时间 (ET): {item.get('time_str', '')}")

            # Two compact lines keep amounts aligned and avoid horizontal overflow.
            r_layout.addWidget(src_lbl, 0, 0, alignment=Qt.AlignmentFlag.AlignLeft)
            r_layout.addWidget(time_sub, 0, 1, alignment=Qt.AlignmentFlag.AlignLeft)
            r_layout.addWidget(prem_lbl, 0, 2, alignment=Qt.AlignmentFlag.AlignRight)
            r_layout.addWidget(exp_lbl, 1, 0, 1, 2)
            if details:
                r_layout.addWidget(det_lbl, 1, 2)
            r_layout.setColumnStretch(1, 1)

            self.orders_rows_layout.addWidget(row_frame)

        if count > 5:
            more_lbl = QLabel(f"... 还有 {count - 5} 笔历史异动")
            more_lbl.setStyleSheet("color: #475569; font-size: 10px; margin-left: 6px; padding: 2px;")
            self.orders_rows_layout.addWidget(more_lbl)

    def prune_before(self, cutoff: float):
        self.orders = [o for o in self.orders if o.get("timestamp", 0) >= cutoff]
        if self.orders:
            self.orders.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
            self.refresh_display()
        return not self.orders


class ToastPopup(QWidget):
    """
    奇犽·揍敌客『神速·电光石火』HUD Toast：
    - 位于折叠贴边条正左侧，不抢占键盘/输入焦点
    - 具备全屏穿透能力（NSPanel + Layer 27+）
    - 暗夜黑曜石底色 (#07090E) + 疾风迅雷电芒光晕（CALL: 极光冰电蓝 #00F0FF / PUT: 暗杀血刃红 #FF0055）
    - 闪电徽标 ⚡ + 银发白锐利字体 + 高压雷光金数额 (#FCEE0A)
    - 10 秒后平滑淡出；鼠标悬停暂停计时；点击直接展开主监控面板
    """
    def __init__(self, parent_window, parsed: dict, time_str: str, source_badge: str = "DC"):
        super().__init__()
        self.parent_window = parent_window
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool |
            Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        
        self.card = QFrame(self)
        direction = parsed.get("direction", "CALL").upper()
        ticker = parsed.get("ticker", "UNKNOWN")
        is_call = "CALL" in direction
        
        self.theme = getattr(parent_window, "theme", "dark")
        is_dark = self.theme == "dark"
        
        # 方向色系：CALL 经典生机绿 / PUT 暗杀血刃红
        if is_call:
            dir_color = "#10B981" if is_dark else "#059669"
            dir_bg = "rgba(16, 185, 129, 0.16)" if is_dark else "rgba(16, 185, 129, 0.12)"
            border_glow = "#10B981" if is_dark else "#059669"
            aura_color = QColor(16, 185, 129, 130)
            badge_icon = "⚡ CALL"
        else:
            dir_color = "#FF0055" if is_dark else "#E11D48"
            dir_bg = "rgba(255, 0, 85, 0.16)" if is_dark else "rgba(225, 29, 72, 0.12)"
            border_glow = "#FF0055" if is_dark else "#E11D48"
            aura_color = QColor(255, 0, 85, 130)
            badge_icon = "⚡ PUT"

        card_bg = "#07090E" if is_dark else "#FFFFFF"
        ticker_color = "#FFFFFF" if is_dark else "#0F172A"
        exp_color = "#7DD3FC" if is_dark else "#0284C7"
        prem_color = "#FCEE0A" if is_dark else "#D97706"
        dtl_color = "#CBD5E1" if is_dark else "#475569"
        time_color = "#64748B" if is_dark else "#94A3B8"
        src_bg = "rgba(255, 255, 255, 0.08)" if is_dark else "rgba(0, 0, 0, 0.05)"
        src_color = "#94A3B8" if is_dark else "#64748B"
        src_border = "rgba(255, 255, 255, 0.15)" if is_dark else "rgba(0, 0, 0, 0.12)"
        
        self.card.setStyleSheet(f"""
            QFrame {{
                background-color: {card_bg};
                border: 1.5px solid {border_glow};
                border-radius: 9px;
            }}
        """)
        
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(12, 8, 12, 8)
        card_layout.setSpacing(4)
        
        # 行 1: 闪电方向胶囊、白发银光标的、到期日、来源徽标
        row1 = QHBoxLayout()
        row1.setSpacing(7)
        
        dir_lbl = QLabel(badge_icon)
        dir_lbl.setStyleSheet(f"""
            background: {dir_bg};
            color: {dir_color};
            font-weight: 800;
            font-size: 11px;
            border-radius: 4px;
            padding: 1px 5px;
            border: 1px solid {dir_color};
            letter-spacing: 0.5px;
        """)
        
        display_ticker = ticker if ticker.startswith("$") else f"${ticker}"
        ticker_lbl = QLabel(display_ticker)
        ticker_lbl.setStyleSheet(f"""
            color: {ticker_color};
            font-weight: 800;
            font-size: 14px;
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif;
            letter-spacing: 0.5px;
        """)
        
        exp = parsed.get("expiration", "")
        exp_lbl = QLabel(f"EXP {exp}" if exp and not exp.startswith("EXP") else exp)
        exp_lbl.setStyleSheet(f"color: {exp_color}; font-size: 11px; font-weight: 600; font-family: -apple-system, BlinkMacSystemFont, sans-serif;")
        
        row1.addWidget(dir_lbl)
        row1.addWidget(ticker_lbl)
        if exp:
            row1.addWidget(exp_lbl)
        row1.addStretch()
        
        src_lbl = QLabel(f"⚡ {source_badge}")
        src_lbl.setStyleSheet(f"""
            background: {src_bg};
            color: {src_color};
            font-size: 9px;
            font-weight: 700;
            padding: 1px 5px;
            border-radius: 4px;
            border: 1px solid {src_border};
        """)
        row1.addWidget(src_lbl)
        
        # 行 2: 高压雷芒金数额、行权明细、时间
        row2 = QHBoxLayout()
        row2.setSpacing(7)
        
        prem = parsed.get("premium", "")
        prem_lbl = QLabel(f"💰 {prem}" if prem and not prem.startswith("💰") else prem)
        prem_lbl.setStyleSheet(f"""
            color: {prem_color};
            font-weight: 800;
            font-size: 13px;
            font-family: 'SF Mono', Menlo, Consolas, monospace;
            letter-spacing: 0.3px;
        """)
        
        dtl = parsed.get("details", "")
        dtl_lbl = QLabel(dtl if dtl else "")
        dtl_lbl.setStyleSheet(f"color: {dtl_color}; font-size: 11px; font-weight: 500;")
        
        row2.addWidget(prem_lbl)
        if dtl:
            row2.addWidget(dtl_lbl)
        row2.addStretch()
        
        time_part = time_str.split(" ")[-1] if " " in time_str else time_str
        time_lbl = QLabel(time_part)
        time_lbl.setStyleSheet(f"color: {time_color}; font-size: 10px; font-family: 'SF Mono', Menlo, monospace;")
        row2.addWidget(time_lbl)
        
        card_layout.addLayout(row1)
        card_layout.addLayout(row2)
        main_layout.addWidget(self.card)
        
        # 阴影光晕
        shadow = QGraphicsDropShadowEffect(self)
        if is_dark:
            shadow.setBlurRadius(22)
            shadow.setColor(aura_color)
            shadow.setOffset(0, 0)
        else:
            shadow.setBlurRadius(16)
            shadow.setColor(QColor(0, 0, 0, 50))
            shadow.setOffset(0, 4)
        self.card.setGraphicsEffect(shadow)
        
        self.setFixedSize(290, 72)
        self.setWindowOpacity(0.97)
        self.position_near_parent()
        
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.fade_out)
        self.timer.start()

    def position_near_parent(self):
        screen = self.parent_window.screen()
        if not screen:
            screen = QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        
        x = self.parent_window.x() - self.width() - 8
        if x < geo.left():
            x = geo.right() - 28 - self.width() - 8
        y = max(geo.top() + 8, min(self.parent_window.y(), geo.bottom() - self.height() - 8))
        self.move(x, y)

    def showEvent(self, event):
        super().showEvent(event)
        if HAS_COCOA:
            def _apply():
                try:
                    win_id = int(self.winId())
                    ns_view = objc.objc_object(c_void_p=win_id)
                    ns_window = ns_view.window()
                    if ns_window:
                        behavior = (
                            NSWindowCollectionBehaviorCanJoinAllSpaces | 
                            NSWindowCollectionBehaviorFullScreenAuxiliary
                        )
                        ns_window.setCollectionBehavior_(behavior)
                        ns_window.setLevel_(NSScreenSaverWindowLevel + 2)
                        ns_window.setHidesOnDeactivate_(False)
                        ns_window.orderFrontRegardless()
                except Exception:
                    pass
            QTimer.singleShot(20, _apply)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.timer.stop()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.timer.start(2500)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.parent_window.expand_panel()
            self.close()
        super().mousePressEvent(event)

    def fade_out(self):
        self.anim = QPropertyAnimation(self, b"windowOpacity")
        self.anim.setDuration(300)
        self.anim.setStartValue(self.windowOpacity())
        self.anim.setEndValue(0.0)
        self.anim.finished.connect(self.close)
        self.anim.start()


class FloatingWindow(QWidget):

    def __init__(self):
        super().__init__()
        self.config = load_config()
        self.theme = self.config.get("theme", "dark")
        self._pinned = self.config.get("fixed_expanded", False)
        self._compact = False
        self._changing_geometry = False
        self._settings_open = False
        self._unread = 0
        self._dragging = False
        self._closing = False
        self._active_toast = None
        self._workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="discord-images")
        self._history_workers = ThreadPoolExecutor(max_workers=1, thread_name_prefix="discord-history")
        self._pending_ids = set()
        self._generation = 0
        self.drag_position = QPoint()
        self.dc_client = None
        self.twitter_client = None

        self.bridge = Bridge()
        self.bridge.new_discord_message.connect(self.handle_incoming_dc)
        self.bridge.prepared_discord_message.connect(self.finish_dc_message)
        self.bridge.new_twitter_message.connect(self.handle_incoming_twitter)
        self.bridge.status_update.connect(self.update_status)
        
        self.seen_message_ids = set()
        self.cards_map = {}
        self.sort_mode = "time"

        self.init_ui()
        self._expand_timer = QTimer(self)
        self._expand_timer.setSingleShot(True)
        self._expand_timer.setInterval(300)
        self._expand_timer.timeout.connect(self._expand_if_hovered)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(800)
        self._collapse_timer.timeout.connect(self._collapse_if_outside)
        # Inactive native macOS windows may miss Qt enter/leave events.
        # Query only local cursor coordinates; never activates the window.
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(80)
        self._hover_timer.timeout.connect(self.check_cursor_hover)
        self._hover_timer.start()
        # 启动贴边状态与监控服务：启动时先完整展示 4 秒让用户看到监控就绪，随后若鼠标未在面板内再自动收起
        if not self._pinned:
            QTimer.singleShot(4000, self._collapse_if_outside)
        self.start_monitoring()

        self.market_check_timer = QTimer(self)
        self.market_check_timer.timeout.connect(self.check_market_status)
        self.market_check_timer.start(60000)

        self.mock_timer = QTimer(self)
        self.mock_timer.timeout.connect(self._check_mock_trigger)
        self.mock_timer.start(500)


    def init_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | 
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        
        init_w = self.config.get("width", 345)
        init_h = self.config.get("height", 580)
        self.setMinimumWidth(300)
        self.setMaximumWidth(500)
        self.resize(init_w, init_h)

        self.setWindowOpacity(1.0)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)

        # 主卡片外框 - 奇犽主题专属底图容器
        self.card = KilluaBackgroundCard(self, theme=self.theme)

        # 弥散柔和阴影
        self.card_shadow = QGraphicsDropShadowEffect(self)
        self.card_shadow.setBlurRadius(28)
        if self.theme == "dark":
            self.card_shadow.setColor(QColor(0, 0, 0, 220))
        else:
            self.card_shadow.setColor(QColor(15, 23, 42, 50))
        self.card_shadow.setOffset(0, 6)
        self.card.setGraphicsEffect(self.card_shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(14, 12, 14, 10)
        card_layout.setSpacing(8)

        # 顶部精致标题栏
        title_bar = QHBoxLayout()
        title_bar.setSpacing(8)

        # 脉冲呼吸感状态电光点
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"color: {'#00F0FF' if self.theme == 'dark' else '#0284C7'}; font-size: 11px;")

        self.title_lbl = QLabel("⚡ FLOW")
        self.title_lbl.setStyleSheet(f"""
            color: {'#00F0FF' if self.theme == 'dark' else '#0284C7'}; 
            font-weight: 800; 
            font-size: 13px; 
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif;
            letter-spacing: 1px;
        """)

        self.status_text = QLabel("初始化...")
        self.status_text.setMinimumWidth(0)
        self.status_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_text.setStyleSheet("color: #64748B; font-size: 11px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;")

        # 模式切换胶囊按钮
        self.sort_btn = QPushButton("⏱ 最新时间")
        self.sort_btn.setFixedHeight(22)
        self.sort_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        sort_bg = "rgba(255, 255, 255, 0.05)" if self.theme == "dark" else "rgba(0, 0, 0, 0.05)"
        sort_border = "rgba(255, 255, 255, 0.10)" if self.theme == "dark" else "rgba(0, 0, 0, 0.10)"
        sort_color = "#94A3B8" if self.theme == "dark" else "#475569"
        self.sort_btn.setStyleSheet(f"""
            QPushButton {{
                background: {sort_bg};
                color: {sort_color};
                border: 1px solid {sort_border};
                font-size: 10px;
                font-weight: 600;
                padding: 0 8px;
                border-radius: 11px;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 0.10);
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.18);
            }}
        """)
        self.sort_btn.clicked.connect(self.toggle_sort_mode)

        # ☀️ / 🌙 黑白主题快捷切换
        self.theme_btn = QPushButton("☀️" if self.theme == "dark" else "🌙")
        self.theme_btn.setFixedSize(22, 22)
        self.theme_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.theme_btn.setToolTip("切换黑白模式 (深色/浅色奇犽)")
        self.theme_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                font-size: 12px;
                border-radius: 11px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
            }
        """)
        self.theme_btn.clicked.connect(self.toggle_theme)

        # 📌 / ◇ 固定展开常驻按钮
        self.pin_btn = QPushButton("📌" if self._pinned else "◇")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self._pinned)
        self.pin_btn.setFixedSize(22, 22)
        self.pin_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.pin_btn.setToolTip("固定展开常驻桌面 (不自动收起)")
        self.pin_btn.setStyleSheet("""
            QPushButton {
                color: #94A3B8;
                background: transparent;
                border: 0;
                font-size: 12px;
                border-radius: 11px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.08);
            }
            QPushButton:checked {
                color: #FBBF24;
            }
        """)
        self.pin_btn.toggled.connect(self.set_pinned)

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
        close_btn.clicked.connect(self.quit_app)

        title_bar.addWidget(self.status_dot)
        title_bar.addWidget(self.title_lbl)
        title_bar.addWidget(self.status_text)
        title_bar.addStretch()
        title_bar.addWidget(self.sort_btn)
        title_bar.addWidget(self.theme_btn)
        title_bar.addWidget(self.pin_btn)
        title_bar.addWidget(cfg_btn)
        title_bar.addWidget(close_btn)

        card_layout.addLayout(title_bar)

        # 滚动区域 (极细隐形滚动条)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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
        self.edge_label = QLabel("⚡\nF\nL\nO\nW\n·\n0", self)
        self.edge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edge_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.edge_label.setStyleSheet("""
            background: #07090E;
            color: #00F0FF;
            border: 1.5px solid rgba(0, 240, 255, 0.55);
            border-radius: 8px;
            font-size: 10px;
            font-weight: 800;
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif;
        """)
        self.edge_label.hide()
        self.unread_dot = QLabel(self.edge_label)
        self.unread_dot.setGeometry(18, 5, 7, 7)
        self.unread_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.unread_dot.setStyleSheet("background: #FF0055; border: 0; border-radius: 3.5px;")
        self.unread_dot.hide()

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.x() + geo.width() - init_w - 20, geo.y() + 40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, '_compact', False) or getattr(self, '_changing_geometry', False):
            return
        self.config["width"] = self.width()
        self.config["height"] = self.height()
        save_config(self.config)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(50, self.apply_macos_fullscreen_behavior)



    def set_pinned(self, pinned):
        self._pinned = pinned
        self.pin_btn.setText("📌" if pinned else "◇")
        self.pin_btn.setChecked(pinned)
        self.config["fixed_expanded"] = pinned
        save_config(self.config)
        if not pinned and not self.underMouse():
            self._collapse_timer.start()

    def toggle_theme(self):
        new_theme = "light" if self.theme == "dark" else "dark"
        self.apply_theme(new_theme)

    def apply_theme(self, theme: str):
        self.theme = theme
        self.config["theme"] = theme
        save_config(self.config)

        is_dark = theme == "dark"

        if hasattr(self, 'theme_btn'):
            self.theme_btn.setText("☀️" if is_dark else "🌙")

        if hasattr(self, 'card') and hasattr(self.card, 'set_theme'):
            self.card.set_theme(theme)

        if hasattr(self, 'card_shadow'):
            if is_dark:
                self.card_shadow.setColor(QColor(0, 0, 0, 220))
            else:
                self.card_shadow.setColor(QColor(15, 23, 42, 50))

        if hasattr(self, 'title_lbl'):
            self.title_lbl.setStyleSheet(f"color: {'#00F0FF' if is_dark else '#0284C7'}; font-weight: 800; font-size: 13px; font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif; letter-spacing: 1px;")

        if hasattr(self, 'status_dot'):
            self.status_dot.setStyleSheet(f"color: {'#00F0FF' if is_dark else '#0284C7'}; font-size: 11px;")

        if hasattr(self, 'sort_btn') and self.sort_mode == "time":
            sort_bg = "rgba(255, 255, 255, 0.05)" if is_dark else "rgba(0, 0, 0, 0.05)"
            sort_border = "rgba(255, 255, 255, 0.10)" if is_dark else "rgba(0, 0, 0, 0.10)"
            sort_color = "#94A3B8" if is_dark else "#475569"
            self.sort_btn.setStyleSheet(f"QPushButton {{ background: {sort_bg}; color: {sort_color}; border: 1px solid {sort_border}; font-size: 10px; font-weight: 600; padding: 0 8px; border-radius: 11px; }}")

        if hasattr(self, 'market_lbl'):
            self.market_lbl.setStyleSheet(f"color: {'#475569' if is_dark else '#64748B'}; font-size: 10px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;")

        if hasattr(self, 'edge_label'):
            self.update_edge_label()

        for card in self.cards_map.values():
            card.set_theme(theme)

    def enterEvent(self, event):
        super().enterEvent(event)
        if not hasattr(self, '_expand_timer'):
            return
        self.check_cursor_hover()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if not hasattr(self, '_expand_timer'):
            return
        self.check_cursor_hover()

    def cursor_inside_panel(self):
        # Global logical coordinates include the transparent window margins.
        return self.frameGeometry().contains(QCursor.pos())

    def check_cursor_hover(self):
        if self._closing or not self.isVisible() or self._changing_geometry:
            return
        if self._settings_open or self._dragging:
            self._expand_timer.stop()
            self._collapse_timer.stop()
            return
        if self.cursor_inside_panel():
            self._collapse_timer.stop()
            if self._compact and not self._expand_timer.isActive():
                self._expand_timer.start()
        else:
            self._expand_timer.stop()
            if not self._compact and not self._pinned and not self._collapse_timer.isActive():
                self._collapse_timer.start()

    def _expand_if_hovered(self):
        if self.cursor_inside_panel() and not self._settings_open:
            self.expand_panel()

    def _collapse_if_outside(self):
        if not self.cursor_inside_panel() and not self._dragging:
            self.collapse_panel()

    def update_edge_label(self):
        count_str = str(self._unread) if self._unread < 100 else "99+"
        self.edge_label.setText(f"⚡\nF\nL\nO\nW\n·\n{count_str}")
        self.unread_dot.setVisible(self._unread > 0)
        is_dark = getattr(self, "theme", "dark") == "dark"
        edge_bg = "#07090E" if is_dark else "#F8FAFC"
        edge_color = "#00F0FF" if is_dark else "#0284C7"
        if self._unread > 0:
            border_color = "#00F0FF" if is_dark else "#0284C7"
        else:
            border_color = "rgba(0, 240, 255, 0.45)" if is_dark else "rgba(2, 132, 199, 0.45)"
        self.edge_label.setStyleSheet(f"""
            background: {edge_bg};
            color: {edge_color};
            border: 1.5px solid {border_color};
            border-radius: 8px;
            font-size: 10px;
            font-weight: 800;
            font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif;
        """)

    def collapse_panel(self):
        if self._compact or self._pinned or self._settings_open or self._closing:
            return
        geo = self.screen().availableGeometry()
        self._changing_geometry = True
        self._compact = True
        self.card.hide()
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.setMinimumSize(0, 0)
        self.setMaximumSize(28, 128)
        self.resize(28, 128)
        y = max(geo.top(), min(self.y(), geo.bottom() - 127))
        self.move(geo.right() - 27, y)
        self.edge_label.setGeometry(0, 0, 28, 128)
        self.update_edge_label()
        self.edge_label.show()
        self._changing_geometry = False
        self._expand_timer.stop()
        self._collapse_timer.stop()
        QTimer.singleShot(20, self.apply_macos_fullscreen_behavior)

    def expand_panel(self):
        if self._dragging:
            return
        self._closing = False
        if not self._compact:
            self.apply_macos_fullscreen_behavior()
            self.activateWindow()
            self.raise_()
            return
        geo = self.screen().availableGeometry()
        self._changing_geometry = True
        self.edge_label.hide()
        self.setMaximumSize(500, 16777215)
        self.setMinimumSize(300, 0)
        self.layout().setContentsMargins(10, 10, 10, 10)
        self.card.show()
        width = max(300, min(500, self.config.get('width', 345)))
        height = min(geo.height(), self.config.get('height', 580))
        self.resize(width, height)
        self.move(geo.right() - width + 1, max(geo.top(), min(self.y(), geo.bottom() - height + 1)))
        self._compact = False
        self._unread = 0
        self.update_edge_label()
        self._changing_geometry = False
        self._expand_timer.stop()
        self._collapse_timer.stop()
        QTimer.singleShot(20, self.apply_macos_fullscreen_behavior)
        self.activateWindow()
        self.raise_()
        if getattr(self, '_active_toast', None):
            try:
                self._active_toast.close()
            except Exception:
                pass
            self._active_toast = None




    def check_market_status(self):
        self.market_lbl.setText(get_market_status_text())
        self.prune_retained_orders()
        active = self.monitoring_allowed()
        if active != getattr(self, '_monitor_active', None):
            self.start_monitoring()

    def monitoring_allowed(self):
        return not self._closing and is_market_monitoring_time(
            not self.config.get('only_market_hours', True))[0]

    def retention_cutoff(self):
        now = datetime.now(NY_TZ)
        active = is_market_monitoring_time(
            not self.config.get('only_market_hours', True))[0]
        session_date = now.date()
        if now.time() < dt_time(9, 25):
            session_date -= timedelta(days=1)
            while session_date.weekday() >= 5:
                session_date -= timedelta(days=1)
        previous = session_date - timedelta(days=1)
        while previous.weekday() >= 5:
            previous -= timedelta(days=1)
        keep_from = previous if active else session_date
        return datetime.combine(keep_from, dt_time.min, tzinfo=NY_TZ).timestamp()

    def prune_retained_orders(self):
        cutoff = self.retention_cutoff()
        empty = [key for key, card in self.cards_map.items() if card.prune_before(cutoff)]
        for key in empty:
            card = self.cards_map.pop(key)
            self.orders_layout.removeWidget(card)
            card.deleteLater()
        self.re_sort_cards()

    def apply_macos_fullscreen_behavior(self, target_widget=None):
        if not HAS_COCOA:
            return
        try:
            target = target_widget or self
            win_id = int(target.winId())
            ns_view = objc.objc_object(c_void_p=win_id)
            ns_window = ns_view.window()
            if ns_window:
                # CanJoinAllSpaces + FullScreenAuxiliary allows the window to float over full-screen apps in all Spaces.
                behavior = (
                    NSWindowCollectionBehaviorCanJoinAllSpaces | 
                    NSWindowCollectionBehaviorFullScreenAuxiliary
                )
                ns_window.setCollectionBehavior_(behavior)
                if hasattr(ns_window, 'setFloatingPanel_'):
                    ns_window.setFloatingPanel_(True)
                level = (NSScreenSaverWindowLevel + 2)
                ns_window.setLevel_(level)
                ns_window.setHidesOnDeactivate_(False)
                ns_window.orderFrontRegardless()
        except Exception as e:
            print(f"[OptionsFlowMonitor] Failed to apply macOS fullscreen behavior: {e}", file=sys.stderr)



    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._compact:
                self.expand_panel()
                event.accept()
                return
            self._dragging = True
            self._expand_timer.stop()
            self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint() - self.drag_position
            if self._compact:
                geo = self.screen().availableGeometry()
                pos.setX(geo.right() - self.width() + 1)
                pos.setY(max(geo.top(), min(pos.y(), geo.bottom() - self.height() + 1)))
            self.move(pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._dragging = False
        if self._compact and self.underMouse():
            self._expand_timer.start()
        super().mouseReleaseEvent(event)

    def show_settings(self):
        self._settings_open = True
        self._collapse_timer.stop()
        self._expand_timer.stop()
        dialog = SettingsDialog(self, self.config)
        dialog.center_on_screen()
        if dialog.exec():
            new_cfg = dialog.get_data()
            theme_changed = new_cfg.get("theme") != self.theme
            pinned_changed = new_cfg.get("fixed_expanded") != self._pinned
            self.config.update(new_cfg)
            save_config(self.config)
            self.setWindowOpacity(self.config.get("opacity", 0.92))
            if theme_changed:
                self.apply_theme(new_cfg.get("theme", "dark"))
            if pinned_changed:
                self.set_pinned(new_cfg.get("fixed_expanded", False))
            if self.twitter_client:
                self.twitter_client.enable_image_ocr = self.config.get("enable_image_ocr", True)
                self.twitter_client.update_key(self.config.get("gemini_api_key", ""))
                self.twitter_client.update_provider(self.config.get("vision_provider", "agy"))
                self.twitter_client.update_force_monitor(not self.config.get("only_market_hours", True))
            self.start_monitoring()
        self._settings_open = False
        if not self._pinned and not self.underMouse():
            self._collapse_timer.start()

    def load_session_messages(self, startup=False):
        # A single explicit history read is allowed at launch (or when the
        # monitoring window opens).  It is not a background refresh loop.
        if not startup and not self.monitoring_allowed():
            return
        self._history_workers.submit(self._fetch_session_messages, dict(self.config), self._generation)

    def _fetch_session_messages(self, config, generation):
        token = config.get("token")
        raw_channels = config.get("channel_id", "")
        if not token or not raw_channels:
            return

        channels = [c.strip() for c in raw_channels.replace(",", " ").split() if c.strip()]
        all_msgs = []

        for cid in channels:
            if self._closing or generation != self._generation:
                return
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
            if self._closing:
                break
            msg['_generation'] = generation
            msg['_history_load'] = True
            try:
                if msg.get('timestamp') and datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).timestamp() < self.retention_cutoff():
                    continue
            except (TypeError, ValueError):
                pass
            self.bridge.new_discord_message.emit(msg)

    def start_monitoring(self):
        token = self.config.get("token", "")
        channel_id = self.config.get("channel_id", "")
        self._generation += 1
        if self.dc_client:
            self.dc_client.stop()
            self.dc_client = None
        if self.twitter_client:
            self.twitter_client.stop()
            self.twitter_client = None
        self._monitor_active = self.monitoring_allowed()
        if not self._monitor_active:
            self.load_session_messages(startup=True)
            self.update_status('💤 非监控时段 · 已暂停')
            return
        if token and channel_id:
            channels = [c.strip() for c in channel_id.replace(",", " ").split() if c.strip()]
            self.dc_client = DiscordGatewayClient(
                token=token,
                target_channel_ids=channels,
                on_message_callback=lambda msg, generation=self._generation: self.bridge.new_discord_message.emit(dict(msg, _generation=generation)),
                on_status_callback=lambda st: self.bridge.status_update.emit(st)
            )
            self.dc_client.start()

        if self.config.get("enable_twitter", True):
            try:
                self.twitter_client = TwitterFlowgodMonitor(
                    gemini_api_key=self.config.get("gemini_api_key", ""),
                    on_tweet_callback=lambda tw: self.bridge.new_twitter_message.emit(tw),
                    on_status_callback=lambda st: self.bridge.status_update.emit(st),
                    check_interval_sec=self.config.get("twitter_interval", 45),
                    force_monitor=not self.config.get("only_market_hours", True),
                    enable_image_ocr=self.config.get("enable_image_ocr", True),
                    preferred_provider=self.config.get("vision_provider", "agy")
                )
                self.twitter_client.start()
            except Exception as e:
                print(f"[OptionsFlowMonitor] Failed to start Twitter monitor: {e}", file=sys.stderr)

        self.load_session_messages(startup=True)

    def update_status(self, text: str):
        if not self.monitoring_allowed():
            text = '💤 非监控时段 · 已暂停'
        self.status_text.setText(text)
        self.status_text.setToolTip(text)
        if "🟢" in text or "已连接" in text or "实时监控中" in text or "交易进行中" in text or "监控中" in text:
            self.status_dot.setStyleSheet("color: #00F0FF; font-size: 11px;")
        elif "🟡" in text or "重连" in text or "Gemini" in text or "准备" in text:
            self.status_dot.setStyleSheet("color: #FCEE0A; font-size: 11px;")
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
            self.orders_layout.insertWidget(self.orders_layout.count() - 1, card)

    def push_aggregated_order(self, parsed: dict, time_str: str, author: str, source_badge: str, timestamp=None):
        ticker = parsed.get("ticker", "UNKNOWN")
        direction = parsed.get("direction", "CALL")
        key = (ticker, direction)

        order_item = {
            "timestamp": timestamp if timestamp is not None else datetime.now(NY_TZ).timestamp(),
            "timestamp_known": timestamp is not None,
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
            card = AggregatedOrderCard(ticker, direction, theme=self.theme)
            card.add_order(order_item)
            self.cards_map[key] = card

        self.re_sort_cards()

    def show_toast_popup(self, parsed: dict, time_str: str, source_badge: str = "DC"):
        if not self._compact or self._closing:
            return
        try:
            if getattr(self, '_active_toast', None):
                try:
                    self._active_toast.close()
                except Exception:
                    pass
            self._active_toast = ToastPopup(self, parsed, time_str, source_badge)
            self._active_toast.show()
        except Exception as e:
            print(f"[OptionsFlowMonitor] Failed to show toast: {e}", file=sys.stderr)

    def inject_mock_order(self, ticker="NVDA", direction="CALL", premium="$1.5M", expiration="26-10-18", details="$145 CALL"):
        parsed = {
            "ticker": str(ticker).upper(),
            "direction": str(direction).upper(),
            "premium": str(premium),
            "expiration": str(expiration),
            "details": str(details)
        }
        time_str = datetime.now(NY_TZ).strftime("%m-%d %H:%M:%S")
        if self._compact:
            self._unread += 1
            self.update_edge_label()
            self.show_toast_popup(parsed, time_str, source_badge="MOCK")
        self.push_aggregated_order(parsed, time_str, "Simulator", source_badge="MOCK")

    def _check_mock_trigger(self):
        trigger_path = os.path.expanduser("~/.discord_order_monitor_mock.json")
        if os.path.exists(trigger_path):
            try:
                with open(trigger_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                os.remove(trigger_path)
                if isinstance(data, list):
                    for item in data:
                        self.inject_mock_order(**item)
                elif isinstance(data, dict):
                    self.inject_mock_order(**data)
            except Exception as e:
                try:
                    os.remove(trigger_path)
                except Exception:
                    pass

    def add_dc_card(self, data: dict):
        msg_id = ('DC', data.get('id'))
        if (not self.monitoring_allowed() and not data.get('_history_load')) or data.get('_generation', self._generation) != self._generation:
            return
        if msg_id in self.seen_message_ids or msg_id in self._pending_ids:
            return
        self._pending_ids.add(msg_id)
        self._workers.submit(self._prepare_dc_message, dict(data), dict(self.config), self._generation)

    def _prepare_dc_message(self, data, config, generation):
        try:
            if self._closing or generation != self._generation:
                return
            attachments = data.get('attachments') or []
            if config.get('enable_image_ocr', True) and not data.get('embeds') and attachments:
                from ocr_engine import fetch_and_parse_image
                att = attachments[0]
                if att.get('url'):
                    data['_ai_data'] = fetch_and_parse_image(att['url'], filename_hint=att.get('filename', ''))
        except Exception as exc:
            data['_ai_data'] = {'error': type(exc).__name__}
        data['_generation'] = generation
        if not self._closing:
            self.bridge.prepared_discord_message.emit(data)

    def finish_dc_message(self, data: dict):
        msg_id = ('DC', data.get('id'))
        self._pending_ids.discard(msg_id)
        if (not self.monitoring_allowed() and not data.get('_history_load')) or data.get('_generation') != self._generation:
            return
        content = data.get("content", "")
        author = data.get("author", {}).get("username", "Bot")
        embeds = data.get("embeds", [])
        ts_raw = data.get("timestamp")
        timestamp = None

        if ts_raw:
            try:
                dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                timestamp = dt.timestamp()
                time_str = dt.astimezone(NY_TZ).strftime("%m-%d %H:%M:%S")
            except Exception:
                time_str = datetime.now(NY_TZ).strftime("%m-%d %H:%M:%S")
        else:
            time_str = datetime.now(NY_TZ).strftime("%m-%d %H:%M:%S")

        ai_data = data.get('_ai_data') if self.config.get('enable_image_ocr', True) else None
        parsed = parse_order_info(content=content, embeds=embeds, ai_data=ai_data)
        if not parsed:
            return

        self.seen_message_ids.add(msg_id)
        filter_kw = self.config.get("filter_keyword", "").strip()
        if filter_kw:
            kws = [k.strip() for k in re.split(r"[,，| ]+", filter_kw) if k.strip()]
            full_search = f"{parsed['ticker']} {parsed['premium']} {parsed['expiration']}"
            if not any(kw.lower() in full_search.lower() for kw in kws):
                return

        if self._compact and not data.get('_history_load'):
            self._unread += 1
            self.update_edge_label()
            self.show_toast_popup(parsed, time_str, source_badge="DC")
        self.push_aggregated_order(parsed, time_str, author, source_badge="DC", timestamp=timestamp)
        self.prune_retained_orders()

    def handle_incoming_dc(self, data: dict):
        self.add_dc_card(data)

    def handle_incoming_twitter(self, data: dict):
        tid = ("X", data.get("tweet_id"))
        if tid and tid in self.seen_message_ids:
            return
        if tid:
            self.seen_message_ids.add(tid)

        author = data.get("author", "@FL0WG0D")
        text = data.get("text", "")
        ai = data.get("ai_analysis") if self.config.get("enable_image_ocr", True) else None

        raw_tw_time = data.get("created_at", "")
        timestamp = None
        if raw_tw_time:
            try:
                from email.utils import parsedate_to_datetime
                try:
                    dt = datetime.fromisoformat(raw_tw_time.replace("Z", "+00:00"))
                except ValueError:
                    dt = parsedate_to_datetime(raw_tw_time)
                timestamp = dt.timestamp()
                time_str = dt.astimezone(NY_TZ).strftime("%m-%d %H:%M:%S")
            except Exception:
                time_str = datetime.now(NY_TZ).strftime("%m-%d %H:%M:%S")
        else:
            time_str = datetime.now(NY_TZ).strftime("%m-%d %H:%M:%S")

        parsed = parse_order_info(content=text, ai_data=ai)
        if not parsed:
            return

        filter_kw = self.config.get("filter_keyword", "").strip()
        if filter_kw:
            kws = [k.strip() for k in re.split(r"[,，| ]+", filter_kw) if k.strip()]
            full_search = f"{parsed['ticker']} {parsed['premium']} {parsed['expiration']}"
            if not any(kw.lower() in full_search.lower() for kw in kws):
                return

        if self._compact and not data.get('_history_load'):
            self._unread += 1
            self.update_edge_label()
            self.show_toast_popup(parsed, time_str, source_badge="X")
        self.push_aggregated_order(parsed, time_str, author, source_badge="X", timestamp=timestamp)
        self.prune_retained_orders()

    def quit_app(self):
        self._closing = True
        if getattr(self, '_active_toast', None):
            try:
                self._active_toast.close()
            except Exception:
                pass
            self._active_toast = None
        if self.dc_client:
            self.dc_client.stop()
        if self.twitter_client:
            self.twitter_client.stop()
        self._workers.shutdown(wait=False, cancel_futures=True)
        self._history_workers.shutdown(wait=False, cancel_futures=True)
        self.close()
        app = QApplication.instance()
        if app:
            app.quit()
        sys.exit(0)

    def closeEvent(self, event):
        self._closing = True
        if getattr(self, '_active_toast', None):
            try:
                self._active_toast.close()
            except Exception:
                pass
            self._active_toast = None
        if self.dc_client:
            self.dc_client.stop()
        if self.twitter_client:
            self.twitter_client.stop()
        self._workers.shutdown(wait=False, cancel_futures=True)
        self._history_workers.shutdown(wait=False, cancel_futures=True)
        event.accept()
        app = QApplication.instance()
        if app:
            app.quit()


ORDER_IPC_SERVER_NAME = "discord_order_monitor_ipc"

def main():
    if HAS_COCOA:
        try:
            from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
            NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("OptionsFlowMonitor")
    app.setQuitOnLastWindowClosed(True)

    # 1. 单实例检查：尝试连接正在运行的实例
    socket = QLocalSocket()
    socket.connectToServer(ORDER_IPC_SERVER_NAME)
    if socket.waitForConnected(400):
        socket.write(b"EXPAND\n")
        socket.waitForBytesWritten(800)
        socket.disconnectFromServer()
        # 已有实例在运行，并已通知其展开，当前二次启动进程直接退出
        sys.exit(0)

    # 2. 主实例创建本地 IPC 服务
    server = QLocalServer()
    server.removeServer(ORDER_IPC_SERVER_NAME)
    server.listen(ORDER_IPC_SERVER_NAME)
    app.aboutToQuit.connect(lambda: server.removeServer(ORDER_IPC_SERVER_NAME))

    window = FloatingWindow()
    window.show()
    QTimer.singleShot(100, window.apply_macos_fullscreen_behavior)

    def handle_ipc_connection():
        client = server.nextPendingConnection()
        if client:
            if client.waitForReadyRead(400):
                _ = bytes(client.readAll())
            client.disconnectFromServer()
            if window._closing or not window.isVisible():
                window._closing = False
                window.show()
                window.start_monitoring()
            window.expand_panel()
            window.apply_macos_fullscreen_behavior()

    server.newConnection.connect(handle_ipc_connection)

    # 3. macOS 原生 Delegate 捕获 Dock/Finder 重复打开事件 (applicationShouldHandleReopen)
    if HAS_COCOA:
        try:
            from Cocoa import NSObject, NSApplication
            class OrderReopenDelegate(NSObject):
                def applicationShouldHandleReopen_hasVisibleWindows_(self, ns_app, flag):
                    if window._closing or not window.isVisible():
                        window._closing = False
                        window.show()
                        window.start_monitoring()
                    window.expand_panel()
                    window.apply_macos_fullscreen_behavior()
                    return True
            reopen_delegate = OrderReopenDelegate.alloc().init()
            NSApplication.sharedApplication().setDelegate_(reopen_delegate)
        except Exception:
            pass

    # 4. 全局事件过滤器捕获 ApplicationActivate
    class ActivationFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.ApplicationActivate, QEvent.Type.FileOpen):
                if window._closing or not window.isVisible():
                    window._closing = False
                    window.show()
                    window.start_monitoring()
                window.expand_panel()
                window.apply_macos_fullscreen_behavior()
            return super().eventFilter(obj, event)

    activation_filter = ActivationFilter()
    app.installEventFilter(activation_filter)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
