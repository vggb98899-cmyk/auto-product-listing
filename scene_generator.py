"""
全自动AI商品上新系统 — AI场景图生成模块（v5.0）
==============================================
核心功能：用 diffusers + 本地SD模型 生成北欧风场景图。

方案：
- 直接用 diffusers 加载本地 SDXL 模型，无需 Docker/ComfyUI
- CPU 生图约 5-8 分钟/张，GPU 可缩短到 10-20秒

流程：
  加载SD模型 → 输入场景Prompt → 生成1024x1024场景图 
  → 保存到 output/images/{handle}/scene/scene_1.jpg
"""

import time
from pathlib import Path
from typing import Optional

from config import OUTPUT_DIR
from utils import setup_logger

logger = setup_logger(__name__)

# SD 模型路径（用户已下载）
SD_MODEL_PATH = Path(r"D:\Reasonix\comfyui-deploy\models\checkpoints\sd_xl_base.safetensors")

# 场景图输出目录
SCENE_OUTPUT_DIR = OUTPUT_DIR / "images"

# 场景生成 Prompt
SCENE_PROMPT = (
    "masterpiece, best quality, commercial lifestyle photography, "
    "Nordic cream-style table lamp on wooden bedside table, "
    "soft warm lighting, cozy bedroom atmosphere, white bedding, "
    "small green plant decoration, interior photography, "
    "warm tones, elegant composition, highly detailed, inviting"
)

NEGATIVE_PROMPT = (
    "text, watermark, signature, logo, low quality, blurry, "
    "deformed, bad anatomy, messy, cluttered, hard lighting, "
    "overexposed, cold, empty, unwelcoming"
)

# 全局缓存模型（避免每次重新加载）
_pipe = None


def generate_scene_image(
    product_image_path: Optional[Path] = None,
    handle: str = "",
    prompt_override: str = "",
) -> Optional[Path]:
    """生成商品场景图。

    使用 diffusers 加载本地 SDXL 模型，根据场景 Prompt 生成
    1024x1024 北欧风卧室场景图。

    Args:
        product_image_path: 保留参数，暂不使用（txt2img模式）。
        handle: 商品 Handle，用于输出目录命名。
        prompt_override: 自定义 Prompt。

    Returns:
        场景图路径，失败返回 None。
    """
    global _pipe

    # ── 检查模型文件是否存在 ──
    if not SD_MODEL_PATH.exists():
        logger.warning("SD 模型不存在: %s", SD_MODEL_PATH)
        return None

    # ── 加载模型（只加载一次，后续复用） ──
    if _pipe is None:
        logger.info("加载 SD 模型（首次约30秒，后续复用）...")
        try:
            from diffusers import StableDiffusionXLPipeline
            import torch

            _pipe = StableDiffusionXLPipeline.from_single_file(
                str(SD_MODEL_PATH),
                torch_dtype=torch.float32,
            )
            logger.info("模型加载完成")
        except Exception as e:
            logger.warning("模型加载失败: %s", e)
            return None

    # ── 生成场景图 ──
    prompt = prompt_override or SCENE_PROMPT
    logger.info("生成场景图中（CPU约5-8分钟）...")
    logger.info("Prompt: %s", prompt[:60])

    try:
        start = time.time()
        result = _pipe(
            prompt=prompt,
            negative_prompt=NEGATIVE_PROMPT,
            num_inference_steps=5,
            width=1024,
            height=1024,
        )
        image = result.images[0]
        elapsed = time.time() - start
        logger.info("生成完成（%.0f秒）", elapsed)

        # ── 保存图片 ──
        scene_dir = SCENE_OUTPUT_DIR / (handle or "unknown") / "scene"
        scene_dir.mkdir(parents=True, exist_ok=True)
        output_path = scene_dir / "scene_1.jpg"
        image.save(output_path, quality=90)

        logger.info("场景图已保存: %s (%d KB)", output_path, output_path.stat().st_size / 1024)
        return output_path

    except Exception as e:
        logger.warning("场景图生成失败: %s", e)
        return None
