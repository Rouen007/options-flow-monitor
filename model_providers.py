"""
本地模型驱动的多模态视觉解析器架构 (Vision Model Providers)
支持以 agy (Antigravity CLI / agy_tasks.py) 为主力本地模型引擎，
并支持未来无缝扩展接入 codex 等其他本地/沙盒 CLI 模型。
"""
import os
import sys
import json
import hashlib
import subprocess
import shutil
from pathlib import Path
from typing import Dict, Optional, List
import requests

AGY_TASKS_PATH = os.path.expanduser("~/.local/share/agy-tasks/agy_tasks.py")
AGY_BIN_PATH = shutil.which("agy") or "/usr/local/bin/agy"
CODEX_BIN_PATH = shutil.which("codex") or "/usr/local/bin/codex"
DEFAULT_WORKSPACE_BASE = Path(os.path.expanduser("~/.local/state/discord-order-monitor/vision_tasks"))

VISION_PROMPT_TEMPLATE = """推特推文文字为: "{tweet_text}"
这是一张推特期权异动大单（Bullflow 等衍生品图表截屏）。请仔细查看该图片，精确提取出期权大单的核心要素。

只直接返回一段合法 JSON，不要包含任何 markdown 代码块标识（如 ```json）：
{{
  "ticker": "股票代码，如 TSLA, GOOGL, AUGO",
  "direction": "CALL 或 PUT",
  "strike": "行权价，如 355",
  "expiration": "到期日，如 10/09/26",
  "contract": "合约简称，如 10/09/26 355C",
  "premium": "单笔异动金额或总金额，如 $1.1M, $559.9K",
  "avg_price": "成交均价，如 $14.00, $1.04",
  "ask_side_vol": "主动买入量（Ask侧成交量）",
  "sentiment": "BULLISH 或 BEARISH",
  "summary": "一句话中文提炼（如：TSLA 10/09 355C 异动巨单110万美元，Ask侧看涨买入）"
}}
"""


class BaseVisionProvider:
    """视觉模型提供商基类"""
    name: str = "base"

    def is_available(self) -> bool:
        raise NotImplementedError

    def analyze_image(self, image_source: str, tweet_text: str = "") -> Dict:
        """
        接收本地图片路径或远程图片 URL，返回结构化期权要素字典。
        """
        raise NotImplementedError


class AgyVisionProvider(BaseVisionProvider):
    """
    基于 Antigravity CLI (agy / agy_tasks.py) 的本地视觉模型引擎。
    零 API Key 依赖，利用本地认证好的 gemini-3.8-flash-high 进行多模态图表解析。
    """
    name = "agy"

    def __init__(self, model: str = "gemini-3.8-flash-high", timeout: int = 120):
        self.model = model
        self.timeout = timeout
        self.workspace_base = DEFAULT_WORKSPACE_BASE / "agy"
        self.workspace_base.mkdir(parents=True, exist_ok=True)

    def is_available(self) -> bool:
        return os.path.exists(AGY_TASKS_PATH) and os.path.exists(AGY_BIN_PATH)

    def analyze_image(self, image_source: str, tweet_text: str = "") -> Dict:
        if not self.is_available():
            return {"error": "agy 或 agy_tasks.py 本地环境不可用"}

        # 准备任务隔离工作目录
        task_hash = hashlib.md5(f"{image_source}_{tweet_text}_{self.model}".encode()).hexdigest()[:12]
        task_dir = self.workspace_base / f"task_{task_hash}"
        task_dir.mkdir(parents=True, exist_ok=True)

        try:
            # 下载或定位图片
            if image_source.startswith(("http://", "https://")):
                img_path = task_dir / "target_img.jpg"
                resp = requests.get(image_source, timeout=20)
                if resp.status_code != 200:
                    return {"error": f"下载图片失败: HTTP {resp.status_code}"}
                img_path.write_bytes(resp.content)
            else:
                img_path = Path(image_source).expanduser().resolve()
                if not img_path.exists():
                    return {"error": f"本地图片不存在: {image_source}"}

            # 编写 task.json
            task_json = {
                "model": self.model,
                "timeout": self.timeout,
                "images": [str(img_path)],
                "notify": False,
                "output_json": True
            }
            (task_dir / "task.json").write_text(json.dumps(task_json, ensure_ascii=False, indent=2))

            # 编写 prompt.md
            prompt_content = VISION_PROMPT_TEMPLATE.format(tweet_text=tweet_text)
            (task_dir / "prompt.md").write_text(prompt_content)

            # 调用 agy_tasks.py 执行
            cmd = [sys.executable, AGY_TASKS_PATH, "run", str(task_dir)]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout + 20)
            if p.returncode != 0:
                return {"error": f"agy_tasks 执行失败 (code {p.returncode}): {p.stderr[:200]}"}

            # 读取最新 runs 输出
            runs_dir = task_dir / "runs"
            if not runs_dir.exists():
                return {"error": "未生成 runs 目录"}

            run_dirs = sorted(runs_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
            if not run_dirs:
                return {"error": "未找到有效 run 输出目录"}

            latest_run = run_dirs[0]
            resp_json_file = latest_run / "response.json"
            if resp_json_file.exists():
                try:
                    return json.loads(resp_json_file.read_text())
                except Exception as e:
                    return {"error": f"解析 response.json 失败: {e}"}

            # 备选读取 response.md
            resp_md_file = latest_run / "response.md"
            if resp_md_file.exists():
                raw = resp_md_file.read_text().strip()
                clean = raw.replace("```json", "").replace("```", "").strip()
                try:
                    return json.loads(clean)
                except Exception:
                    pass

            return {"error": "未能从 agy 执行产物中提取到 JSON 结果"}

        except subprocess.TimeoutExpired:
            return {"error": f"agy_tasks 执行超时 ({self.timeout}s)"}
        except Exception as e:
            return {"error": f"agy 执行异常: {e}"}


class CodexVisionProvider(BaseVisionProvider):
    """
    预留对 OpenAI / Codex CLI 本地模型的扩展支持。
    当未来用户配置 codex 或切换到 codex 视觉模型时提供一致接入。
    """
    name = "codex"

    def __init__(self, model: str = "o3-mini", timeout: int = 120):
        self.model = model
        self.timeout = timeout
        self.workspace_base = DEFAULT_WORKSPACE_BASE / "codex"
        self.workspace_base.mkdir(parents=True, exist_ok=True)

    def is_available(self) -> bool:
        return os.path.exists(CODEX_BIN_PATH)

    def analyze_image(self, image_source: str, tweet_text: str = "") -> Dict:
        if not self.is_available():
            return {"error": "codex 本地 CLI 工具未安装"}

        task_hash = hashlib.md5(f"{image_source}_{tweet_text}".encode()).hexdigest()[:12]
        task_dir = self.workspace_base / f"task_{task_hash}"
        task_dir.mkdir(parents=True, exist_ok=True)

        try:
            if image_source.startswith(("http://", "https://")):
                img_path = task_dir / "target_img.jpg"
                resp = requests.get(image_source, timeout=20)
                if resp.status_code != 200:
                    return {"error": f"下载图片失败: HTTP {resp.status_code}"}
                img_path.write_bytes(resp.content)
            else:
                img_path = Path(image_source).expanduser().resolve()
                if not img_path.exists():
                    return {"error": f"本地图片不存在: {image_source}"}

            out_file = task_dir / "last_message.txt"
            prompt = VISION_PROMPT_TEMPLATE.format(tweet_text=tweet_text)

            cmd = [
                CODEX_BIN_PATH, "exec",
                "--skip-git-repo-check",
                "--ephemeral",
                "-s", "read-only",
                "-a", "never",
                "-i", str(img_path),
                "-o", str(out_file),
                "-"
            ]
            p = subprocess.run(cmd, input=prompt, text=True, capture_output=True, timeout=self.timeout)
            if out_file.exists():
                text = out_file.read_text().strip()
                clean = text.replace("```json", "").replace("```", "").strip()
                return json.loads(clean)
            return {"error": f"codex 执行未产生输出: {p.stderr[:200]}"}

        except Exception as e:
            return {"error": f"codex 执行异常: {e}"}


class VisionModelDispatcher:
    """
    统一的视觉模型调度门面。
    默认采用本地 agy 引擎，如果需要亦可指定 codex 或其它后备模型。
    """
    def __init__(self, default_provider: str = "agy"):
        self.providers: Dict[str, BaseVisionProvider] = {
            "agy": AgyVisionProvider(),
            "codex": CodexVisionProvider()
        }
        self.default_provider = default_provider

    def get_provider(self, name: Optional[str] = None) -> BaseVisionProvider:
        p_name = (name or self.default_provider).lower()
        if p_name in self.providers and self.providers[p_name].is_available():
            return self.providers[p_name]
        # 降级尝试 agy
        if self.providers["agy"].is_available():
            return self.providers["agy"]
        # 兜底返回默认
        return self.providers.get(p_name, self.providers["agy"])

    def analyze_image(self, image_url_or_path: str, tweet_text: str = "", provider: Optional[str] = None) -> Dict:
        engine = self.get_provider(provider)
        return engine.analyze_image(image_url_or_path, tweet_text=tweet_text)


# 全局单例
vision_dispatcher = VisionModelDispatcher(default_provider="agy")

def analyze_option_image(image_url_or_path: str, tweet_text: str = "", provider: str = "agy") -> Dict:
    """便捷对外调用接口"""
    return vision_dispatcher.analyze_image(image_url_or_path, tweet_text=tweet_text, provider=provider)
