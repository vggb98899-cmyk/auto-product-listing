"""
全自动AI商品上新系统 — 图片转存模块（v3.0）
==============================================
核心功能：将1688商品图片下载后上传到免费图床（imgbb），
替换CSV中的图片URL，解决Shopify导入时图片裂开的问题。

流程：
  1688图片URL → 下载到本地 → 上传imgbb → 获取公开URL → 替换CSV中的URL

依赖配置：
  IMGBB_TOKEN=你的imgbb secret token  （配置在 .env 中）

imgbb 免费限制：
  - 每天100次上传（v3.0 一次跑9个商品×几张图够用）
  - 总存储1GB
  - 图片永久有效（只要每年有一次访问）
"""

import base64
import hashlib
import time
from pathlib import Path
from typing import Optional

import requests

from config import BASE_DIR, OUTPUT_DIR
from utils import setup_logger

logger = setup_logger(__name__)

# imgbb 临时下载目录
LOCAL_IMAGE_DIR = OUTPUT_DIR / "images"

# imgbb API 端点
IMGBB_UPLOAD_URL = "https://imgbb/api/v2/upload"


def rehost_image(
    image_url: str,
    imgbb_token: str = "",
    handle: str = "",
) -> Optional[str]:
    """将1688商品图片下载到本地 output/images/ 目录。

    完整流程：
    1. 从原始URL下载图片到本地临时目录
    2. 上传到 imgbb
    3. 返回 imgbb 上的公开访问URL

    Args:
        image_url: 原始图片URL（如1688的图片链接）。
        imgbb_token: imgbb 的 Secret Token（从 .env 读取）。
        handle: 商品 Handle（用于本地临时文件命名）。

    Returns:
        转存后的图片URL，失败返回 None。
    """
    if not image_url:
        logger.warning("图片URL为空，跳过转存")
        return None

    if not imgbb_token:
        logger.warning("IMGBB_TOKEN 未配置，跳过图片转存")
        return None

    # ── 第1步：下载图片 ──
    local_path = _download_image(image_url, handle)
    if not local_path:
        return None

    # ── 第2步：上传到 imgbb ──
    new_url = _upload_to_imgbb(local_path, imgbb_token)

    # ── 第3步：清理临时文件 ──
    try:
        local_path.unlink(missing_ok=True)
    except Exception:
        pass

    return new_url


def _download_image(url: str, handle: str = "") -> Optional[Path]:
    """从URL下载图片到本地临时目录。

    Args:
        url: 图片URL。
        handle: 商品标识（用于文件名）。

    Returns:
        本地文件路径，下载失败返回 None。
    """
    # 在 output/images/{handle}/ 下创建子目录
    save_dir = LOCAL_IMAGE_DIR / (handle or "unknown")
    save_dir.mkdir(parents=True, exist_ok=True)

    try:
        logger.info("下载图片: %s", url[:60])
        resp = requests.get(url, timeout=15, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.1688.com/",
        })

        if resp.status_code != 200:
            logger.warning("图片下载失败: HTTP %d", resp.status_code)
            return None

        # 从URL中提取扩展名
        ext = _guess_extension(resp.headers.get("content-type", ""), url)

        # 文件名：handle + 内容MD5前缀（防重复）
        md5_prefix = hashlib.md5(resp.content).hexdigest()[:8]
        safe_handle = handle.replace("/", "_").replace(":", "_") if handle else "img"
        filename = f"{safe_handle}_{md5_prefix}{ext}"
        local_path = save_dir / filename

        with open(local_path, "wb") as f:
            f.write(resp.content)

        logger.info("图片已下载: %s (%d bytes)", local_path.name, len(resp.content))
        return local_path

    except requests.exceptions.Timeout:
        logger.warning("图片下载超时: %s", url[:50])
        return None
    except Exception as e:
        logger.warning("图片下载失败: %s", e)
        return None


def _upload_to_imgbb(image_path: Path, token: str) -> Optional[str]:
    """上传本地图片到 imgbb 图床。

    imgbb API v2 要求：
    - POST 到 https://imgbb/api/v2/upload
    - Header: Authorization: {token}
    - Body: multipart/form-data 带上图片文件

    Args:
        image_path: 本地图片路径。
        token: imgbb Secret Token。

    Returns:
        上传后的公开图片URL，失败返回 None。
    """
    try:
        # imgbb 对上传频率有限制，加0.5秒延迟
        time.sleep(0.5)

        logger.info("上传到 imgbb: %s", image_path.name)

        with open(image_path, "rb") as f:
            resp = requests.post(
                IMGBB_UPLOAD_URL,
                headers={"Authorization": token},
                files={"smfile": (image_path.name, f, "image/png")},
                timeout=30,
            )

        result = resp.json()

        if result.get("code") == "success":
            image_url = result["data"]["url"]
            logger.info("上传成功: %s", image_url)
            return image_url

        elif result.get("code") == "image_repeated":
            # 图片已存在，返回已有URL
            existing_url = result.get("images")
            if existing_url:
                logger.info("图片已存在: %s", existing_url)
                return existing_url

        else:
            logger.warning("上传失败: %s", result.get("message", "未知错误"))

    except requests.exceptions.Timeout:
        logger.warning("imgbb 上传超时")
    except Exception as e:
        logger.warning("imgbb 上传异常: %s", e)

    return None


def _guess_extension(content_type: str, url: str) -> str:
    """从 Content-Type 或 URL 中猜测文件扩展名。

    Args:
        content_type: HTTP响应的 Content-Type。
        url: 原始URL。

    Returns:
        文件扩展名（含.），如 ".jpg"。
    """
    # 优先从 Content-Type 推断
    content_map = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/svg+xml": ".svg",
        "image/bmp": ".bmp",
    }
    for ct, ext in content_map.items():
        if ct in content_type:
            return ext

    # 从URL中提取
    import re
    match = re.search(r"\.(jpg|jpeg|png|gif|webp|svg|bmp)(\?|$)", url.lower())
    if match:
        return f".{match.group(1)}"

    return ".jpg"  # 默认


def cleanup_temp_images(max_age_hours: int = 24) -> int:
    """清理过期的临时图片文件。

    Args:
        max_age_hours: 最大保留时间（小时）。

    Returns:
        删除的文件数量。
    """
    if not TEMP_IMAGE_DIR.exists():
        return 0

    now = time.time()
    removed = 0
    for f in TEMP_IMAGE_DIR.iterdir():
        if f.is_file():
            age_hours = (now - f.stat().st_mtime) / 3600
            if age_hours > max_age_hours:
                f.unlink(missing_ok=True)
                removed += 1
    return removed
