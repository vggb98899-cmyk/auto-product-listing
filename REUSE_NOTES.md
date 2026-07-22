# 项目3 → 项目2 代码复用清单

> 本文件记录 auto-product-listing（项目3）从 shopify-replenishment（项目2）和 1688xiangmu 复用的代码。
> 供后续维护者或另一个 Reasonix 实例快速定位原始文件。

---

## 1. 飞书推送模块 — 从项目2复制并裁剪

**原始位置：** `D:\Reasonix\shopify-replenishment\feishu_notifier.py`

**复用的内容：**
- `FeishuNotifier` 类整体结构
- `_send_card()` 方法 — 飞书 Interactive Card 发送逻辑（核心）
- `_build_card()` 方法 — 卡片JSON构建
- 颜色常量：`COLOR_GREEN`, `COLOR_BLUE` 等

**修改的部分：**
- 删除所有补货专有方法（`_send_normal_message`, `_send_over_limit_message` 等）
- 新增 `send_product_notification()` — 发送商品上新通知
- 调整 `_send_card()` 的默认参数

---

## 2. DeepSeek API调用 — 从项目2复制并改造

**原始位置：** `D:\Reasonix\shopify-replenishment\ai_analyzer.py`

**复用的内容：**
- `requests.post()` 调用 DeepSeek API 的完整请求格式
- HTTP 头部（`Authorization: Bearer` + `Content-Type: application/json`）
- 请求体结构（`model`, `messages`, `temperature`, `max_tokens`）
- 超时处理（`timeout=15`）
- 错误处理模式（`resp.status_code` 检查、异常捕获）

**修改的部分：**
- 函数名：`analyze_sales_anomaly()` → `generate_marketing_content()`
- API URL：复用 `config.py` 中定义
- Prompt：从"波动原因分析"改为"营销文案生成"
- 返回值：从"分析文本"改为"结构化的标题列表+描述"

---

## 3. 配置管理模式 — 从项目2照搬

**原始位置：** `D:\Reasonix\shopify-replenishment\config.py`

**复用的模式：**
- `from dotenv import load_dotenv` + `os.getenv()` 读取环境变量
- `.env` 文件与代码分离
- `BASE_DIR = Path(__file__).resolve().parent` 路径管理
- 配置项集中在一个文件，不散落在各模块

---

## 4. Edge浏览器连接方式 — 参考项目2和1688xiangmu

**原始位置：**
- `D:\Reasonix\shopify-replenishment\price_fetcher_1688.py`（`init_browser()`）
- `D:\Reasonix\1688xiangmu\1688_scraper_v3.py`（`start_edge()` + `ensure_login()`）

**复用的思路（不是直接复制）：**
- `connect_over_cdp("http://127.0.0.1:9222")` 连接已有Edge
- 先启动Edge调试端口，再用CDP连接
- 登录检测逻辑：检查URL是否含 login/signin，检查是否有密码输入框

---

## 5. Python依赖清单 — 从项目2扩展

**原始位置：** `D:\Reasonix\shopify-replenishment\requirements.txt`

**新增的依赖：**
- `beautifulsoup4>=4.15.0`（解析1688详情HTML）

---

## 6. 虚拟环境 — 直接复用

**原始位置：** `D:\Reasonix\.venv\`

**说明：** 项目3直接使用同一虚拟环境，不需要重新安装。

---

## 文件对照表

| 项目3文件 | 来源 | 复用程度 |
|:---|:---|:---:|
| `notifier.py` | 从项目2 `feishu_notifier.py` 裁剪 | ~70% 相同 |
| `ai_generator.py` | 从项目2 `ai_analyzer.py` 改造 | ~50% 相同（API调用部分100%复用） |
| `config.py` | 从项目2 `config.py` 照搬模式 | ~90% 模式相同 |
| `scraper.py` | 参考项目2 + 1688xiangmu 的连接方式 | ~20% 参考，80% 新写 |
| `requirements.txt` | 从项目2扩展 | ~80% 相同 |
