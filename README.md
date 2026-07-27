# 全自动AI商品上新系统

[![Python](https://img.shields.io/badge/Python-3.14-blue)](https://www.python.org/)
[![DeepSeek](https://img.shields.io/badge/AI-DeepSeek-green)](https://deepseek.com)
[![Playwright](https://img.shields.io/badge/Playwright-Automation-orange)](https://playwright.dev)

从 **1688商品链接** 到 **Shopify导入CSV** 的全自动流水线，集成AI内容生成、多语言翻译、飞书通知。

---

## 系统架构

```
1688商品链接
      ↓
┌─ 采集层 ────────────┐   Playwright · BeautifulSoup
│  标题/价格/主图      │
│  详情HTML/规格选项    │
└────────┬─────────────┘
         ↓
┌─ AI生成层 ──────────┐   DeepSeek API
│  3个营销标题         │
│  200字卖点描述       │
└────────┬─────────────┘
         ↓
┌─ 翻译层 ────────────┐   DeepSeek API
│  中文 → 英文         │
│  保留营销语气        │
└────────┬─────────────┘
         ↓
┌─ CSV导出层 ─────────┐   Pandas
│  Shopify标准格式     │
│  中英双列            │
│  多规格变体拆分      │
└────────┬─────────────┘
         ↓
┌─ 通知层 ────────────┐   飞书Webhook
│  AI内容预览          │
│  CSV路径 + 汇总      │
└──────────────────────┘
```

---

## 功能清单

| 版本 | 功能 | 状态 |
|:-----|:-----|:----:|
| v1.0 | 单条流水线（采集→AI→CSV→通知） | ✅ |
| v2.0 | 变体拆分 · 批量处理 · Prompt优化 | ✅ |
| v3.0 | 商品主图下载到本地 | ✅ |
| v4.0 | 中英文翻译 · CSV双列 | ✅ |
| v5.0 | AI场景图生成（diffusers + SDXL） | ✅ |

### v1.0 — 单条流水线
- 用Playwright采集1688商品详情：标题、价格、主图、描述HTML、规格选项
- 调用DeepSeek API生成3个风格的中文标题 + 200字卖点描述
- 导出Shopify标准CSV（Handle/Title/Body HTML/Variant Price/Inventory Qty/Image URL）
- 通过飞书Webhook推送结果通知

### v2.0 — 变体、批量与Prompt优化
- **变体支持**：解析1688规格选项，拆成多行CSV（每行一个颜色/SKU），自动生成SKU编码
- **批量处理**：读取 `urls.txt`，逐个运行，5秒间隔，异常隔离，飞书汇总通知
- **Prompt优化**：禁用极限词（"爆款""销量第一"），偏C端零售，忽略B端描述
- **浏览器复用**：Playwright连接全局缓存，批量模式下避免asyncio冲突

### v3.0 — 图片下载
- 用Playwright JS获取真实800×800商品大图（非SVG占位图）
- 保存到 `output/images/{商品名}/` 目录

### v4.0 — 多语言翻译
- 调用DeepSeek将中文标题和描述翻译成地道英文，保留营销语气
- CSV新增 `Title (EN)` 和 `Body HTML (EN)` 列
- 飞书通知增加英文标题预览

### v5.0 — AI场景图
- 用diffusers加载本地SDXL模型，生成北欧风卧室场景图
- 本地推理，无需Docker或GPU
- 保存到 `output/images/{handle}/scene/scene_1.jpg`

---

## 快速开始

### 准备工作

```bash
# 1. 启动Edge浏览器（调试端口模式）
"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" ^
  --remote-debugging-port=9222 ^
  --user-data-dir="D:\Reasonix\1688xiangmu\edge-profile" ^
  --no-first-run ^
  --no-default-browser-check

# 2. 配置环境变量
copy .env.example .env
# 编辑 .env，填入 DeepSeek API Key 和飞书 Webhook URL
```

### 运行单条

```bash
python main.py "https://detail.1688.com/offer/xxxxxxxx.html"
```

### 批量运行

```bash
# 编辑 urls.txt 放入商品链接，然后：
python batch_processor.py
```

---

## 项目结构

```
auto-product-listing/
├── main.py              # 单条模式入口
├── batch_processor.py   # 批量模式入口
├── scraper.py           # 1688商品采集
├── ai_generator.py      # AI营销内容生成
├── translator.py        # 中英文翻译
├── csv_exporter.py      # Shopify CSV导出
├── notifier.py          # 飞书通知
├── image_rehost.py      # 图片下载
├── scene_generator.py   # AI场景图生成
├── config.py            # 配置管理（从.env读取）
├── urls.txt             # 批量链接清单模板
├── requirements.txt     # Python依赖
├── output/              # CSV文件与下载的图片
└── logs/                # 运行日志
```

---

## 技术亮点

### 解决的7个真实问题

| 问题 | 解决方案 |
|:-----|:---------|
| 1688连接被重置 | 先访问首页预热，再跳转到详情页 |
| 批量模式Playwright报错 | 全局缓存浏览器实例，后续复用 |
| DeepSeek SSL握手失败 | 捕获异常，5秒后自动重试 |
| Windows GBK编码崩溃 | emoji替换为纯文本，`-X utf8` 启动 |
| 1688图片拿到SVG占位图 | `page.evaluate()` JS提取真实大图 |
| 飞书关键词校验失败 | 消息开头加上预设关键词 |
| Edge浏览器连接不稳定 | 预热 + try-except兜底 |

### 设计原则

- **模块解耦**：每层独立，可单独测试和替换
- **防御性编程**：每步try-except，局部失败不影响整体
- **成本控制**：DeepSeek API约0.002元/次，SD生图本地免费
- **配置分离**：所有敏感信息在 `.env`，不硬编码

---

## 开发版本历史

```
v5.0 ── AI场景图生成（diffusers + SDXL本地推理）
v4.0 ── 多语言翻译（中英双列CSV）
v3.0 ── 商品图片下载到本地
v2.1 ── 空页面校验
v2.0 ── 变体拆分 + 批量处理 + Prompt优化
v1.0 ── 核心流水线（采集→AI→CSV→通知）
```

---

## 关于

本系统由一人独立开发，从v1.0到v5.0经历多次迭代，每个版本都有对应的Git tag。

联系方式：GitHub Issues
