"""
全自动AI商品上新系统 — 工具层
==============================
通用工具函数。目前只有日志配置。
从 shopify-replenishment/utils.py 精简而来。

设计原则：
- 只依赖 config.py，不依赖任何业务模块
- 每个函数职责单一
"""

import logging
import sys
from datetime import datetime
from pathlib import Path

from config import LOG_DATE_FORMAT, LOG_FORMAT, LOG_LEVEL


def setup_logger(name: str = "auto-product") -> logging.Logger:
    """配置并返回一个日志器，同时输出到控制台和文件。

    这个函数是直接从 shopify-replenishment/utils.py 复用的，
    去掉了补货系统专用的配置，只保留核心日志功能。

    输出位置：
    - 控制台（标准输出）
    - 文件（logs/ 目录下，按日分割）

    Args:
        name: 日志器名称，通常传 __name__。

    Returns:
        配置好的 Logger 实例。

    使用方法：
        from utils import setup_logger
        logger = setup_logger(__name__)
        logger.info("这是一条日志")
    """
    logger = logging.getLogger(name)

    # 防止重复添加 handler（同一个 logger 被多次调用 setup 时）
    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))

    # ── 控制台 Handler ──
    # 输出到 stdout，开发时方便看
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))
    logger.addHandler(console)

    # ── 文件 Handler ──
    # 输出到 logs/ 目录，方便回溯
    log_dir = Path(__file__).resolve().parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")
    file_path = log_dir / f"auto_product_{today}.log"
    file_handler = logging.FileHandler(file_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))
    logger.addHandler(file_handler)

    return logger
