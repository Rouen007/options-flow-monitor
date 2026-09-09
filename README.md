# Options Flow Monitor (全景期权大单置顶监控浮窗)

专为 macOS 设计的美股期权大单实时置顶监控悬浮窗。聚合来自 **Discord 异动频道**（如 AlphaAgent、黄金蛙 BubbleSeek）与 **Twitter KOL**（@FL0WG0D），具备同标的聚合、跨平台 30% 容差去重、美盘交易时段智能休眠及多模态视觉图表解析能力。

---

## ✨ 核心特性

- **macOS 底层全屏穿透强置顶**：
  - 基于 Cocoa 原生 `NSWindowCollectionBehaviorFullScreenAuxiliary` 与 `NSScreenSaverWindowLevel`，即使 TradingView / Chrome 全屏，浮窗依然稳居最上层；多虚拟桌面（Spaces）常驻随行。
- **美盘交易时段智能调度**：
  - 自动识别美东时间（EDT/EST），仅在 **盘前 5 分钟 (09:25) 至 盘后 15 分钟 (16:15)**（周一至周五）活跃拉取，非交易时段与周末自动休眠，极省资源。
- **多模态视觉图表解析（支持可配置开关）**：
  - **双轨图表识别**：内置离线 `pytesseract` 本地 OCR + 可选 Google `Gemini 2.5 Flash`，自动提取图片中的到期日、行权价与成交额。
  - 设置中支持一键开启/关闭图文解析。
- **极客量化暗黑审美 & 流式紧凑排版**：
  - **时间前置流式排版**：`[来源] [时间] [金额] [合约]` 紧凑靠左排布，杜绝中间大段空洞留白，窄屏不被裁切。
  - **年份全局精简**：所有到期年份统一转为两位数（如 `2027` 简写为 `27`）。
  - **自由伸缩与折叠**：右下角拉手随意调整宽高并自动持久化记忆；卡片左上角 `▼` / `▶` 一键折叠/展开明细。
- **同标的智能聚合与多源去重**：
  - 相同股票同方向（如多次出现 `$NVDA CALL`）自动归并到同一张卡片，标注异动笔数，产生新单自动置顶；
  - 跨平台重复推送支持 30% 容差合并，自动标注 `[DC+X]`，严格剔除无效噪音单。
- **双排序模式一键切换**：
  - 支持 `⏱ 最新时间`（倒序置顶）与 `🎯 行权价`（从高到低）即时无缝切换。

---

## 🛠️ 安装与配置

### 1. 安装依赖

```bash
# 建议在 Python 3.10+ 虚拟环境中运行
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 如需使用本地离线图表 OCR，确保系统已安装 tesseract：
# brew install tesseract
```

### 2. 首次启动与配置

在终端启动：
```bash
./run.sh
```

首次运行后会弹出图形化设置窗口（或随时点击右上角 **⚙️ 齿轮**）：
- **Discord Token**：填入你的 Discord 用户 Token（可在网页端 Network 请求标头 `Authorization` 中获取）；
- **Discord 频道 ID**：填入需要监控的频道 ID（支持多个，英文逗号分隔）；
- **Gemini API Key**：（可选）用于复杂/模糊截图的二次视觉校验；
- **标的过滤**：（可选）输入想重点关注的代码，如 `NVDA, MU, TSLA`；
- **时段策略 / 图文解析**：支持勾选开启/关闭；
- **窗口透明度**：滑块支持 20% ~ 100% 自由调节。

---

## 🚀 桌面快捷方式 (macOS .app)

项目支持以 macOS 原生无黑框独立应用运行：
- 双击桌面的 **`Discord大单监控.app`** 即可在后台常驻浮窗。

---

## 📂 源码架构

```text
├── ui_window.py          # 主窗口 UI 交互、卡片渲染、拖拽拉伸与 Cocoa 置顶挂钩
├── market_timer.py       # 美东交易时段智能调度策略
├── parser.py             # 统一数据清洗器、年份精简 (26/27) 与噪音剔除
├── ocr_engine.py         # 本地 OCR 离线解析器 (BubbleSeek 截图 / FlowGod 图表)
├── twitter_monitor.py    # Twitter (@FL0WG0D) 监听线程，内置时段休眠
├── discord_listener.py   # Discord Gateway WebSocket 多频道并发长连接客户端
├── gemini_analyzer.py    # Google Gemini 2.5 Flash 多模态视觉模型接口
├── requirements.txt      # Python 依赖清单
├── run.sh                # 快速启动脚本
└── .gitignore            # 忽略虚拟环境、临时日志与用户秘钥
```

---

## ⚠️ 免责声明
本工具仅用于个人量化研究与公开交易异动聚合展示，不构成任何投资建议。
