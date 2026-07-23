"""
全自动AI商品上新系统 — 主流程
===============================
串联四个模块，形成完整的"1688链接 → CSV文件 → 飞书通知"流水线。

流程：
1. 读取配置，检查环境完整性
2. 用户输入1688商品链接
3. 采集层（scraper.py）→ 获取商品信息
4. AI生成层（ai_generator.py）→ 生成营销内容
5. CSV导出层（csv_exporter.py）→ 生成CSV文件
6. 通知层（notifier.py）→ 发送飞书通知

错误处理策略：
- 每个步骤用 try-except 包裹
- 出错时记录日志 + 发飞书错误通知
- 单步失败不影响后续步骤的清理工作
- 程序不因单点错误完全崩溃（符合需求）
"""

import sys
from datetime import datetime
from pathlib import Path

# 项目内部模块
from config import OUTPUT_DIR, validate_config
from utils import setup_logger

logger = setup_logger(__name__)


def run_pipeline(product_url: str, send_notification: bool = True) -> Path:
    """运行完整上新流水线：采集 → AI生成 → CSV导出 → 飞书通知。

    这是 batch_processor.py 和 main.py 共同调用的核心函数。
    跑完返回 CSV 文件路径，调用方自己处理异常。

    Args:
        product_url: 1688 商品详情页链接。
        send_notification: 是否发送飞书通知（批量模式下由汇总通知代替）。

    Returns:
        生成的 CSV 文件路径。

    Raises:
        Exception: 采集或CSV导出失败时抛出，调用方负责捕获。
    """
    ctx = {
        "product_url": product_url,
        "product": None,
        "ai_content": None,
        "csv_path": None,
    }

    # 采集（失败直接抛异常）
    ok = _step_scrape(ctx)
    if not ok:
        raise Exception(f"采集失败: {product_url}")

    # AI生成（失败用本地降级，不影响流程）
    _step_ai_generate(ctx)

    # 图片转存（v3.0：下载1688图片 → 上传sm.ms → 替换URL）
    # 只有配置了 SMMS_TOKEN 才会执行
    _step_rehost_images(ctx)

    # CSV导出（失败直接抛异常）
    ok = _step_export_csv(ctx)
    if not ok:
        raise Exception(f"CSV导出失败: {product_url}")

    # 飞书通知（可选，批量模式下关掉，由汇总通知代替）
    if send_notification:
        _step_notify(ctx)

    return ctx["csv_path"]


def main():
    """单条模式入口：用户输入一个链接，跑完整流水线。"""
    print("=" * 55)
    print("  全自动AI商品上新系统 v2.0")
    print("  1688链接 → CSV文件 → 飞书通知")
    print("=" * 55)

    config_errors = validate_config()
    if config_errors:
        logger.warning("配置检查发现以下问题：")
        for err in config_errors:
            logger.warning("  [!] %s", err)
        print("\n[!] 以上功能将不可用，程序仍将继续运行。\n")

    product_url = _get_product_url()
    if not product_url:
        logger.error("未输入商品链接，程序退出")
        sys.exit(1)

    try:
        csv_path = run_pipeline(product_url, send_notification=True)
        print("\n" + "=" * 55)
        print("  [OK] 商品上新流程完成！")
        print(f"  [CSV] 文件: {csv_path}")
        print("  [INFO] 请前往飞书查看通知消息")
        print("=" * 55)
    except Exception as e:
        logger.error("[x] 流程失败: %s", e)
        sys.exit(1)
    finally:
        # 关闭浏览器连接
        try:
            from scraper import close_browser
            close_browser()
        except Exception:
            pass


# ============================================================
# 步骤函数（每个步骤独立，方便理解和调试）
# ============================================================


def _get_product_url() -> str:
    """获取用户输入的1688商品链接。

    支持两种输入方式：
    1. 命令行参数：python main.py https://detail.1688.com/offer/xxx.html
    2. 交互式输入：运行后粘贴链接

    优先使用命令行参数，方便批处理脚本调用。
    """
    if len(sys.argv) > 1:
        url = sys.argv[1].strip()
        print(f"[URL] 从命令行参数获取链接: {url}")
        return url

    print("\n[URL] 请输入1688商品详情页链接：")
    url = input("  > ").strip()
    return url


def _step_scrape(ctx: dict) -> bool:
    """步骤2：调用采集层获取1688商品信息。

    这是整条流水线最重要的一步——数据质量决定了后面所有步骤的效果。
    如果这一步失败，流程直接终止，因为没有数据可供后续处理。
    """
    logger.info("")
    logger.info("─" * 40)
    logger.info("步骤1/5：采集1688商品信息")
    logger.info("─" * 40)

    try:
        from scraper import scrape_1688_product

        product = scrape_1688_product(ctx["product_url"])
        ctx["product"] = product

        logger.info("[OK] 采集完成:")
        logger.info("   标题: %s", product.title[:40])
        logger.info("   价格: %s", product.price[:30] if product.price else "无")
        logger.info("   规格: %d 组", len(product.spec_options))
        return True

    except Exception as e:
        logger.error("[x] 采集步骤失败: %s", e)
        return False


def _step_ai_generate(ctx: dict) -> bool:
    """步骤3：调用AI生成层生成营销内容。

    即使AI生成失败，也有本地降级方案（基于模板的标题和描述），
    所以这一步不影响流程继续。
    """
    logger.info("")
    logger.info("─" * 40)
    logger.info("步骤2/5：AI生成营销内容")
    logger.info("─" * 40)

    product = ctx.get("product")
    if not product:
        logger.warning("跳过AI生成：无商品数据")
        return False

    try:
        from ai_generator import generate_marketing_content

        ai_content = generate_marketing_content(
            product_title=product.title,
            product_description=product.description_html,
            product_price=product.price,
        )
        ctx["ai_content"] = ai_content

        logger.info("[OK] AI生成完成:")
        for i, title in enumerate(ai_content.titles, 1):
            logger.info("   标题%d: %s", i, title)
        logger.info("   描述长度: %d 字", len(ai_content.description))
        return True

    except Exception as e:
        logger.error("[x] AI生成步骤异常: %s", e)
        return False


def _step_rehost_images(ctx: dict) -> None:
    """步骤3.5：图片转存（1688 → sm.ms 图床）。

    把采集到的商品主图从1688下载，上传到 sm.ms 图床，
    替换 ctx 中的图片URL，这样CSV导入Shopify时图片不会裂。

    如果 SMMS_TOKEN 未配置，跳过。
    如果上传失败，保留原始URL（不影响流程）。
    """
    from config import IMGBB_API_KEY, IMAGE_REHOST_ENABLED

    if not IMAGE_REHOST_ENABLED:
        logger.debug("图片转存未启用（未配置 IMGBB_API_KEY）")
        return

    product = ctx.get("product")
    if not product or not product.main_image_url:
        logger.debug("跳过图片转存：无商品或图片URL为空")
        return

    logger.info("")
    logger.info("─" * 40)
    logger.info("步骤3/5：图片转存（sm.ms 图床）")
    logger.info("─" * 40)

    try:
        from image_rehost import rehost_image

        handle = _generate_handle_from_title(product.title)
        new_url = rehost_image(
            image_url=product.main_image_url,
            api_key=IMGBB_API_KEY,
            handle=handle,
        )

        if new_url:
            logger.info("图片转存成功: %s → %s", product.main_image_url[:40], new_url[:60])
            product.main_image_url = new_url
        else:
            logger.warning("图片转存失败，保留原始URL")

    except Exception as e:
        logger.warning("图片转存异常: %s（保留原始URL）", e)


def _generate_handle_from_title(title: str) -> str:
    """从标题生成简短的 Handle（用于图片文件名）。"""
    import re
    handle = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]", "-", title)
    handle = re.sub(r"-+", "-", handle).strip("-")
    return handle[:30] if handle else "product"


def _step_export_csv(ctx: dict) -> bool:
    """步骤4：调用CSV导出层生成Shopify格式CSV。

    这一步把采集数据和AI内容拼装成CSV。
    """
    logger.info("")
    logger.info("─" * 40)
    logger.info("步骤4/5：生成Shopify CSV")
    logger.info("─" * 40)

    product = ctx.get("product")
    ai_content = ctx.get("ai_content")

    if not product:
        logger.error("缺少商品数据，无法导出CSV")
        return False

    try:
        from csv_exporter import create_shopify_csv

        csv_path = create_shopify_csv(
            title=product.title,
            body_html=product.description_html,
            price=product.price,
            main_image_url=product.main_image_url,
            ai_titles=ai_content.titles if ai_content else [product.title],
            ai_description=ai_content.description if ai_content else "",
            vendor="",
            spec_options=product.spec_options,
        )
        ctx["csv_path"] = csv_path

        logger.info("[OK] CSV导出完成: %s", csv_path)
        return True

    except Exception as e:
        logger.error("[x] CSV导出步骤失败: %s", e)
        return False


def _step_notify(ctx: dict) -> bool:
    """步骤5：调用通知层发送飞书消息。

    即使飞书通知失败，CSV文件已经生成，不影响核心交付物。
    """
    logger.info("")
    logger.info("─" * 40)
    logger.info("步骤5/5：发送飞书通知")
    logger.info("─" * 40)

    csv_path = ctx.get("csv_path")
    ai_content = ctx.get("ai_content")
    product = ctx.get("product")

    if not csv_path:
        logger.warning("跳过飞书通知：CSV文件路径为空")
        return False

    try:
        from notifier import FeishuNotifier

        notifier = FeishuNotifier()
        result = notifier.send_product_notification(
            csv_path=csv_path,
            ai_titles=ai_content.titles if ai_content else [],
            ai_description=ai_content.description if ai_content else "",
            product_title=product.title if product else "",
            spec_options=product.spec_options if product else None,
        )

        if result:
            logger.info("[OK] 飞书通知发送成功")
        else:
            logger.warning("[!] 飞书通知未发送（Webhook 未配置）")
        return result

    except Exception as e:
        logger.error("[x] 飞书通知步骤异常: %s", e)
        return False


# ============================================================
# 入口
# ============================================================

if __name__ == "__main__":
    main()
