"""
飞书商品上新通知模块 — 通知层
=================================
核心功能：通过飞书自定义机器人 Webhook，发送商品上新结果通知。

来源说明：本文件从 shopify-replenishment/feishu_notifier.py 裁剪而来。
复用了以下核心逻辑：
- FeishuNotifier 类结构
- _send_card() 方法 — 飞书 Interactive Card 发送
- _build_card() 方法 — 卡片 JSON 构建
- 颜色常量

删除的部分：
- _send_normal_message / _send_over_limit_message 等补货专有方法
- _send_summary_message 补货摘要

新增的部分：
- send_product_notification() — 发送商品上新通知

消息内容包含：
1. AI 生成的3个标题预览
2. AI 生成的卖点描述预览
3. CSV 文件路径
4. 运营操作指引
"""

import json
from datetime import datetime
from pathlib import Path

import requests

from config import FEISHU_WEBHOOK_URL, OUTPUT_DIR
from utils import setup_logger

logger = setup_logger(__name__)

# ── 飞书卡片颜色常量 ──────────────────────────────────────
COLOR_GREEN = "green"
COLOR_BLUE = "blue"
COLOR_PURPLE = "purple"


class FeishuNotifier:
    """飞书消息推送器。

    通过配置的 Webhook URL 推送商品上新通知到飞书群。
    若 Webhook URL 未配置，所有操作仅记录日志（不报错）。

    复用自 shopify-replenishment/feishu_notifier.py，去掉了补货专有逻辑。
    """

    def __init__(self) -> None:
        self._webhook_url = FEISHU_WEBHOOK_URL
        self._enabled = bool(self._webhook_url)
        if not self._enabled:
            logger.warning("[!] FEISHU_WEBHOOK_URL 未配置，消息将仅记录日志不推送")

    # ============================================================
    # 公开接口
    # ============================================================

    def send_product_notification(
        self,
        csv_path: Path,
        ai_titles: list[str],
        ai_description: str,
        product_title: str = "",
        spec_options: list[dict] | None = None,
        en_title: str = "",
        en_description: str = "",
        scene_path: Optional[Path] = None,
    ) -> bool:
        """发送商品上新通知到飞书群。

        这是通知层的对外入口函数。
        发送一条飞书 Interactive Card 消息，包含：
        - AI 生成的标题预览
        - AI 卖点描述预览
        - CSV 文件路径
        - 运营操作指引

        Args:
            csv_path: 生成的 CSV 文件路径。
            ai_titles: AI 生成的 3 个标题列表。
            ai_description: AI 生成的卖点描述。
            product_title: 商品标题（可选，用于消息标题）。

        Returns:
            发送成功返回 True。
        """
        # ── 构建消息内容 ──
        title_preview = "\n".join(
            f"{i+1}. {t}" for i, t in enumerate(ai_titles[:3])
        )

        desc_preview = ai_description[:200] if ai_description else "（无）"

        # ── 构建英文预览 ──
        en_preview = ""
        if en_title:
            en_preview = f"\n**🌐 英文标题：** {en_title}\n"
            if en_description:
                en_preview += f"**英文描述：** {en_description[:150]}...\n"

        # ── 构建变体预览 ──
        variant_preview = ""
        if spec_options and spec_options[0].get("values"):
            vals = spec_options[0]["values"]
            name = spec_options[0]["name"]
            vals_str = "、".join(vals)
            variant_preview = f"\n**🔘 {name}（共{len(vals)}色）：** {vals_str}\n"

        content = (
            f"**【全自动AI商品上新系统】商品上新通知**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"**商品标题：** {product_title or ai_titles[0] if ai_titles else '未知'}\n"
            f"\n"
            f"**AI 生成标题（3个风格）：**\n"
            f"{title_preview}\n"
            f"\n"
            f"**AI 卖点描述：**\n"
            f"{desc_preview}\n"
            f"{en_preview}\n"
            f"{variant_preview}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"**📎 CSV 文件位置：**\n"
            f"`{csv_path}`\n"
            f"{_scene_line(scene_path)}\n"
            f"**👉 操作指引：**\n"
            f"1. 打开 Shopify 后台 → 商品 → 导入\n"
            f"2. 选择上述 CSV 文件\n"
            f"3. 确认商品信息后发布\n"
            f"4. 图片可能需要手动补传（如有缺失）\n"
            f"\n"
            f"⏰ 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )

        # ── 发送消息 ──
        display_title = f"📦 商品上新 - {product_title[:30] if product_title else '新商品'}"
        return self._send_card(
            content_markdown=content,
            title=display_title,
            color=COLOR_GREEN,
        )

    def send_error_notification(self, error_message: str, stage: str = "") -> bool:
        """发送错误通知到飞书群。

        当流程中某个步骤出错时调用，让运营知道出了什么问题。

        Args:
            error_message: 错误描述。
            stage: 出错的阶段名称（如"采集"、"AI生成"等）。

        Returns:
            发送成功返回 True。
        """
        stage_tag = f"【{stage}】" if stage else ""
        content = (
            f"**[x] 商品上新流程出错 {stage_tag}**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"错误信息：\n"
            f"`{error_message}`\n"
            f"\n"
            f"⏰ 时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"请检查日志文件获取详细错误信息。"
        )
        return self._send_card(
            content_markdown=content,
            title=f"[x] 上新失败 {stage_tag}",
            color="red",
        )

    def send_batch_summary(self, results: dict) -> bool:
        """发送批量处理汇总通知。

        Args:
            results: batch_processor.run_batch() 的返回结果。
                    格式：{"success": [...], "failed": [...]}
        """
        success_list = results.get("success", [])
        failed_list = results.get("failed", [])

        total = len(success_list) + len(failed_list)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # ── 成功列表 ──
        success_lines = []
        for s in success_list:
            title_preview = s.get("title", "")[:30] if s.get("title") else "（无标题）"
            csv_name = Path(s["csv"]).name if s.get("csv") else ""
            success_lines.append(f"  [OK] {title_preview} → {csv_name}")

        # ── 失败列表 ──
        failed_lines = []
        for f in failed_list:
            url_short = f.get("url", "")[:40]
            err_short = str(f.get("error", ""))[:60]
            failed_lines.append(f"  [x] {url_short}")
            failed_lines.append(f"      原因: {err_short}")

        # ── 构建消息 ──
        parts = [
            f"**【全自动AI商品上新系统】批量处理完成**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"共处理 {total} 个链接\n"
            f"  [OK] 成功: {len(success_list)}\n"
            f"  [x] 失败: {len(failed_list)}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━",
        ]

        if success_lines:
            parts.append("**成功列表：**\n" + "\n".join(success_lines))

        if failed_lines:
            parts.append("**失败列表：**\n" + "\n".join(failed_lines))

        parts.append(
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📎 CSV 文件目录: `{OUTPUT_DIR}`\n"
            f"⏰ {now}"
        )

        content = "\n\n".join(parts)
        color = "red" if failed_list else "green"
        title = f"批量处理完成 ({len(success_list)}/{total})"

        return self._send_card(content_markdown=content, title=title, color=color)

    # ============================================================
    # 发送（复用 project2 的核心逻辑）
    # ============================================================

    def _send_card(
        self,
        content_markdown: str,
        title: str = "系统通知",
        color: str = COLOR_BLUE,
    ) -> bool:
        """发送飞书消息卡片（Interactive Card）。

        这个方法直接复用 shopify-replenishment/feishu_notifier.py 的 _send_card()，
        只做了微小的参数调整。

        原理：
        1. 构建一个符合飞书卡片消息格式的 JSON
        2. POST 到 Webhook URL
        3. 检查返回的 code 是否为 0（飞书 API 的成功标志）

        Args:
            content_markdown: 卡片正文内容（支持 Markdown 格式）。
            title: 卡片标题（显示在卡片顶部）。
            color: 卡片主题色（green/blue/red/yellow等）。

        Returns:
            发送成功返回 True。
        """
        if not self._enabled:
            logger.info(f"[飞书模拟] 标题: {title}")
            logger.info(f"[飞书模拟] 内容:\n{content_markdown}")
            return True

        card = self._build_card(title, content_markdown, color)
        payload = {
            "msg_type": "interactive",
            "card": card,
        }

        try:
            resp = requests.post(
                self._webhook_url,
                json=payload,
                timeout=15,
            )
            if resp.status_code == 200:
                body = resp.json()
                if body.get("code") == 0:
                    logger.debug("[OK] 飞书消息发送成功: %s", title)
                    return True
                else:
                    logger.error(
                        "[x] 飞书 API 返回错误: %s", body.get("msg", "未知")
                    )
            else:
                logger.error(
                    "[x] 飞书 Webhook HTTP %d: %s",
                    resp.status_code,
                    resp.text[:200],
                )
        except requests.RequestException as e:
            logger.error("[x] 飞书 Webhook 请求失败: %s", e)

        return False

    @staticmethod
    def _scene_line(scene_path: Optional[Path]) -> str:
        """生成场景图信息行（用于飞书通知）。"""
        if scene_path and scene_path.exists():
            return f"\n**[scene] 场景图已生成：** `{scene_path}`（请手动上传至商品描述）\n"
        return "\n"


def _build_card(self, title: str, content: str, color: str) -> dict:
        """构建飞书 Interactive Card JSON。

        飞书卡片消息包含两部分：
        1. header（头部）：标题 + 主题色
        2. elements（正文）：支持多段内容

        这里只用了一个 element（markdown），
        如果以后需要更复杂的布局（如按钮、图片）可以扩展。

        Args:
            title: 卡片标题。
            content: Markdown 正文。
            color: 主题色。

        Returns:
            卡片 JSON 字典。
        """
        return {
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": title[:128],  # 飞书限制标题长度128字符
                },
                "template": color,
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": content,
                },
            ],
        }


# ============================================================
# 独立测试入口
# ============================================================

if __name__ == "__main__":
    """直接运行本文件可以测试飞书通知功能。

    用法：
        python notifier.py

    注意：需要先在 .env 中配置 FEISHU_WEBHOOK_URL。
    """
    import logging

    logging.basicConfig(level=logging.INFO)

    notifier = FeishuNotifier()

    # 测试数据
    test_titles = [
        "轻量化徒步帐篷 双人防风防水 户外野营必备",
        "周末露营好伴侣 超轻2人帐篷 轻松出发",
        "爆款户外帐篷 双人防水防风 限时特惠",
    ]
    test_desc = "采用210T涤纶防水面料，PU2000mm防水涂层，有效抵御风雨。7001铝合金杆架，坚韧耐用仅重2.1kg。双门设计通风良好，适合春夏秋三季户外使用。"

    result = notifier.send_product_notification(
        csv_path=Path("output/shopify_product_20250101_120000.csv"),
        ai_titles=test_titles,
        ai_description=test_desc,
        product_title="户外帐篷",
    )

    if result:
        print("[OK] 飞书通知发送成功（或已记录日志）")
    else:
        print("[!] 飞书通知未发送（Webhook 未配置或发送失败）")
