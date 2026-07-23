"""
1688商品详情页采集模块 — 采集层
=================================
核心功能：用 Playwright 打开1688商品详情页，提取：
- 标题
- 价格（含起批量）
- 主图URL
- 详情描述（HTML）
- 规格选项（如有）

连接方式：复用 price_fetcher_1688.py 的思路，通过 CDP 连接已有 Edge 浏览器。
登录检测：复用 1688_scraper_v3.py 的 ensure_login 思路。

注意事项：
1. 1688页面是动态渲染的，必须用 Playwright（不能用 requests）
2. 1688的CSS class名可能变化，使用多个备选选择器
3. 详情页的"详情描述"区域通常是懒加载的，需要滚动触发
"""

import re
import time
from datetime import datetime
from typing import Optional

# 第三方库
from playwright.sync_api import Page, sync_playwright
from bs4 import BeautifulSoup

# 项目内部
from config import (
    EDGE_PORT,
    PAGE_LOAD_TIMEOUT,
    ELEMENT_WAIT_TIMEOUT,
    LOG_LEVEL,
)
from utils import setup_logger

logger = setup_logger(__name__)


class ProductInfo:
    """商品信息数据类。

    结构化地存储从1688采集到的所有信息。
    用 dataclass 的平替——普通类+__init__，方便理解字段含义。

    Attributes:
        title: 商品标题
        price: 价格字符串（含起批量信息，如"¥168.00 起批量≥2件"）
        main_image_url: 主图URL
        description_html: 详情描述的原始HTML
        spec_options: 规格选项列表，每个元素是 {"name": "颜色", "values": ["红色","蓝色"]}
    """

    def __init__(
        self,
        title: str = "",
        price: str = "",
        main_image_url: str = "",
        description_html: str = "",
        spec_options: Optional[list[dict]] = None,
    ):
        self.title = title
        self.price = price
        self.main_image_url = main_image_url
        self.description_html = description_html
        self.spec_options = spec_options or []

    def to_dict(self) -> dict:
        """转为字典，方便传给下一个模块（AI生成层）。"""
        return {
            "title": self.title,
            "price": self.price,
            "main_image_url": self.main_image_url,
            "description_html": self.description_html,
            "spec_options": self.spec_options,
        }

    def __repr__(self) -> str:
        return (
            f"ProductInfo(title='{self.title[:30]}...', "
            f"price='{self.price}', "
            f"spec_count={len(self.spec_options)})"
        )


# ============================================================
# 浏览器管理（复用 project2 的 connect_over_cdp 模式）
# ============================================================

# ============================================================
# 浏览器全局缓存（批量模式共用同一个连接）
# ============================================================

_pw_instance = None       # sync_playwright() 实例
_browser_instance = None   # Browser 实例


def close_browser() -> None:
    """关闭全局浏览器连接（批量跑完时调用）。"""
    global _pw_instance, _browser_instance
    if _pw_instance:
        try:
            _pw_instance.stop()
        except Exception:
            pass
    _pw_instance = None
    _browser_instance = None
    logger.info('浏览器连接已关闭')


def init_browser() -> Page:
    """连接已有 Edge 浏览器（CDP 模式），返回可操作的 Page 对象。
    
    批量模式下会缓存浏览器实例，后续调用直接复用。
    
    原理（很重要，请理解）：
    - CDP = Chrome DevTools Protocol，Chrome/Edge 浏览器都支持
    - 启动 Edge 时加 --remote-debugging-port=9222 参数，它就会开一个调试端口
    - Playwright 通过 connect_over_cdp() 连到这个端口，就能"借用"已打开的浏览器
    - 好处：1. 1688 的登录态可以复用（不需要每次重新登录）
    - 好处：2. 能看到浏览器在做什么（调试方便）

    启动Edge调试端口的命令（在运行本脚本之前执行）：
    ```
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --remote-debugging-port=9222 --user-data-dir="D:\\Reasonix\\1688xiangmu\\edge-profile" --no-first-run --no-default-browser-check
    ```

    如果连接失败，最常见的原因是 Edge 没有以调试端口模式启动。
    """
    global _pw_instance, _browser_instance
    
    # 如果已有缓存的浏览器实例且连接正常，直接复用
    if _browser_instance:
        try:
            contexts = _browser_instance.contexts
            if contexts:
                page = contexts[0].new_page()
                page.set_viewport_size({"width": 1920, "height": 1080})
                logger.info("[OK] 复用已有浏览器连接")
                return page
        except Exception:
            logger.warning("浏览器连接已断开，重新创建")
            _browser_instance = None
    
    logger.info("正在连接 Edge 浏览器（CDP 端口 %d）...", EDGE_PORT)
    try:
        _pw_instance = sync_playwright().start()
        _browser_instance = _pw_instance.chromium.connect_over_cdp(
            f"http://127.0.0.1:{EDGE_PORT}"
        )
        # 优先使用已有浏览器上下文（这样可以复用登录 Cookie）
        context = _browser_instance.contexts[0] if _browser_instance.contexts else _browser_instance.new_context()
        page = context.new_page()
        page.set_viewport_size({"width": 1920, "height": 1080})
        logger.info("[OK] Edge 浏览器连接成功")
        return page
    except Exception as e:
        logger.error("[x] Edge 浏览器连接失败: %s", e)
        raise


# ============================================================
# 登录检测（复用 1688_scraper_v3.py 的思路）
# ============================================================

def ensure_login(page: Page, product_url: str = "") -> None:
    """检测1688登录状态，未登录则等待用户手动登录。

    原理：
    - 1688 的商品详情页如果未登录，会跳转到登录页
    - 直接打开商品详情页，检查 URL 是否包含 "login" 或 "signin"
    - 如果检测到登录页，等待用户在浏览器中手动完成登录
    - 登录成功后 URL 会跳回正常页面

    为什么需要这一步：
    - 很多1688商品的"价格"和"起批量"信息，未登录时看不到
    - 详情描述也可能受限

    为什么不先打开 www.1688.com 首页：
    - 有些网络环境下 www.1688.com 可能被限制，但 detail.1688.com 正常
    - 直接打开商品页更直接，少一次页面跳转
    """
    logger.info("正在检查1688登录状态...")

    # 直接打开商品详情页检测登录状态（跳过 www.1688.com 首页）
    # 如果已登录，会正常显示商品页；如果未登录，会自动跳转到登录页
    # 先打开 1688 首页"预热"连接（部分网络环境下 detail.1688.com
    # 需要先访问 www.1688.com 建立会话，否则会 ERR_CONNECTION_RESET）
    try:
        page.goto("https://www.1688.com", wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(2000)
    except Exception:
        logger.warning("[!] 访问 www.1688.com 失败（非关键步骤，继续尝试商品页）")

    # 再跳转到商品详情页（或默认首页）检测登录状态
    target_url = product_url or "https://www.1688.com"
    try:
        page.goto(target_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
    except Exception:
        logger.warning("[!] 访问目标页面失败，尝试直接使用当前页面")
    page.wait_for_timeout(3000)

    # ── 判断是否在登录页 ──
    need_login = False

    # 方法1：检查URL是否包含登录关键词
    current_url = page.url.lower()
    if "login" in current_url or "signin" in current_url:
        need_login = True
        logger.info("检测到登录跳转（URL 包含 login/signin）")

    # 方法2：检查页面是否有密码输入框（登录表单的特征）
    if not need_login:
        password_inputs = page.query_selector_all("input[type='password']")
        visible_pwd = [p for p in password_inputs if _is_visible(p)]
        if visible_pwd:
            need_login = True
            logger.info("检测到登录表单（页面有可见的密码输入框）")

    # ── 如果需要登录，等待用户手动操作 ──
    if need_login:
        logger.warning("[!] Cookie 已过期，请在打开的 Edge 中手动登录...")
        logger.info("等待 60 秒（请在浏览器中完成登录）...")
        try:
            # wait_for_url 的回调函数：URL不包含登录关键词就算成功
            page.wait_for_url(
                lambda url: "1688.com" in url and "login" not in url and "signin" not in url,
                timeout=60000,
            )
            page.wait_for_timeout(2000)
            logger.info("[OK] 登录成功")
        except Exception:
            raise Exception("登录超时（60秒内未完成登录）")
    else:
        logger.info("[OK] 已登录，无需重新登录")


def _is_visible(element) -> bool:
    """安全地判断元素是否可见。

    原理：Playwright 的 is_visible() 在某些情况下会抛异常
    （比如元素被从DOM中移除），这个包装函数确保不会因为
    单个元素的判断异常导致整个流程中断。
    """
    try:
        return element.is_visible()
    except Exception:
        return False


# ============================================================
# 商品信息采集
# ============================================================

def fetch_product_page(page: Page, product_url: str) -> str:
    """打开商品详情页，等待加载完成，返回页面 HTML。

    Args:
        product_url: 1688 商品详情页完整 URL。

    Returns:
        页面渲染完成后的 HTML 字符串。

    原理：
    1. goto() 打开页面
    2. wait_for_load_state("networkidle") 等待网络请求基本完成
    3. 额外等待3秒让JS渲染完成
    4. 滚动到底部触发懒加载（1688详情描述通常是懒加载的）
    5. 再等2秒让懒加载内容加载完成
    """
    logger.info("正在打开商品详情页...")
    page.goto(product_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)

    # 等待页面 load 事件（HTML+资源下载完成，但不要求网络完全空闲）
    # 注意：不能用 networkidle，1688页面有持续埋点请求永远不会空闲
    page.wait_for_load_state("load", timeout=PAGE_LOAD_TIMEOUT)
    logger.info("页面初步加载完成")

    # 额外等待，确保 JS 渲染完成
    page.wait_for_timeout(3000)

    # ── 滚动触发懒加载 ──
    # 1688 的"详情描述"是滚动到才加载的
    # 我们滚动到底部触发加载，再回到顶部
    logger.info("滚动页面触发懒加载...")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(3000)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)
    # 再滚一次，确保所有懒加载内容都触发了
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(2000)

    html = page.content()
    logger.info("HTML 获取完成（长度: %d 字符）", len(html))
    return html


# ============================================================
# 真实图片提取（用Playwright访问渲染后的页面）
# ============================================================


def _extract_real_images(page) -> list[str]:
    """从已渲染的页面中提取真实商品图片URL。

    1688的真实商品图片是JS动态加载的，用 BeautifulSoup 解析HTML
    只能拿到占位图。这个函数用 Playwright 在浏览器上下文中执行JS，
    直接从渲染后的 DOM 中提取所有大于 100x100 的图片链接。

    Returns:
        图片URL列表，按图片尺寸从大到小排序。
    """
    try:
        urls = page.evaluate("""
            Array.from(document.querySelectorAll('img'))
                .map(img => ({
                    src: (img.getAttribute('data-src') || img.src || '').split('?')[0],
                    w: img.naturalWidth || img.width || 0,
                    h: img.naturalHeight || img.height || 0
                }))
                .filter(i => i.src && i.w >= 200 && i.h >= 200 && !i.src.includes('svg'))
                .sort((a, b) => (b.w * b.h) - (a.w * a.h))
                .map(i => i.src)
                .slice(0, 5)
        """)
        if urls and isinstance(urls, list):
            # 过滤掉重复的和无效的URL
            valid = [u for u in urls if u and u.startswith('http')]
            # 去重（保留顺序）
            seen = set()
            unique = []
            for u in valid:
                if u not in seen:
                    seen.add(u)
                    unique.append(u)
            return unique
    except Exception as e:
        logger.warning("JS提取图片失败: %s", e)
    return []


# ============================================================
# 信息提取函数
# ============================================================

def extract_title(html: str) -> str:
    """从 HTML 中提取商品标题。

    策略：
    - 优先使用 meta 标签的 description（最稳定，class变化不影响）
    - 其次尝试常见的标题容器 class
    - 最后尝试 h1 标签

    提取后做清理：去掉多余空格和换行。
    """
    soup = BeautifulSoup(html, "html.parser")
    title = ""

    # 方法1：从 <title> 标签获取（网页标题，最稳定）
    # 1688的title格式通常是 "商品名_店铺名_1688"
    title_tag = soup.find("title")
    if title_tag and title_tag.get_text(strip=True):
        title = title_tag.get_text(strip=True)
        # 清理：去掉 "_店铺名_1688" 后缀
        # 用分割取第一部分
        for sep in ["_", "-", "—", "｜", "|"]:
            parts = title.split(sep)
            if len(parts) >= 2:
                # 如果第一部分明显比第二部分长，说明第一部分是商品名
                title = parts[0].strip()
                break

    # 方法2：og:title meta 标签
    if not title or len(title) < 5:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title = og_title["content"].strip()

    # 方法3：查找常见的标题容器（CSS class 含 title/product/offer 的 h1）
    if not title or len(title) < 5:
        for selector in [
            "h1[class*='title']",
            "h1[class*='product']",
            "h1[class*='offer']",
            "h1",
            "[class*='detail-title']",
            "[class*='product-title']",
            "[class*='offer-title']",
        ]:
            el = soup.select_one(selector)
            if el:
                title = el.get_text(strip=True)
                if len(title) > 5:
                    break

    # 清理
    title = re.sub(r"\s+", " ", title).strip()
    logger.info("提取标题: %s", title[:50])
    return title


def extract_price(html: str) -> str:
    """从 HTML 中提取价格信息（含起批量）。

    1688的价格显示格式通常是：
    "¥168.00" 或 "¥168.00 - ¥199.00"
    起批量显示："起批量 ≥ 2件"

    这里我们把价格和起批量信息合并为一个字符串返回，
    方便下游模块处理。
    """
    soup = BeautifulSoup(html, "html.parser")
    price_text = ""

    # 方法1：查找常见价格容器
    for selector in [
        "[class*='price-offer']",
        "[class*='detail-price']",
        "[class*='offer-price']",
        "[class*='price']",
    ]:
        el = soup.select_one(selector)
        if el:
            price_text = el.get_text(strip=True)
            break

    # 方法2：从 meta 标签获取
    if not price_text:
        meta_price = soup.find("meta", attrs={"property": "og:price:amount"})
        if meta_price and meta_price.get("content"):
            price_text = f"¥{meta_price['content']}"

    # 提取起批量信息
    moq_text = ""
    for selector in ["[class*='moq']", "[class*='batch']", "[class*='quantity']"]:
        el = soup.select_one(selector)
        if el:
            moq_text = el.get_text(strip=True)
            break

    if price_text and moq_text:
        price_text = f"{price_text}（{moq_text}）"

    logger.info("提取价格: %s", price_text[:40])
    return price_text


def extract_main_image(html: str) -> str:
    """从 HTML 中提取主图 URL。

    原理：
    - 商品主图通常在 og:image 这个 meta 标签里（Open Graph 协议）
    - 如果 meta 标签没有，找 class 包含 gallery/image 的 img 元素
    - 返回的 URL 可能是相对路径（//xxx.com/xxx.jpg），补上 https:

    为什么用 og:image：
    - 这是 Facebook/微信等社交平台分享链接时用的图片
    - 所有电商平台都会设置这个标签
    - 比猜class名稳定得多
    """
    soup = BeautifulSoup(html, "html.parser")
    image_url = ""

    # 方法1：og:image meta 标签（最稳定）
    og_image = soup.find("meta", attrs={"property": "og:image"})
    if og_image and og_image.get("content"):
        image_url = og_image["content"]

    # 方法2：查找主图容器
    if not image_url:
        for selector in [
            "[class*='gallery'] img",
            "[class*='main-img'] img",
            "[class*='detail-banner'] img",
        ]:
            el = soup.select_one(selector)
            if el:
                src = el.get("src") or el.get("data-src") or ""
                if src:
                    image_url = src
                    break

    # 补全协议
    if image_url.startswith("//"):
        image_url = "https:" + image_url

    logger.info("提取主图URL: %s", image_url[:60])
    return image_url


def extract_description_html(html: str) -> str:
    """从 HTML 中提取详情描述的原始 HTML。

    策略：
    - 1688 的详情描述通常在 id="desc-lazyload-container" 或 class 含 "detail-decorate"
    - 取到后清理空的标签、script 标签等
    - 保留图片和文字内容

    为什么返回 HTML 而不是纯文本：
    - Shopify 的 Body HTML 字段支持富文本
    - 把1688的详情HTML直接放进去，保留了排版和图片
    - AI 生成描述时也从 HTML 提取文本，两边不冲突
    """
    soup = BeautifulSoup(html, "html.parser")
    desc_html = ""

    # 查找详情描述容器
    for selector in [
        "#desc-lazyload-container",
        "[class*='detail-decorate']",
        "[class*='desc-content']",
        "[class*='detail-desc']",
    ]:
        el = soup.select_one(selector)
        if el:
            desc_html = str(el)
            break

    # 如果没找到专门容器，找大段的富文本区域作为后备
    if not desc_html:
        # 提取所有 style 包含图片或大段文字的容器
        rich_divs = soup.select("div[class*='rich'], div[class*='detail'], div[class*='desc']")
        for div in rich_divs:
            text_len = len(div.get_text(strip=True))
            if text_len > 200:  # 超过200字的内容视为详情描述
                desc_html = str(div)
                break

    # 清理：移除空的 HTML 标签
    if desc_html:
        # 移除 script 标签
        desc_soup = BeautifulSoup(desc_html, "html.parser")
        for script in desc_soup.find_all("script"):
            script.decompose()
        for style in desc_soup.find_all("style"):
            style.decompose()
        desc_html = str(desc_soup)

    logger.info("提取详情HTML（长度: %d 字符）", len(desc_html))
    return desc_html


def extract_spec_options(html: str) -> list[dict]:
    """从 HTML 中提取规格选项（如颜色、尺寸等）。

    返回格式（每个元素）：
        {"name": "颜色", "values": ["红色","蓝色","黑色"]}

    原理：
    - 1688的规格通常以"属性名: 可选值列表"的形式出现
    - class 通常包含 "sku" 或 "prop" 关键词
    - 每个规格项是一个容器，里面包含属性名和多个可选值

    注意：不是所有1688商品都有规格选项（有些是单规格商品），
    所以这个函数可能返回空列表，调用方需要处理这种情况。
    """
    soup = BeautifulSoup(html, "html.parser")
    specs = []

    # 查找规格容器
    spec_items = soup.select("[class*='sku-item'], [class*='prop-item'], [class*='spec-item']")
    if not spec_items:
        # 有些页面的规格是 table 形式
        spec_items = soup.select("[class*='sku'] [class*='item'], [class*='prop'] [class*='item']")

    for item in spec_items:
        # 提取规格名称
        name_el = item.select_one("[class*='sku-name'], [class*='prop-name'], [class*='spec-name'], span")
        if not name_el:
            continue

        name = name_el.get_text(strip=True)
        # 过滤掉明显不是规格名的文本
        if not name or len(name) > 20:
            continue

        # 提取规格可选值
        values = []
        value_els = item.select("[class*='sku-value'], [class*='prop-value'], [class*='spec-value'], li, a, span")
        for v_el in value_els:
            val = v_el.get_text(strip=True)
            if val and val != name and val not in values:
                values.append(val)

        if name and values:
            specs.append({"name": name, "values": values})

    logger.info("提取规格选项: %d 组", len(specs))
    return specs


# ============================================================
# 主采集函数
# ============================================================

def scrape_1688_product(product_url: str) -> ProductInfo:
    """采集1688商品详情页的完整信息。

    这是采集层的对外入口函数。
    调用流程：
    1. 连接 Edge 浏览器
    2. 检测登录状态（未登录则等待用户登录）
    3. 打开商品详情页
    4. 分别提取标题/价格/主图/详情HTML/规格
    5. 返回 ProductInfo 对象

    Args:
        product_url: 1688 商品详情页完整 URL。

    Returns:
        包含所有采集信息的 ProductInfo 对象。

    异常情况：
    - Edge 浏览器未启动 → 会抛出连接异常
    - URL 无效 → 打开页面会超时
    - 页面内容无法解析 → 返回空字段的 ProductInfo
    """
    logger.info("=" * 50)
    logger.info("开始采集1688商品")
    logger.info("URL: %s", product_url)
    logger.info("=" * 50)

    # ── 第1步：启动浏览器 ──
    page = init_browser()
    try:
        # ── 第2步：检查登录 ──
        # 直接传商品链接，跳过 www.1688.com 首页访问
        ensure_login(page, product_url)

        # ── 第3步：采集页面HTML ──
        html = fetch_product_page(page, product_url)

        # ── 第3.5步：从页面中提取真实商品图片（用JS获取，比HTML解析更准）──
        real_images = _extract_real_images(page)
        main_image = real_images[0] if real_images else extract_main_image(html)
        if real_images:
            logger.info("提取到 %d 张真实商品图片", len(real_images))

        # ── 第4步：提取信息 ──
        product = ProductInfo(
            title=extract_title(html),
            price=extract_price(html),
            main_image_url=main_image,
            description_html=extract_description_html(html),
            spec_options=extract_spec_options(html),
        )

        # ── 第5步：内容有效性校验 ──
        # 如果标题为空或小于3个字，说明页面可能是空页面或无法识别
        # 此时不应生成CSV，直接抛异常让batch_processor标记为失败
        if not product.title or len(product.title) < 3:
            raise ValueError("页面内容为空或标题无法识别（可能是无效链接或反爬拦截）")

        logger.info("[OK] 采集完成: %s", product)
        return product

    except Exception as e:
        logger.error("[x] 采集过程出错: %s", e)
        raise
    finally:
        # 不关闭页面（留给批量模式复用），单条模式由调用方决定何时 close_browser
        pass


# ============================================================
# 独立测试入口
# ============================================================

if __name__ == "__main__":
    """直接运行本文件可以测试采集功能。

    用法：
        python scraper.py

    会使用内置的测试URL进行采集。
    """
    logging.basicConfig(level=LOG_LEVEL)

    # 测试用URL（请替换为真实1688商品链接）
    test_url = input("请输入1688商品详情页URL: ").strip()
    if not test_url:
        test_url = "https://detail.1688.com/offer/1234567890.html"
        logger.warning("使用测试URL: %s", test_url)

    result = scrape_1688_product(test_url)
    print("\n" + "=" * 50)
    print("采集结果:")
    print(f"  标题: {result.title[:50]}...")
    print(f"  价格: {result.price}")
    print(f"  主图: {result.main_image_url}")
    print(f"  详情长度: {len(result.description_html)} 字符")
    print(f"  规格组数: {len(result.spec_options)}")
    print("=" * 50)
