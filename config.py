"""
全自动AI商品上新系统 — 配置层
==============================
所有参数集中管理，不硬编码。
敏感凭据从 .env 环境变量读取（复用 shopify-replenishment 的模式）。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ── 加载环境变量 ────────────────────────────────────────────
load_dotenv(Path(__file__).resolve().parent / ".env")

# ============================================================
# 项目目录结构
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"

# ============================================================
# DeepSeek AI 配置（从 .env 读取）
# ============================================================

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"
DEEPSEEK_MODEL = "deepseek-chat"

# ============================================================
# 飞书推送配置
# ============================================================

FEISHU_WEBHOOK_URL = os.getenv("FEISHU_WEBHOOK_URL", "")

# ============================================================
# 图片转存配置（v3.0）
# ============================================================

# imgbb 图床 API Key（从 https://imgbb.com 注册后获取，免费）
IMGBB_API_KEY = os.getenv("IMGBB_API_KEY", "")

# 是否启用图片转存（有API Key就启用）
IMAGE_REHOST_ENABLED = bool(IMGBB_API_KEY)

# ============================================================
# 浏览器自动化配置
# ============================================================

# Edge 调试端口（需要先手动启动 Edge 带调试端口）
EDGE_PORT = 9222

# 页面加载超时（毫秒）
PAGE_LOAD_TIMEOUT = 30_000

# 元素等待超时（毫秒）
ELEMENT_WAIT_TIMEOUT = 10_000

# ============================================================
# CSV 导出配置
# ============================================================

# 默认库存数量
DEFAULT_INVENTORY_QTY = 10

# CSV 输出文件名模板
CSV_FILENAME_TEMPLATE = "shopify_product_{timestamp}.csv"

# ============================================================
# 日志配置
# ============================================================

LOG_LEVEL = "INFO"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# ============================================================
# 校验
# ============================================================

def validate_config() -> list[str]:
    """检查配置完整性，返回所有缺失项列表。

    在 main.py 启动时调用，让用户提前知道哪些配置缺失，
    而不是运行到一半才报错。
    """
    errors = []
    if not DEEPSEEK_API_KEY:
        errors.append("DEEPSEEK_API_KEY 未配置 — AI生成功能不可用")
    if not FEISHU_WEBHOOK_URL:
        errors.append("FEISHU_WEBHOOK_URL 未配置 — 飞书通知不可用")
    return errors
