"""
全自动AI商品上新系统 — 批量处理模块
======================================
从 urls.txt 读取多个1688链接，排队跑流水线，生成汇总通知。

设计原则：
- 异常隔离：一个链接失败不影响后续，记录失败原因
- 逐条通知关闭（由汇总通知代替），避免飞书刷屏
- 支持注释行（#开头）和空行
"""

import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from config import OUTPUT_DIR, validate_config
from utils import setup_logger

logger = setup_logger(__name__)

# urls.txt 的默认路径（放在项目根目录）
DEFAULT_URLS_FILE = Path(__file__).resolve().parent / "urls.txt"


def load_urls(urls_file: Path = DEFAULT_URLS_FILE) -> list[str]:
    """从文本文件加载1688商品链接列表。

    文件格式：
    - 每行一个链接
    - # 开头的行是注释，跳过
    - 空行跳过
    - 链接会自动 strip 首尾空格

    Args:
        urls_file: 链接文件路径，默认项目根目录的 urls.txt。

    Returns:
        商品链接列表。

    异常：
        FileNotFoundError: 文件不存在。
    """
    if not urls_file.exists():
        raise FileNotFoundError(f"链接文件不存在: {urls_file}")

    urls = []
    with open(urls_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            # 跳过注释行和空行
            if not line or line.startswith("#"):
                continue
            # 跳过非 HTTP 链接（如 markdown 格式的说明文字）
            if not line.startswith("http"):
                logger.warning("跳过非链接行: %s", line[:40])
                continue
            urls.append(line)

    logger.info("从 %s 加载了 %d 个链接", urls_file.name, len(urls))
    return urls


def run_batch(urls: list[str]) -> dict:
    """批量运行上新流水线。

    对每个链接调用 run_pipeline()，异常隔离，继续处理下一个。

    Args:
        urls: 1688 商品链接列表。

    Returns:
        {"success": [{"url": ..., "csv": Path, "title": ...}],
         "failed": [{"url": ..., "error": ...}]}
    """
    # 延迟导入（只有在批量模式下才加载，避免 main.py 单条模式变慢）
    from main import run_pipeline

    results = {"success": [], "failed": []}
    total = len(urls)

    logger.info("=" * 50)
    logger.info("批量处理开始: 共 %d 个链接", total)
    logger.info("=" * 50)

    for i, url in enumerate(urls, 1):
        logger.info("")
        logger.info("[%d/%d] 处理: %s", i, total, url)

        start_time = time.time()

        try:
            # 批量模式下关掉逐条飞书通知，由汇总通知代替
            csv_path = run_pipeline(url, send_notification=False)
            elapsed = time.time() - start_time

            results["success"].append({
                "url": url,
                "csv": csv_path,
                "title": _extract_title_from_csv(csv_path),
                "elapsed": elapsed,
            })
            logger.info("[OK] 第 %d/%d 个完成 (%d 秒)", i, total, int(elapsed))

        except Exception as e:
            elapsed = time.time() - start_time
            results["failed"].append({
                "url": url,
                "error": str(e),
            })
            logger.warning("[!] 第 %d/%d 个失败 (%d 秒): %s", i, total, int(elapsed), e)

        # 链接之间间隔 5 秒，避免对 1688 请求过频繁
        if i < total:
            logger.info("等待 5 秒后处理下一个...")
            time.sleep(5)

    # ── 关闭浏览器连接 ──
    try:
        from scraper import close_browser
        close_browser()
    except Exception:
        pass

    # ── 发送汇总通知 ──
    _send_batch_summary(results)

    logger.info("")
    logger.info("=" * 50)
    logger.info("批量处理完成:")
    logger.info("  成功: %d 个", len(results["success"]))
    logger.info("  失败: %d 个", len(results["failed"]))
    logger.info("=" * 50)

    return results


def _extract_title_from_csv(csv_path: Path) -> str:
    """从生成的 CSV 中提取商品标题（用于汇总通知）。"""
    try:
        import csv
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get("Title", "").strip():
                    return row["Title"].strip()
    except Exception:
        pass
    return ""


def _send_batch_summary(results: dict) -> None:
    """发送批量处理汇总通知到飞书。"""
    try:
        from notifier import FeishuNotifier

        notifier = FeishuNotifier()
        notifier.send_batch_summary(results)
    except Exception as e:
        logger.warning("汇总通知发送失败: %s", e)


# ============================================================
# 主入口
# ============================================================

def main():
    """批量处理入口。

    用法：
        python batch_processor.py                    # 使用默认 urls.txt
        python batch_processor.py my_links.txt       # 指定链接文件
    """
    print("=" * 55)
    print("  全自动AI商品上新系统 v2.0 — 批量模式")
    print("  读取 urls.txt → 排队跑 → 汇总通知")
    print("=" * 55)

    config_errors = validate_config()
    if config_errors:
        for err in config_errors:
            logger.warning("  [!] %s", err)

    # 获取链接文件路径（支持命令行参数指定）
    urls_file = DEFAULT_URLS_FILE
    if len(sys.argv) > 1:
        urls_file = Path(sys.argv[1])

    try:
        urls = load_urls(urls_file)
    except FileNotFoundError as e:
        logger.error("[x] %s", e)
        print(f"\n请创建 urls.txt，每行一个1688商品链接：")
        print(f"  # 注释行以 # 开头")
        print(f"  https://detail.1688.com/offer/xxx.html")
        print(f"  https://detail.1688.com/offer/yyy.html")
        sys.exit(1)

    if not urls:
        logger.warning("链接文件为空，没有需要处理的商品")
        sys.exit(0)

    results = run_batch(urls)

    # 最终退出码：全部成功=0，有失败=1
    if results["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
