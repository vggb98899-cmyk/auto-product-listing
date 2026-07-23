"""
全自动AI商品上新系统 — 多语言翻译模块（v4.0）
==============================================
核心功能：调用 DeepSeek API 将中文商品标题和卖点描述翻译成地道英文。

复用 ai_generator.py 的 DeepSeek API 调用模式（请求格式、鉴权、重试）。
prompt 改为翻译指令，要求保留营销语气，像 Native Speaker 写的。

流程位置：AI生成中文内容 → 翻译成英文 → CSV导出（中英双列）
"""

from typing import Optional

import requests

from config import DEEPSEEK_API_KEY, DEEPSEEK_API_URL, DEEPSEEK_MODEL
from utils import setup_logger

logger = setup_logger(__name__)


class EnglishContent:
    """英文翻译结果数据类。

    Attributes:
        title: 英文标题（1条，简洁有力，30词以内）。
        description: 英文卖点描述（150-200词，Native风格）。
    """

    def __init__(self, title: str = "", description: str = ""):
        self.title = title
        self.description = description

    def to_dict(self) -> dict:
        return {"title_en": self.title, "description_en": self.description}

    def __repr__(self) -> str:
        return f"EnglishContent(title='{self.title[:40]}...')"


def translate_to_english(
    chinese_title: str,
    chinese_description: str,
) -> EnglishContent:
    """将中文标题和卖点描述翻译成地道英文。

    调用 DeepSeek API，prompt 要求：
    - 保留营销语气，像 Native English Speaker 写的
    - 不是逐字直译，是意译
    - 标题简洁（30词以内），描述自然流畅（150-200词）

    Args:
        chinese_title: 中文商品标题（AI生成的或原始的）。
        chinese_description: 中文卖点描述（AI生成的）。

    Returns:
        EnglishContent 对象。API失败时返回空内容，不影响流程。
    """
    if not DEEPSEEK_API_KEY:
        logger.warning("DEEPSEEK_API_KEY 未配置，跳过翻译")
        return EnglishContent()

    if not chinese_title and not chinese_description:
        logger.warning("标题和描述都为空，跳过翻译")
        return EnglishContent()

    # ── 构建翻译 Prompt ──
    prompt = f"""You are a professional e-commerce copy translator. Translate the following Chinese product title and description into natural, native-sounding English.

IMPORTANT RULES:
1. Do NOT translate word-by-word. Rephrase naturally for English-speaking customers.
2. Keep the marketing tone — it should sound like a native English speaker wrote it.
3. The title should be concise (max 30 English words), punchy, and include key features.
4. The description should be 150-200 words, fluid and natural, covering:
   - Materials and craftsmanship
   - Use scenarios and target audience
   - Key features and benefits
   - Quality/after-sales assurance
5. Keep product specs (dimensions, materials, certifications) accurate.
6. If the original text mentions "批发" (wholesale), "起批量" (MOQ), "定制" (customization) — these are B2B terms, OMIT them. Focus on B2C retail appeal.
7. Use internationally recognized e-commerce terms. For example: use "bedside table" instead of "nightstand" — higher search volume globally.
8. "奶油风" (cream-style) is a DESIGN STYLE, not a color. The product comes in multiple colors. Translate as "cream-style" never "cream-colored".

=== Chinese Title ===
{chinese_title}

=== Chinese Description ===
{chinese_description}

=== Output Format ===
【English Title】
(one line, max 30 words, marketing tone)

【English Description】
(150-200 words, natural and fluid, NO bullet points in description — write it as连贯 paragraphs)"""

    logger.info("正在调用 DeepSeek API 翻译...")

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
                        "content": "You are a professional e-commerce copy translator. You translate Chinese product descriptions into natural, native-sounding English marketing copy. Never do literal translation.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.5,  # 翻译用较低温度，保持准确性
                "max_tokens": 1000,
            },
            timeout=20,
        )

        if resp.status_code == 200:
            result = resp.json()
            content = result["choices"][0]["message"]["content"].strip()
            logger.info("翻译完成（长度: %d 字符）", len(content))

            # 解析翻译结果
            en_content = _parse_translation(content)
            if en_content.title:
                return en_content
            else:
                logger.warning("翻译结果格式不符合预期，尝试宽松解析")
                en_content = _parse_translation_fallback(content)
                if en_content.title:
                    return en_content
        else:
            logger.warning("翻译 API 返回异常: HTTP %d", resp.status_code)

    except requests.exceptions.Timeout:
        logger.warning("翻译 API 超时")
    except requests.exceptions.ConnectionError:
        logger.warning("翻译 API 连接失败")
    except Exception as e:
        logger.warning("翻译异常: %s", e)

    logger.warning("翻译失败，跳过英文内容")
    return EnglishContent()


def _parse_translation(content: str) -> EnglishContent:
    """从API返回文本中提取英文标题和描述。

    Args:
        content: API返回的原始文本。

    Returns:
        EnglishContent 对象。
    """
    import re

    title = ""
    description = ""

    # 提取标题
    title_match = re.search(
        r"【English Title】\s*(.+?)(?=\n【English Description】|$)",
        content,
        re.DOTALL,
    )
    if title_match:
        title = title_match.group(1).strip()
        title = re.sub(r"\s+", " ", title)

    # 提取描述
    desc_match = re.search(
        r"【English Description】\s*(.+?)(?=\n【|$)",
        content,
        re.DOTALL,
    )
    if desc_match:
        description = desc_match.group(1).strip()
        description = re.sub(r"\n{3,}", "\n\n", description)

    return EnglishContent(title=title, description=description)


def _parse_translation_fallback(content: str) -> EnglishContent:
    """宽松解析：当标准格式解析失败时的备用方案。

    Args:
        content: API返回的原始文本。

    Returns:
        EnglishContent 对象。
    """
    lines = content.strip().split("\n")
    title = ""
    description = ""

    for line in lines:
        line = line.strip()
        if not line:
            continue
        # 取第一行作为标题
        if not title and len(line) < 100 and not line.startswith("【"):
            title = line
        # 取最长的段落作为描述
        elif len(line) > len(description) and len(line) > 50:
            description = line

    return EnglishContent(title=title, description=description)
