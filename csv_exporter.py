"""
Shopify CSV 导出模块 — CSV导出层
===================================
核心功能：将采集信息 + AI生成内容，拼装成符合 Shopify 导入标准的 CSV 文件。

Shopify CSV 导入格式说明（重要）：
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Shopify 后台支持通过 CSV 批量导入商品，CSV的每一行代表一个商品。
v1.0 只处理单条商品，但CSV格式按标准来，方便以后扩展为批量。

必需字段：
│ Handle       │ 商品唯一标识（URL Slug），如 "lightweight-tent"
│ Title        │ 商品标题
│ Body HTML    │ 商品详情描述（支持HTML富文本）
│ Vendor       │ 供应商名称（可空）
│ Variant Price     │ 售价（数字，不含货币符号）
│ Variant Inventory Qty │ 库存数量（默认10）
│ Image URL         │ 商品主图URL（Shopify导入时会自动下载）

可选但建议填：
│ Status       │ "active" / "draft"（设为draft让运营审核后再发布）
│ Variant SKU  │ SKU编码（方便库存管理）

关于编码：
- Shopify 要求 CSV 使用 UTF-8 编码
- 中文用户通常加 BOM（字节顺序标记），这样 Excel 直接打开不乱码
- 我们用 utf-8-sig 编码（Python标准库的带BOM的UTF-8）

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import csv
import os
import re
from datetime import datetime
from pathlib import Path

from config import CSV_FILENAME_TEMPLATE, DEFAULT_INVENTORY_QTY, OUTPUT_DIR
from utils import setup_logger

logger = setup_logger(__name__)

# ============================================================
# Shopify CSV 标准列名
# ============================================================

# 这些列名是 Shopify 官方规定的，不能自己起名字
# 详见: https://help.shopify.com/en/manual/products/import-export/using-csv
# v1.0 只用前9列（单规格）；v2.0 增加 Option 列支持变体
SHOPIFY_CSV_HEADERS = [
    "Handle",           # 商品唯一标识（URL Slug）
    "Title",            # 商品标题（中文）
    "Title (EN)",       # 商品标题（英文，v4.0 翻译）
    "Body (HTML)",      # 商品详情描述（中文HTML）
    "Body HTML (EN)",   # 商品详情描述（英文，v4.0 翻译）
    "Vendor",           # 供应商/品牌
    "Status",           # active 或 draft
    "Option1 Name",     # 规格维度名称（如"颜色"）
    "Option1 Value",    # 规格值（如"酒红"）
    "Variant SKU",      # SKU 编码
    "Variant Price",    # 售价
    "Variant Inventory Qty",  # 库存数量
    "Image URL",        # 商品主图 URL
]


# ============================================================
# 中文规格值 → SKU 后缀映射
# ============================================================

SKU_SUFFIX_MAP = {
    # 红色系
    "红酒红": "HONG", "酒红": "HONG", "红": "HONG", "枣红": "ZAOHONG", "暗红": "ANHONG",
    # 黄色系
    "奶油黄": "HUANG", "黄": "HUANG", "浅黄": "QHUANG", "米黄": "MIHUANG",
    # 粉色系
    "少女粉": "FEN", "粉": "FEN", "粉色": "FEN", "浅粉": "QFEN", "樱花粉": "YING",
    # 绿色系
    "森林绿": "LV", "绿": "LV", "绿色": "LV", "浅绿": "QLV", "墨绿": "MOLV", "翠绿": "CULV",
    # 蓝色系
    "雾霾蓝": "LAN", "蓝": "LAN", "蓝色": "LAN", "浅蓝": "QLAN", "深蓝": "SHENLAN", "宝蓝": "BAOLAN",
    # 白色系
    "米白": "BAI", "初雪白": "BAI", "白": "BAI", "白色": "BAI", "纯白": "CHUNBAI", "象牙白": "XIANG",
    # 黑色系
    "黑": "HEI", "黑色": "HEI", "深黑": "SHENHEI",
    # 灰色系
    "灰": "HUI", "灰色": "HUI", "浅灰": "QHUI", "深灰": "SHENHUI", "中灰": "ZHONGH",
    # 紫色系
    "紫": "ZI", "紫色": "ZI", "浅紫": "QZI", "深紫": "SHENZI",
    # 棕色/木纹
    "仿木纹": "MUWEN", "棕": "ZONG", "棕色": "ZONG", "咖啡": "KAFEI",
    # 其他常见
    "奶油": "NAI", "金色": "JIN", "银色": "YIN", "透明": "TOUM",
    "彩色": "CAI", "肤色": "FUSE", "牛仔": "NIU",
}


def create_shopify_csv(
    title: str,
    body_html: str,
    price: str,
    main_image_url: str,
    ai_titles: list[str],
    ai_description: str,
    vendor: str = "",
    spec_options: list[dict] | None = None,
    en_title: str = "",
    en_description: str = "",
) -> Path:
    """生成一行 Shopify 导入格式的 CSV 文件。

    这是 CSV 导出层的对外入口函数。
    整个流程就一件事：把各个模块传来的数据，塞进CSV的对应列。

    Args:
        title: 1688 原始标题（用于生成 Handle）。
        body_html: 1688 详情描述 HTML（放在 Body HTML 列）。
        price: 价格字符串，如 "¥168.00（起批量≥2件）"。
        main_image_url: 主图 URL。
        ai_titles: AI 生成的 3 个标题列表。
        ai_description: AI 生成的卖点描述。
        vendor: 供应商名称（可选）。

    Returns:
        生成的 CSV 文件路径。

    字段映射逻辑（重要，请理解）：
    ┌──────────────────┬──────────────────────────────────────┐
    │ CSV 列名          │ 数据来源                              │
    ├──────────────────┼──────────────────────────────────────┤
    │ Handle           │ 从标题自动生成（拼音转slug）            │
    │ Title            │ AI 生成的第1个标题                     │
    │ Body (HTML)      │ 1688 详情HTML + AI卖点描述拼接           │
    │ Vendor           │ 传入的供应商名（或留空）                 │
    │ Status           │ 固定为 "draft"（运营审核后再发布）       │
    │ Variant SKU      │ 自动生成（基于 handle + 时间戳）         │
    │ Variant Price    │ 从价格字符串中提取数字                    │
    │ Variant Inv Qty  │ 固定 10（v1.0 不处理库存同步）           │
    │ Image URL        │ 1688主图URL                             │
    └──────────────────┴──────────────────────────────────────┘
    """
    logger.info("=" * 50)
    logger.info("开始生成 Shopify CSV")
    logger.info("=" * 50)

    # ── 第1步：生成 Handle ──
    # Handle 是 Shopify 商品的 URL 标识，必须是唯一的、URL 友好的字符串
    # 我们从标题生成：中文字 → 拼音转英文 → 只保留字母数字和连字符
    handle = _generate_handle(title)
    logger.info("生成的 Handle: %s", handle)

    # ── 第2步：选标题 ──
    # 优先用 AI 生成的第1个标题，如果没有就用原始标题
    product_title = ai_titles[0] if ai_titles else title
    logger.info("使用标题: %s", product_title[:40])

    # ── 第3步：拼接 Body HTML ──
    # Body HTML 是商品的详情描述，支持富文本
    # 我们把原始详情HTML + AI卖点描述拼接在一起
    # 这样运营导入后既有原始图文详情，又有AI生成的专业描述
    combined_body = _build_body_html(body_html, ai_description)
    logger.info("Body HTML 长度: %d 字符", len(combined_body))

    # ── 第4步：提取价格 ──
    # 从价格字符串（如 "¥168.00（起批量≥2件）"）中提取纯数字
    clean_price = _extract_price(price)
    logger.info("提取价格: %s", clean_price)

    # ── 第5步：写入 CSV ──
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = CSV_FILENAME_TEMPLATE.format(timestamp=timestamp)
    csv_path = OUTPUT_DIR / filename

    # ── 判断是否有规格选项（变体） ──
    # 如果 spec_options 不为空，拆成多行输出（每行一个规格值）
    # 否则输出单行（v1.0 兼容）
    has_variants = bool(spec_options and spec_options[0].get("values"))

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=SHOPIFY_CSV_HEADERS)
        writer.writeheader()

        if has_variants:
            # ── 多规格模式：第一行为商品基本信息，后面每行一个变体 ──
            option_name = spec_options[0]["name"]
            variant_values = spec_options[0]["values"]
            logger.info("多规格模式: %s (%d 个变体)", option_name, len(variant_values))

            for i, val in enumerate(variant_values):
                # 生成变体 SKU: handle + 颜色英文后缀
                suffix = _spec_to_sku_suffix(val)
                variant_sku = f"{handle}-{suffix}"

                # 第1行（i=0）带 Body HTML 和完整信息
                # 后续行只填变体相关字段，其他留空（Shopify 会继承）
                writer.writerow({
                    "Handle": handle,
                    "Title": product_title if i == 0 else "",
                    "Title (EN)": en_title if i == 0 else "",
                    "Body (HTML)": combined_body if i == 0 else "",
                    "Body HTML (EN)": _build_en_body(en_description) if i == 0 else "",
                    "Vendor": vendor if i == 0 else "",
                    "Status": "draft" if i == 0 else "",
                    "Option1 Name": option_name if i == 0 else "",
                    "Option1 Value": val,
                    "Variant SKU": variant_sku,
                    "Variant Price": clean_price,
                    "Variant Inventory Qty": DEFAULT_INVENTORY_QTY,
                    "Image URL": main_image_url if i == 0 else "",
                })
                logger.info("  变体 %s: SKU=%s", val, variant_sku)
        else:
            # ── 单规格模式：跟 v1.0 一样输出一行 ──
            sku = f"{handle}-{datetime.now().strftime('%Y%m%d')}"
            logger.info("单规格模式, SKU: %s", sku)
            writer.writerow({
                "Handle": handle,
                "Title": product_title,
                "Title (EN)": en_title,
                "Body (HTML)": combined_body,
                "Body HTML (EN)": _build_en_body(en_description),
                "Vendor": vendor,
                "Status": "draft",
                "Option1 Name": "",
                "Option1 Value": "",
                "Variant SKU": sku,
                "Variant Price": clean_price,
                "Variant Inventory Qty": DEFAULT_INVENTORY_QTY,
                "Image URL": main_image_url,
            })

    logger.info("[OK] CSV 文件已生成: %s", csv_path)
    return csv_path


# ============================================================
# 规格值 → SKU 后缀
# ============================================================


def _spec_to_sku_suffix(spec_value: str) -> str:
    """将中文规格值转为 SKU 后缀（大写英文）。

    优先查映射表，如果没命中则取前4个汉字的首字母。
    例如:
    - "酒红" → "HONG"
    - "奶油黄" → "HUANG"
    - "仿木纹" → "MUWEN"
    - 未命中的 "星空蓝" → "XK"（取前2字首字母）
    """
    # 1. 精确匹配
    if spec_value in SKU_SUFFIX_MAP:
        return SKU_SUFFIX_MAP[spec_value]
    # 2. 包含匹配（检查映射表中的键是否被包含在规格值中）
    for key, suffix in SKU_SUFFIX_MAP.items():
        if key in spec_value:
            return suffix
    # 3. 兜底：取前4个汉字的首字母拼音
    # 用简单的汉字→首字母映射
    letters = []
    for ch in spec_value[:4]:
        if '\u4e00' <= ch <= '\u9fff':
            # 取汉字 Unicode 编码范围映射到 A-Z
            # 这是一个粗略映射，确保生成可读的编码
            idx = (ord(ch) - 0x4e00) // 2000
            if idx < 26:
                letters.append(chr(65 + idx))
            else:
                letters.append("X")
        else:
            letters.append(ch.upper())
    result = "".join(letters)
    return result if result else "VAR"


# ============================================================
# 辅助函数
# ============================================================


def _generate_handle(title: str) -> str:
    """从商品标题生成 URL 友好的 Handle。

    Handle 是 Shopify 的 URL Slug，规则：
    - 只允许小写字母、数字、连字符（-）
    - 不能有空格、中文、特殊字符
    - 每个商品必须唯一

    这里的处理策略：
    1. 去掉特殊字符
    2. 空格和中文替换为连字符
    3. 转小写
    4. 去掉首尾连字符

    注意：这不是真正的拼音转换（需要引入 pypinyin 库），
    v1.0 用英文/数字 + 时间戳来保证唯一性。
    如果标题本身包含英文（如 "Tent"），会保留英文。
    """
    # 提取标题中的英文字母、数字和空格
    # 中文和特殊字符被替换为连字符
    handle = re.sub(r"[^a-zA-Z0-9\s-]", "-", title)
    # 合并连续连字符和空格为单个连字符
    handle = re.sub(r"[\s-]+", "-", handle)
    # 去掉首尾连字符
    handle = handle.strip("-")
    # 转小写
    handle = handle.lower()

    # 如果 handle 为空（标题全是中文的情况），用时间戳
    if not handle:
        handle = f"product-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    # 加上时间戳后缀确保唯一（即使用户导入多个商品也不会冲突）
    timestamp = datetime.now().strftime("%H%M%S")
    handle = f"{handle}-{timestamp}"

    return handle


def _build_body_html(original_html: str, ai_description: str) -> str:
    """拼接最终的 Body HTML。

    组成结构（从上到下）：
    1. AI 生成的卖点描述（包装在 div 中）
    2. 分隔线
    3. 1688 原始详情 HTML

    为什么保留原始详情HTML：
    - 1688的详情页通常包含多张产品细节图
    - Shopify 的 Body HTML 支持图片渲染
    - 保留原始图文详情，比纯文字描述更有说服力

    为什么在前面加AI描述：
    - AI描述的营销感强，放在最前面吸引买家
    - 原始详情放在后面作为补充信息
    """
    parts = []

    # 第1部分：AI 卖点描述
    if ai_description:
        # 把 AI 描述的纯文本转成 HTML 段落
        desc_html = ai_description.replace("\n", "</p><p>")
        parts.append(f'<div class="ai-description"><p>{desc_html}</p></div>')
        parts.append("<hr>")  # 分隔线

    # 第2部分：原始详情 HTML
    if original_html:
        parts.append(original_html)

    return "\n".join(parts)


def _build_en_body(en_description: str) -> str:
    """将英文描述包装成 HTML 段落。

    Args:
        en_description: 英文纯文本描述。

    Returns:
        HTML 格式的描述字符串，空输入返回空字符串。
    """
    if not en_description:
        return ""
    paragraphs = en_description.replace("\n", "</p><p>")
    return f'<div class="en-description"><p>{paragraphs}</p></div>'


def _extract_price(price_str: str) -> str:
    """从价格字符串中提取可用于 CSV 的数字。

    输入可能格式：
    - "¥168.00（起批量≥2件）"
    - "¥168.00 - ¥199.00"
    - "168.00"
    - ""

    输出：
    - "168.00"（单个价格）
    - "168.00"（区间价格取最小值，这是保守策略）

    为什么用 float 再转回字符串：
    确保提取到的是有效的数字格式，而不是"¥168"这样的混合文本。
    """
    if not price_str:
        return "0.00"

    # 提取所有数字（含小数点）
    numbers = re.findall(r"\d+\.?\d*", price_str.replace(",", ""))

    # 过滤掉空字符串
    numbers = [n for n in numbers if n and n != "."]

    if not numbers:
        return "0.00"

    # 取第一个价格（如果是区间价，取最小值）
    # 1688 的价格格式通常是 "¥168.00"，所以第一个数字就是价格
    try:
        price = float(numbers[0])
        return f"{price:.2f}"
    except ValueError:
        return "0.00"


# ============================================================
# 独立测试入口
# ============================================================

if __name__ == "__main__":
    """直接运行本文件可以测试CSV生成功能。

    用法：
        python csv_exporter.py
    """
    import logging

    logging.basicConfig(level=logging.INFO)

    # 模拟数据
    test_title = "户外轻量化徒步帐篷 防水防风双人帐篷"
    test_body = """<div class="detail">
        <p>产品规格：200*150*120cm</p>
        <p>重量：2.1kg</p>
        <p>面料：210T涤纶防水面料</p>
        <img src="https://example.com/detail1.jpg" />
    </div>"""
    test_price = "¥299.00（起批量≥2件）"
    test_image = "https://example.com/main.jpg"
    test_ai_titles = [
        "轻量化徒步帐篷 双人防风防水 户外野营必备",
        "周末露营好伴侣 超轻2人帐篷 轻松出发",
        "爆款户外帐篷 双人防水防风 限时特惠",
    ]
    test_ai_desc = "采用210T涤纶防水面料，PU2000mm防水涂层，有效抵御风雨。7001铝合金杆架，坚韧耐用仅重2.1kg。双门设计通风良好，适合春夏秋三季户外使用。"

    csv_path = create_shopify_csv(
        title=test_title,
        body_html=test_body,
        price=test_price,
        main_image_url=test_image,
        ai_titles=test_ai_titles,
        ai_description=test_ai_desc,
        vendor="1688供货商",
    )

    print(f"\n[OK] CSV 已生成: {csv_path}")

    # 预览 CSV 内容
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        print("\nCSV 内容预览:")
        print("-" * 60)
        print(f.read())
