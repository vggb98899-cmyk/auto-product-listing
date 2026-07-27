# Auto Product Listing System · 全自动AI商品上新系统

[![Python](https://img.shields.io/badge/Python-3.14-blue)](https://www.python.org/)
[![DeepSeek](https://img.shields.io/badge/AI-DeepSeek-green)](https://deepseek.com)
[![Playwright](https://img.shields.io/badge/Playwright-Automation-orange)](https://playwright.dev)
[![License](https://img.shields.io/badge/License-MIT-lightgrey)](LICENSE)

Automated pipeline from **1688 product links** to **Shopify-ready CSV files** with AI content generation, multi-language translation, and Feishu notification.

---

## Architecture

```
1688 Product URL
      ↓
┌─ Scraper Layer ──────┐   Playwright · BeautifulSoup
│  Extract title/price  │
│  images/specs/HTML    │
└────────┬─────────────┘
         ↓
┌─ AI Generation ──────┐   DeepSeek API
│  3 marketing titles   │
│  200-word description │
└────────┬─────────────┘
         ↓
┌─ Translation ────────┐   DeepSeek API
│  Chinese → English    │
│  Marketing tone kept  │
└────────┬─────────────┘
         ↓
┌─ CSV Export ─────────┐   Pandas
│  Shopify format       │
│  CN/EN dual columns   │
│  Variant splitting    │
└────────┬─────────────┘
         ↓
┌─ Notification ───────┐   Feishu Webhook
│  Preview + CSV path   │
│  Batch summary        │
└──────────────────────┘
```

---

## Features

| Version | Feature | Status |
|:--------|:--------|:------:|
| v1.0 | Single product pipeline (scrape → AI → CSV → notify) | ✅ |
| v2.0 | Variant split · Batch mode · Prompt optimization | ✅ |
| v3.0 | Product image download to local | ✅ |
| v4.0 | CN→EN translation · Dual-language CSV | ✅ |
| v5.0 | AI scene image generation (diffusers + SDXL) | ✅ |

### v1.0 — Core Pipeline
- Scrape 1688 product details: title, price (with MOQ), main image, description HTML, spec options
- Generate 3 marketing titles (functional/scenario/selling-point) + 200-word description via DeepSeek
- Export Shopify-compatible CSV: Handle, Title, Body HTML, Variant Price, Image URL
- Send result to Feishu group via webhook

### v2.0 — Variants, Batch & Prompt
- **Variant support**: Parse 1688 spec options, split into multi-row CSV (one row per color/SKU)
- **Batch mode**: Read `urls.txt`, run pipeline sequentially, 5s interval, isolated exceptions
- **Prompt optimization**: Banned extreme marketing words (「爆款」「销量第一」), C-end consumer focus
- **Summary notification**: Feishu batch result (success N / failed M)

### v3.0 — Image Download
- Extract real 800×800 product images via Playwright JS evaluation (not SVG placeholders)
- Save to `output/images/{product_name}/` directory

### v4.0 — Multi-language
- Translate Chinese titles and descriptions into native-sounding English via DeepSeek
- CSV adds `Title (EN)` and `Body HTML (EN)` columns
- Feishu notification includes English preview

### v5.0 — AI Scene Image
- Generate Nordic-style bedroom scene images using diffusers + SDXL model
- Local inference (no Docker/GPU required)
- Save to `output/images/{handle}/scene/scene_1.jpg`

---

## Quick Start

### Prerequisites

```bash
# 1. Start Edge browser with remote debugging port
"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" ^
  --remote-debugging-port=9222 ^
  --user-data-dir="D:\Reasonix\1688xiangmu\edge-profile" ^
  --no-first-run ^
  --no-default-browser-check

# 2. Configure .env
copy .env.example .env
# Edit .env with your DeepSeek API Key and Feishu Webhook URL
```

### Single Product

```bash
python main.py "https://detail.1688.com/offer/xxxxxxxx.html"
```

### Batch Mode

```bash
# Edit urls.txt with your product links, then run:
python batch_processor.py
```

---

## Project Structure

```
auto-product-listing/
├── main.py              # Single product entry point
├── batch_processor.py   # Batch processing entry point
├── scraper.py           # 1688 product scraping
├── ai_generator.py      # AI marketing content generation
├── translator.py        # CN→EN translation
├── csv_exporter.py      # Shopify CSV export
├── notifier.py          # Feishu notification
├── image_rehost.py      # Image download
├── scene_generator.py   # AI scene image generation
├── config.py            # Configuration (from .env)
├── urls.txt             # Batch link list template
├── requirements.txt     # Python dependencies
├── output/              # CSV files & downloaded images
└── logs/                # Application logs
```

---

## Technical Highlights

### Real Problems Solved

| Issue | Solution |
|:------|:---------|
| ERR_CONNECTION_RESET on 1688 | Warm-up connection via `www.1688.com` before navigating to detail page |
| Playwright Sync API in batch | Global browser instance caching, reuse across sequential calls |
| DeepSeek SSL handshake failure | Auto-retry with 5s delay on `ConnectionError` |
| Windows GBK encoding crash | Replace emoji with plaintext markers, `-X utf8` flag |
| 1688 image was 15×8 SVG placeholder | `page.evaluate()` JS to extract real images ≥200×200px |
| Feishu webhook keyword rejection | Prepend configured keyword to message content |
| Edge browser connection reset | Warm-up + try-except fallback |

### Design Principles

- **Decoupled modules**: Each layer (scraper/AI/CSV/notify) is independent, testable in isolation
- **Defensive programming**: Every step wrapped in try-except, single failure won't crash the pipeline
- **Cost control**: DeepSeek API ~CN¥0.002/call, ~¥20 for 10,000 products; SD inference free locally
- **Config-separated**: All secrets in `.env`, never hardcoded

---

## Development History

```
v5.0 ── AI scene image generation (diffusers + SDXL)
v4.0 ── Multi-language translation (CN→EN + CSV dual columns)
v3.0 ── Product image download
v2.1 ── Empty page validation
v2.0 ── Variant split + batch processing + prompt optimization
v1.0 ── Core pipeline (scrape → AI → CSV → notify)
```

---

## License

MIT
