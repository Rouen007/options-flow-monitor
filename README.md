# Options Flow Monitor (全景期权大单置顶监控浮窗)

## 贴边查看

启动后默认收成屏幕右侧的 28 像素标签。悬停 300 毫秒展开，移开 800 毫秒收起；标签可上下拖动。点击标题栏的 ◇ 固定展开，再次点击恢复自动收起。设置窗口打开时不会收起。标签数字仅统计收起期间新收到并成功解析的实时消息，展开后清零；历史读取不计数。展开面板默认不透明，便于看清文字。

专为 macOS 设计的美股期权大单实时置顶监控悬浮窗。聚合来自 **Discord 异动频道**（如 AlphaAgent、黄金蛙 BubbleSeek）与 **Twitter KOL**（@FL0WG0D），具备同标的聚合、跨平台保守去重、美盘交易时段智能休眠及多模态视觉图表解析能力。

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
  - 跨平台仅在完整合约（含年份）、金额相同且消息时间相差不超过 120 秒时合并，标注 `[DC+X]`；同来源独立消息不合并。缺失合约或时间时保留独立记录。跨平台匹配仍是启发式判断，不代表交易所成交 ID 一致。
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

## 稳定性与离线验证

- Discord 历史请求与图片 OCR 在后台执行，图片最多两个并发任务，OCR 有 15 秒超时。
- 图片开关控制 Twitter 后台下载和 Gemini 调用；关闭后不启动新的图片解析，已发出的请求可能仍完成。
- CALL/PUT 与买卖方向分开处理；无法识别类型时显示“未知”。空值及非法金额会被过滤。
- Gateway 保存会话与序号，支持 Resume、心跳确认和任务取消；会话失效会明确提示消息缺口，目前不做 REST 断线补拉。
- Gateway 实现参考 [Discord 官方连接协议](https://docs.discord.com/developers/events/gateway)。离线测试不替代真实账号环境下的联调。

运行回归测试：`venv/bin/python -m unittest discover -s tests -v`。

## 数据保留

监控面板只保留有限窗口：监控时段保留当前交易日和前一个工作日；非监控时段只保留最近一个交易时段。历史加载和实时新增都使用同一规则，定时器只做本地清理，不会因此发起网络请求。当前未接入交易所节假日及提前收市日历。

## 自动采集策略更新

Twitter 自动轮询已停用。启用“仅交易时段监控”时，Discord 仅在周一至周五美东 09:25–16:15 连接；其他时间不连接、不重连、不加载历史或启动图片识别。进入窗口后连接 Gateway，并加载一次历史。每分钟的本地时钟检查不发网络请求。当前窗口判断尚不包含节假日及提前收市日历。

## 独立 macOS 应用

运行 `./build_app.sh` 生成 `dist/OptionsFlowMonitor.app`。构建环境需安装 PyInstaller，脚本使用本机 `/usr/local` 下的 Tesseract 和英文模型。成品包含 Python、Qt、OCR 引擎和英文模型，不依赖原始源码目录；当前为 Intel x86_64 构建，Apple 芯片通过 Rosetta 运行。沿用用户主目录的配置文件，凭据不打进应用。应用采用本地临时签名，未做 Apple 公证。

离线检查：`dist/OptionsFlowMonitor.app/Contents/MacOS/OptionsFlowMonitor --smoke-test`，不连接账号、不写用户配置。

若窗口能打开、历史大单能加载，但实时连接失败：启用系统 SOCKS 代理时，
WebSocket 还需要 `python-socks`。打包必须包含其子模块（构建脚本已加入），
否则成品会报 `connecting through a SOCKS proxy requires python-socks`。
可运行成品的 `--gateway-smoke-test` 验证系统代理下的 Discord Hello；
该检查不发送 Token、不鉴权、不读取频道消息。
