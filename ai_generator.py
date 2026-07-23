"""
AI商品营销内容生成模块 — AI生成层
===================================
核心功能：将1688采集到的商品信息，通过 DeepSeek API 生成：
- 3个不同风格的营销标题
- 1段200字左右的卖点描述

API调用方式：复用 project2 (shopify-replenishment/ai_analyzer.py) 的完整请求逻辑。
改动点：把"波动原因分析"的 prompt 改为"营销文案生成"的 prompt。

设计思路：
- 为什么不直接在代码里写死标题模板？
  因为不同类目的商品卖点完全不同，AI 能根据采集到的标题和描述
  动态调整风格和措辞，效果比模板好得多。
- 为什么生成3个标题？
  给运营选择空间，不同渠道（首页、搜索、活动页）适合不同标题风格。
"""

import json
import re
from typing import Optional

import requests

from config import DEEPSEEK_API_KEY, DEEPSEEK_API_URL, DEEPSEEK_MODEL
from utils import setup_logger

logger = setup_logger(__name__)


class AIGeneratedContent:
    """AI生成的内容数据类。

    结构化的存储3个标题 + 1段描述。
    用普通类而不是字典，让 IDE 能自动补全字段名。

    Attributes:
        titles: 3个不同风格的标题列表
        description: 200字左右的卖点描述
    """

    def __init__(self, titles: Optional[list[str]] = None, description: str = ""):
        self.titles = titles or []
        self.description = description

    def to_dict(self) -> dict:
        return {
            "titles": self.titles,
            "description": self.description,
        }

    def __repr__(self) -> str:
        return f"AIGeneratedContent(titles={len(self.titles)}, desc_len={len(self.description)})"


def generate_marketing_content(
    product_title: str,
    product_description: str,
    product_price: str = "",
) -> AIGeneratedContent:
    """调用 DeepSeek 生成营销标题和卖点描述。

    这是AI生成层的对外入口函数。

    Args:
        product_title: 1688采集到的原始商品标题。
        product_description: 1688采集到的详情描述（纯文本或HTML）。
        product_price: 价格信息（可选，供AI参考定价）。

    Returns:
        AIGeneratedContent 对象，包含3个标题和1段描述。

    如果 API 调用失败（网络超时、Key无效等），
    会尝试使用本地规则生成降级内容，确保流程不中断。

    Prompt 设计思路（重要，请理解）：
    1. 给AI设定角色：资深电商运营
    2. 给出明确的输出格式要求（方便程序解析）
    3. 指定3种标题风格（功能型、场景型、卖点型），避免AI随意发挥
    4. 描述要求200字左右，覆盖材质/工艺/场景/售后
    5. 用温度 0.7（适中创意性），不高不低
    """
    # ── 检查 API Key 是否配置 ──
    if not DEEPSEEK_API_KEY:
        logger.warning("DEEPSEEK_API_KEY 未配置，使用本地降级方案")
        return _fallback_generate(product_title)

    # ── 从HTML中提取纯文本（去掉HTML标签） ──
    clean_description = _clean_html(product_description)
    # 截断过长文本（DeepSeek上下文有限，且描述太长会让AI抓不住重点）
    if len(clean_description) > 2000:
        clean_description = clean_description[:2000] + "……"

    # ── 构建 Prompt ──
    # 这是最重要的部分——直接决定AI输出质量
    prompt = f"""你是一位资深的电商运营专家，擅长将1688的商品信息改写成适合Shopify的营销文案。
请根据以下商品信息，生成营销内容。

=== 重要规则（必须遵守） ===
1. 【目标客群】最终买家是C端零售消费者（在Shopify个人店铺购物），不是批发客户。
   如果1688描述中出现"起批量""批发""定制""OEM"等B端字眼，请忽略，不要写进营销文案。
2. 【禁用词汇】标题和描述中严禁出现以下极限词：
   "爆款""销量第一""最""第一""首选""百分百""绝对""永不"
   违反此规则可能导致平台处罚，请务必注意。
3. 卖点描述请围绕"终端消费者的使用体验"来写，不是"批发商的采购优势"。

=== 商品信息 ===
标题：{product_title}
价格：{product_price}
描述：{clean_description}

=== 输出要求（严格遵守格式） ===
请生成以下内容：

【标题1-功能型】一个侧重于产品功能和参数的标题，30字以内
【标题2-场景型】一个侧重于使用场景和用户需求的标题，30字以内
【标题3-卖点型】一个侧重于核心卖点和促销感的标题，30字以内

【卖点描述】一段约200字的商品卖点描述，包含：
- 产品的材质和工艺亮点
- 适用场景和人群
- 核心功能优势
- 售后/品质保障说明

注意：三个标题风格要明显不同，不能只是换词。描述要自然流畅，不要堆砌关键词。"""

    logger.info("正在调用 DeepSeek API 生成营销内容...")

    try:
        # ── 调用 DeepSeek API ──
        # 这里的请求格式完全复用 project2 ai_analyzer.py 的逻辑：
        # - POST 请求到 DEEPSEEK_API_URL
        # - Authorization: Bearer 认证
        # - 请求体包含 model / messages / temperature / max_tokens
        resp = requests.post(
            DEEPSEEK_API_URL,
            headers={
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": DEEPSEEK_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是一个电商文案撰写专家，擅长将中文商品信息改写成营销文案。",
                    },
                    {"role": "user", "content": prompt},
                ],
                # temperature=0.7 平衡创意和稳定性
                # 0.3=保守(几乎每次一样)  0.7=适度创意  1.0=天马行空
                "temperature": 0.7,
                # max_tokens=800 足够生成3个标题+200字描述
                "max_tokens": 800,
            },
            # 超时15秒——DeepSeek API 通常3-5秒返回
            timeout=15,
        )

        # ── 检查响应状态 ──
        if resp.status_code == 200:
            result = resp.json()
            content = result["choices"][0]["message"]["content"].strip()
            logger.info("[OK] DeepSeek API 返回成功（长度: %d 字符）", len(content))

            # ── 解析AI返回的内容 ──
            ai_content = _parse_ai_response(content)
            if ai_content.titles and ai_content.description:
                return ai_content
            else:
                logger.warning("AI返回内容格式不符合预期，尝试重新解析")
                # 如果解析失败，尝试用更宽松的方式解析
                ai_content = _parse_ai_response_fallback(content)
                if ai_content.titles:
                    return ai_content

        else:
            logger.error(
                "DeepSeek API 返回异常: HTTP %d - %s",
                resp.status_code,
                resp.text[:200],
            )

    except requests.exceptions.Timeout:
        logger.warning("DeepSeek API 超时（15秒无响应）")
    except requests.exceptions.ConnectionError:
        # 有时首次 SSL 握手会失败（Windows + Python 3.14 间歇性 bug），重试一次
        logger.warning("DeepSeek API 连接失败，5秒后重试...")
        import time
        time.sleep(5)
        try:
            resp = requests.post(
                DEEPSEEK_API_URL,
                headers={
                    "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": DEEPSEEK_MODEL,
                    "messages": [
                        {
                            "role": "system",
                            "content": "你是一个电商文案撰写专家，擅长将中文商品信息改写成营销文案。",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.7,
                    "max_tokens": 800,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                result = resp.json()
                content = result["choices"][0]["message"]["content"].strip()
                logger.info("[OK] DeepSeek API 重试成功（长度: %d 字符）", len(content))
                ai_content = _parse_ai_response(content)
                if ai_content.titles and ai_content.description:
                    return ai_content
                ai_content = _parse_ai_response_fallback(content)
                if ai_content.titles:
                    return ai_content
            logger.warning("DeepSeek API 重试仍然失败: HTTP %d", resp.status_code)
        except Exception as e2:
            logger.warning("DeepSeek API 重试也失败了: %s", e2)
    except Exception as e:
        logger.warning("DeepSeek API 调用异常: %s", e)

    # ── 所有API尝试都失败了，使用本地降级方案 ──
    logger.warning("AI生成失败，使用本地降级方案")
    return _fallback_generate(product_title)


# ============================================================
# AI 返回结果解析
# ============================================================


def _parse_ai_response(content: str) -> AIGeneratedContent:
    """从AI返回的文本中提取结构化的标题和描述。

    AI返回的格式应该是：
        【标题1-功能型】xxx
        【标题2-场景型】xxx
        【标题3-卖点型】xxx
        【卖点描述】xxx

    我们通过正则表达式提取这些标记对之间的内容。

    为什么用【】标记而不是JSON：
    - AI 对格式的要求越自然，输出质量越高
    - 强制要求 JSON 输出经常导致格式错误
    - 【】标记对中文AI来说更自然
    """
    titles = []
    description = ""

    # 提取3个标题
    for i in range(1, 4):
        # 匹配 【标题N-XXX】后面的内容
        pattern = rf"【标题{i}[-—－][^】]*】\s*(.+?)(?=\n【|$)"
        match = re.search(pattern, content, re.DOTALL)
        if match:
            title = match.group(1).strip()
            # 清理：去掉换行和多余空格
            title = re.sub(r"\s+", " ", title)
            if title:
                titles.append(title)

    # 提取描述
    desc_match = re.search(r"【卖点描述】\s*(.+?)(?=\n【|$)", content, re.DOTALL)
    if desc_match:
        description = desc_match.group(1).strip()
        # 清理连续换行
        description = re.sub(r"\n{2,}", "\n", description)

    return AIGeneratedContent(titles=titles, description=description)


def _parse_ai_response_fallback(content: str) -> AIGeneratedContent:
    """宽松解析：如果标准解析失败了，尝试用更灵活的方式提取。

    有时候AI不按格式来（比如少了【】标记），
    这个函数尝试从文本中直接提取有用的部分。
    """
    lines = content.strip().split("\n")
    titles = []
    description = ""

    for line in lines:
        line = line.strip()
        if not line:
            continue

        # 尝试识别标题行（以数字开头、或含"标题"二字）
        if ("标题" in line or "标题" in line) and len(line) < 60:
            # 去掉"标题N"前缀，取后面的内容
            clean = re.sub(r"^[【\(]?标题\d*[）\)]?[-:：\s]*", "", line)
            if clean and len(clean) < 50:
                titles.append(clean)

        # 尝试识别描述行（较长的段落）
        elif len(line) > 50 and not description:
            description = line

    # 如果按行没找到，用整个文本的前面部分当标题，后面当描述
    if not titles:
        # 取前3行作为标题
        for line in lines[:3]:
            line = line.strip().lstrip("0123456789.-、 ）)").strip()
            if line and len(line) < 50:
                titles.append(line)

    return AIGeneratedContent(titles=titles, description=description)


# ============================================================
# 本地降级方案
# ============================================================


def _fallback_generate(original_title: str) -> AIGeneratedContent:
    """当AI API不可用时的本地降级方案。

    原理：基于原始标题做一些简单的模板化改写。
    虽然效果不如AI，但能保证流程不中断。

    生成3个标题：
    1. 功能型：直接使用原标题
    2. 场景型：加"适用于"前缀
    3. 卖点型：加"热销/爆款"前缀

    描述：用模板生成一段简单描述。
    """
    logger.info("使用本地降级方案生成内容")

    # 清理标题：去掉过长的部分
    clean = original_title.strip()
    if len(clean) > 50:
        clean = clean[:50] + "…"

    titles = [
        clean,  # 功能型（原标题）
        f"【适用多场景】{clean}",  # 场景型
        f"【热销爆款】{clean}",  # 卖点型
    ]

    description = (
        f"{clean}，品质保证，源头工厂直供。\n"
        f"采用优质材料制作，工艺精湛，经久耐用。\n"
        f"适用于多种场景，满足您的不同需求。\n"
        f"库存充足，48小时内发货，售后无忧。"
    )

    return AIGeneratedContent(titles=titles, description=description)


# ============================================================
# HTML清理工具
# ============================================================


def _clean_html(html_text: str) -> str:
    """从HTML中提取纯文本。

    原理：
    1. 用 BeautifulSoup 去掉所有HTML标签
    2. 如果有图片，用 [图片] 占位
    3. 合并多余换行和空格

    为什么不直接用正则：
    HTML 结构复杂，正则容易漏掉嵌套标签。
    BeautifulSoup 是专业的HTML解析器，处理更可靠。
    """
    if not html_text:
        return ""

    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html_text, "html.parser")

        # 移除 script 和 style 标签
        for tag in soup.find_all(["script", "style"]):
            tag.decompose()

        # 获取纯文本
        text = soup.get_text(separator="\n")

        # 合并空行
        text = re.sub(r"\n{3,}", "\n\n", text)

        # 去掉首尾空白
        text = text.strip()

        return text

    except Exception:
        # 如果 BeautifulSoup 解析失败（比如不是合法HTML），直接当文本处理
        text = re.sub(r"<[^>]+>", "", html_text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:2000]


# ============================================================
# 独立测试入口
# ============================================================

if __name__ == "__main__":
    """直接运行本文件可以测试AI生成功能。

    用法：
        python ai_generator.py

    会使用内置的测试数据进行生成测试。
    """
    import logging

    logging.basicConfig(level=logging.INFO)

    # 测试数据
    test_title = "户外轻量化徒步帐篷 防水防风双人帐篷 野营露营装备 2人帐篷"
    test_desc = """
    产品名称：轻量化徒步帐篷
    规格：200*150*120cm
    重量：2.1kg
    面料：210T涤纶防水面料，PU2000mm防水涂层
    撑杆：7001铝合金杆，坚韧耐用
    底部：150D牛津布，耐磨防潮
    配件：地钉8根，风绳4根，收纳袋1个
    特点：双门设计，通风良好；顶部有挂钩可挂灯；内部有储物袋
    适用人数：2人
    适用季节：三季（春夏秋）
    """

    result = generate_marketing_content(test_title, test_desc, "¥299")

    print("\n" + "=" * 50)
    print("AI生成结果:")
    for i, title in enumerate(result.titles, 1):
        print(f"  标题{i}: {title}")
    print(f"\n  卖点描述:\n{result.description}")
    print("=" * 50)
