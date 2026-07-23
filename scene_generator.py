"""
全自动AI商品上新系统 — AI场景图生成模块（v5.0）
==============================================
核心功能：调用 ComfyUI API 将商品白底图转为北欧风场景图。

方案选择：
- 首选：ComfyUI 本地生图（免费，用户已部署 docker-compose）
- 备选：走日志提示手动上传（Plan B）

工作流程：
  商品主图 → 发送到ComfyUI → 执行img2img工作流 → 
  → 下载场景图 → 保存到 output/images/{handle}/scene/scene_1.jpg

前置条件（用户需做一次）：
  1. 下载 SD 模型放到 comfyui-deploy/models/
  2. 启动 ComfyUI: docker-compose up -d
"""

import json
import time
import hashlib
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import requests

from config import OUTPUT_DIR
from utils import setup_logger

logger = setup_logger(__name__)

# ComfyUI 配置
COMFYUI_HOST = "127.0.0.1"
COMFYUI_PORT = 8188
COMFYUI_BASE = f"http://{COMFYUI_HOST}:{COMFYUI_PORT}"
API_TIMEOUT = 120  # 生图一般需要30-60秒

# 场景图输出目录
SCENE_OUTPUT_DIR = OUTPUT_DIR / "images"

# ── 场景生成的工作流模板（img2img）──
# 这个 JSON 是一个完整的 ComfyUI 工作流：
# LoadImage → VAEEncode → KSampler(img2img) → VAEDecode → SaveImage
# 运行时替换: {image_filename}, {positive_prompt}, {negative_prompt}
SCENE_WORKFLOW_TEMPLATE = {
    "3": {
        "class_type": "CheckpointLoaderSimple",
        "inputs": {"ckpt_name": "sd_xl_base.safetensors"}
    },
    "10": {
        "class_type": "LoadImage",
        "inputs": {"image": "{image_filename}"}
    },
    "12": {
        "class_type": "VAEEncode",
        "inputs": {
            "pixels": ["10", 0],
            "vae": ["3", 2]
        }
    },
    "6": {
        "class_type": "CLIPTextEncode",
        "inputs": {
            "text": "{positive_prompt}",
            "clip": ["3", 1]
        }
    },
    "7": {
        "class_type": "CLIPTextEncode",
        "inputs": {
            "text": "{negative_prompt}",
            "clip": ["3", 1]
        }
    },
    "13": {
        "class_type": "KSampler",
        "inputs": {
            "seed": 42,
            "steps": 25,
            "cfg": 5.0,
            "sampler_name": "dpmpp_2m",
            "scheduler": "karras",
            "denoise": 0.75,
            "model": ["3", 0],
            "positive": ["6", 0],
            "negative": ["7", 0],
            "latent_image": ["12", 0]
        }
    },
    "8": {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["13", 0],
            "vae": ["3", 2]
        }
    },
    "9": {
        "class_type": "SaveImage",
        "inputs": {
            "filename_prefix": "scene_output",
            "images": ["8", 0]
        }
    }
}


def generate_scene_image(
    product_image_path: Path,
    handle: str = "",
    prompt_override: str = "",
) -> Optional[Path]:
    """生成商品场景图。

    将商品主图（白底图）输入 ComfyUI，执行 img2img 工作流，
    输出北欧风卧室场景图，保存到 output/images/{handle}/scene/。

    Args:
        product_image_path: 商品主图的本地路径。
        handle: 商品 Handle，用于输出目录命名。
        prompt_override: 可选，自定义 prompt，不传则使用默认场景Prompt。

    Returns:
        场景图路径，失败返回 None。
    """
    # ── 检查 ComfyUI 是否在运行 ──
    if not _check_comfyui():
        logger.warning("ComfyUI 未运行，跳过场景图生成")
        logger.info("启动方式: cd comfyui-deploy && docker-compose up -d")
        return None

    # ── 检查输入图片是否存在 ──
    if not product_image_path or not product_image_path.exists():
        logger.warning("商品主图不存在: %s", product_image_path)
        return None

    # ── 第1步：上传图片到 ComfyUI ──
    logger.info("上传图片到 ComfyUI: %s", product_image_path.name)
    image_filename = _upload_image(product_image_path)
    if not image_filename:
        logger.warning("图片上传失败，跳过场景图生成")
        return None

    # ── 第2步：构建 Prompt ──
    if prompt_override:
        positive_prompt = prompt_override
    else:
        positive_prompt = (
            "masterpiece, best quality, commercial lifestyle photography, "
            "Nordic cream-style table lamp on wooden bedside table, "
            "soft warm lighting, cozy bedroom atmosphere, white bedding, "
            "small green plant decoration, interior photography, "
            "warm tones, elegant composition, highly detailed, inviting"
        )

    negative_prompt = (
        "text, watermark, signature, logo, low quality, blurry, "
        "deformed, bad anatomy, messy, cluttered, hard lighting, "
        "overexposed, cold, empty, unwelcoming, amateur photo, "
        "distorted product, wrong proportions"
    )

    # ── 第3步：构建工作流并提交 ──
    workflow = json.loads(json.dumps(SCENE_WORKFLOW_TEMPLATE).format(
        image_filename=image_filename,
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
    ))

    logger.info("提交场景图生成任务...")
    prompt_id = _queue_prompt(workflow)
    if not prompt_id:
        logger.warning("提交任务失败")
        return None

    # ── 第4步：轮询等待完成 ──
    logger.info("等待生成完成（任务ID: %s）...", prompt_id)
    output_images = _wait_for_completion(prompt_id)
    if not output_images:
        logger.warning("生成失败或超时")
        return None

    # ── 第5步：下载生成的图片 ──
    scene_dir = SCENE_OUTPUT_DIR / (handle or "unknown") / "scene"
    scene_dir.mkdir(parents=True, exist_ok=True)
    output_path = scene_dir / "scene_1.jpg"

    downloaded = _download_output(output_images[0], output_path)
    if downloaded:
        logger.info("场景图已生成: %s (%d KB)", output_path, output_path.stat().st_size / 1024)
        return output_path
    else:
        logger.warning("场景图下载失败")
        return None


# ============================================================
# ComfyUI API 交互
# ============================================================


def _check_comfyui() -> bool:
    """检查 ComfyUI 服务是否在运行。"""
    try:
        resp = requests.get(f"{COMFYUI_BASE}/api/object_info", timeout=3)
        return resp.status_code == 200
    except requests.ConnectionError:
        return False


def _upload_image(image_path: Path) -> Optional[str]:
    """上传图片到 ComfyUI 的 input 目录。

    Args:
        image_path: 本地图片路径。

    Returns:
        上传后的文件名（ComfyUI 中的引用名），失败返回 None。
    """
    try:
        with open(image_path, "rb") as f:
            resp = requests.post(
                f"{COMFYUI_BASE}/upload/image",
                files={"image": (image_path.name, f, "image/webp")},
                timeout=30,
            )
        if resp.status_code == 200:
            result = resp.json()
            logger.debug("图片上传成功: %s", result.get("name", image_path.name))
            return result.get("name", image_path.name)
        else:
            logger.warning("图片上传失败: HTTP %d", resp.status_code)
            return None
    except Exception as e:
        logger.warning("图片上传异常: %s", e)
        return None


def _queue_prompt(workflow: dict) -> Optional[str]:
    """提交工作流到 ComfyUI 执行队列。

    Args:
        workflow: ComfyUI 工作流 JSON。

    Returns:
        任务ID（prompt_id），用于后续轮询结果。
    """
    try:
        resp = requests.post(
            f"{COMFYUI_BASE}/prompt",
            json={"prompt": workflow, "client_id": "auto_product_listing"},
            timeout=10,
        )
        if resp.status_code == 200:
            result = resp.json()
            prompt_id = result.get("prompt_id")
            if prompt_id:
                return prompt_id
            logger.warning("提交返回无 prompt_id: %s", result)
        else:
            logger.warning("提交失败: HTTP %d", resp.status_code)
        return None
    except Exception as e:
        logger.warning("提交异常: %s", e)
        return None


def _wait_for_completion(prompt_id: str, max_wait: int = 120) -> Optional[list[str]]:
    """轮询等待 ComfyUI 任务完成。

    Args:
        prompt_id: 任务ID。
        max_wait: 最大等待秒数。

    Returns:
        生成的图片文件名列表，失败返回 None。
    """
    start = time.time()
    history_url = f"{COMFYUI_BASE}/history/{prompt_id}"

    while time.time() - start < max_wait:
        try:
            resp = requests.get(history_url, timeout=5)
            if resp.status_code == 200:
                history = resp.json()
                if prompt_id in history:
                    outputs = history[prompt_id].get("outputs", {})
                    images = []
                    for node_id, node_output in outputs.items():
                        for img in node_output.get("images", []):
                            images.append(img["filename"])
                    if images:
                        logger.info("生成完成: %s", images)
                        return images
        except Exception:
            pass
        time.sleep(3)

    logger.warning("等待超时（%d秒）", max_wait)
    return None


def _download_output(filename: str, save_path: Path) -> bool:
    """从 ComfyUI 下载输出图片。

    Args:
        filename: ComfyUI 输出目录中的文件名。
        save_path: 本地保存路径。

    Returns:
        下载成功返回 True。
    """
    try:
        resp = requests.get(
            f"{COMFYUI_BASE}/view",
            params={"filename": filename, "type": "output"},
            timeout=30,
        )
        if resp.status_code == 200:
            save_path.parent.mkdir(parents=True, exist_ok=True)
            with open(save_path, "wb") as f:
                f.write(resp.content)
            return True
        else:
            logger.warning("下载失败: HTTP %d", resp.status_code)
            return False
    except Exception as e:
        logger.warning("下载异常: %s", e)
        return False
