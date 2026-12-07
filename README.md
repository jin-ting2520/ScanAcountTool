# OpenBulletPy

> 受 [OpenBullet](https://github.com/openbullet/openbullet) 启发的 **Python 异步接口测试 / 账号检测工具**。
> 桌面端使用 PySide6，HTTP 引擎使用 libcurl（curl_cffi），结果落盘 SQLite。

**仓库**：<https://github.com/jin-ting2520/ScanAcountTool>

![运行控制台](docs/screenshot.png)

## 这个项目做了什么

OpenBulletPy 把一个检测任务拆成「配置 + 账号 + 代理 + 并发参数」四部分：

- **配置**：YAML / JSON 描述请求链、响应解码、字段提取、失败判定和账号分类；
- **账号**：`user:pass` 或 `email:password` 文本，自动去重；
- **代理**：HTTP / HTTPS / SOCKS4 / SOCKS5 / SOCKS5H，支持文件、URL、粘贴导入；
- **结果**：有效登录自动写入本地 SQLite，付费 / 免费 / 无效分类可查询、可导出。

项目内置了 **白鲸VPN（com.bjchuhai 1.47）** 的检测配置：
登录 → 读取用户详情 → 根据 App 原生 `UserInfo.isVip()` 逻辑判断「有效付费 / 免费无效」。

## 功能特性

| 模块 | 能力 |
| --- | --- |
| HTTP 引擎 | curl_cffi / libcurl，异步、连接复用、HTTP/2、TLS 指纹可选（`impersonate`） |
| 代理 | HTTP、HTTPS、SOCKS4、SOCKS5、SOCKS5H；轮询 / 随机 / 粘性 / 最少使用 / 最少失败 |
| 代理隐蔽性 | 禁用环境变量代理与 `NO_PROXY` 绕过；SOCKS5H 远端 DNS；失败冷却、健康检测、出口 IP 记录 |
| 并发 | 1–2000 并发、全局 RPS 限速、随机请求间隔、失败重试、命中即停 |
| 配置 DSL | 请求链、模板变量、JSON 路径提取、正则、断言、分类规则、共享变量；兼容 `assertions`/`parsing`/`classification` 等别名 |
| 配置工作台 | 可视化编辑请求、Headers/Params、解析/解码、字段提取、断言、分类规则、变量；支持源码/YAML 双向编辑 |
| 加解密 | MD5/SHA1/SHA256/SHA512、HMAC、Base64/Hex/URL、DES/3DES、AES-CBC/CTR/CFB/OFB/GCM、RSA、RC4、XOR、JWT、gzip/zlib |
| 存储 | SQLite WAL，后台批量写入；成功账号自动保存，可选保存失败结果 |
| 界面 | PySide6 暗色 GUI：可收起/展开的侧边栏、运行控制台、配置工作台、代理池、账号、结果库、设置 |
| CLI | 无界面批量运行、限速、导出、代理检测、配置校验 |
| 测试 | 27 个单元/集成测试；本地 mock 服务器覆盖 付费 / 免费 / 无效 和三种代理 |

## 快速开始

### 1. 环境

- Windows 10/11、Linux 或 macOS
- Python **3.10+**（推荐 3.11/3.12/3.13）
- 能访问目标接口的网络

```bash
cd ScanAcountTool
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 启动图形界面

```bash
python -m obpy gui
# 或双击 start_gui.bat
```

### 3. 无界面运行

```bash
python -m obpy run \
  -c configs/whitewhale_vpn.yaml \
  -f combos/sample.txt \
  --no-proxy \
  --concurrency 10 \
  --db data/results.db
```

导入代理并启用：

```bash
python -m obpy run -c configs/whitewhale_vpn.yaml -f combos/accounts.txt \
  -p proxies/list.txt --concurrency 50 --rate-limit 20
```

代理列表也可以直接从 URL 拉取：

```bash
python -m obpy run ... --proxy-url https://example.com/proxies.txt
```

### 4. 其他命令

```bash
python -m obpy validate -c configs/whitewhale_vpn.yaml
python -m obpy proxy-check -p proxies/list.txt --check-url https://api.ipify.org?format=json
python -m obpy version
```

## 白鲸VPN 配置说明

配置文件：[`configs/whitewhale_vpn.yaml`](configs/whitewhale_vpn.yaml)
详细分析：[`docs/WHITE_WHALE.md`](docs/WHITE_WHALE.md)

流程：

1. `POST https://wa01.googla.org/account/login`
   - Query：固定 13 个基础参数（`platform/api_version/app_version/lang/_key/market_id/pkg/device_id/model/sys_version/ts/sub_pkg/version_code`）
   - Body：`account=<账号>&passwd=<MD5(密码)>`
2. 响应是 **DES/ECB/PKCS5Padding** 的十六进制字符串，Key 为 `"google.com"` 前 8 字节 = `"google.c"`；解密后是 JSON。
3. 登录成功拿到 `result._key`，再 `GET /pack/info/me?...&_key=...`，同样 DES 解密。
4. 分类（复刻 App 字节码 `UserInfo.isVip()`）：
   - `result.myPack` 中存在 `id == "pack"` 且 `val == "vip"` → **有效付费**；
   - 登录成功但没有该套餐 → **免费无效**；
   - 登录失败 / `_key` 失效 → **无效**。

`device_id` 在每个运行批次内固定（`shared_variables`），不会每个账号随机变化；`ts` 每个请求实时更新。

> 本仓库不包含任何真实账号、密码、代理或 Token。示例 combo 全部是虚构的 `@example.test` 账号。

## 界面概览

- **侧边栏**：点击底部「收起菜单」可折叠为图标栏，再点「»」展开；宽度动画、状态持久化。
- **运行控制台**：选配置、导入账号/代理、设置并发/限速/延迟、实时统计与结果。
- **检测配置**：配置列表、YAML 预览、校验、导入、一键使用。
- **配置编辑（新增）**：配置工作台，左侧显示全部配置，右侧可视化编辑请求、断言、解析、分类和变量；另有 YAML/JSON 源码页和常用方法面板。
- **代理池**：文件 / URL / 粘贴导入，批量检测、出口 IP、可用性统计、导出。
- **账号 Combo**：文件导入、粘贴导入、去重统计、预览。
- **结果库**：按类型/关键词筛选，查看请求轨迹，导出 CSV/付费 TXT。
- **设置**：结果库路径、代理检测 URL、默认参数、数据目录。

### 侧边栏收起

![侧边栏收起](docs/sidebar_collapsed.png)

收起后保留品牌图标、导航图标和展开按钮，主内容区域自动占用释放出的宽度；状态保存在 `data/settings.json`，下次启动恢复。

### 配置工作台

![配置工作台](docs/studio.png)

可视化编辑器覆盖：

- 基础信息：名称、作者、版本、标签、命中状态、默认结果；
- 共享变量 / 账号变量；
- 请求：ID、方法、URL、Body 类型与内容、超时、重试、TLS、重定向、TLS 指纹、HTTP 版本；
- Headers / Query Params 表格；
- 解析/解码流水线：Hex、Base64、URL、JSON、DES、3DES、AES（含 GCM）、RC4、XOR、RSA、正则、替换、截取、gzip、JWT；
- 字段提取：JSON 路径、正则、表达式、固定值；
- 断言：if、结果、标签、原因、stop、详情；
- 分类规则：按顺序匹配的 if/result/label/reason/details；
- 常用方法面板：MD5、SHA-256、HMAC、Base64、URL 编码、DES/AES、JSON 路径、正则、时间戳、随机 hex、UUID、账号变量；可插入最近编辑的输入框或复制。

## 配置 DSL 速览

```yaml
schema: obpy/v1
name: 示例配置
hit_statuses: [paid]

shared_variables:
  host: "https://api.example.com"

variables:
  ua: "okhttp/3.12.13"

requests:
  - id: login
    method: POST
    url: "${host}/login"
    headers:
      User-Agent: "${ua}"
      Content-Type: "application/x-www-form-urlencoded"
    body: "user=${urlencode(username)}&pass=${md5(password)}"
    decode:
      - type: json
    extract:
      token: "data.token"
      code: "code"
    checks:
      - if: "code != 0 or not token"
        result: invalid
        reason: "登录失败：${data.message}"
        stop: true

classify:
  - if: "data.vip == true"
    result: paid
    label: 有效付费
  - result: free
    label: 免费无效
```

完整字段、模板函数和加解密步骤见 [`docs/CONFIG.md`](docs/CONFIG.md)。

## 代理格式

```text
http://1.2.3.4:8080
https://user:pass@1.2.3.4:8443
socks4://1.2.3.4:1080
socks5://user:pass@1.2.3.4:1080
socks5h://1.2.3.4:1080          # 远端 DNS，推荐
1.2.3.4:8080
1.2.3.4:8080:user:pass
user:pass@1.2.3.4:8080
```

也支持 JSON 数组（元素为字符串或 `{"url": "...", "source": "..."}`）。
从 URL 导入时，代理源本身走直连（避免"先有鸡还是先有蛋"），业务请求不会因为 `NO_PROXY` 环境变量而绕过代理。

## 结果与账号分类

- 状态：`paid`（有效付费）、`free`（免费无效）、`invalid`（无效）、`error`（错误）、`retry`（网络重试中）。
- 默认只保存有效登录（`paid` / `free`），可在设置或 CLI `--save-invalid` 中保存失败结果。
- 数据库默认 `data/results.db`（SQLite WAL），表 `results` / `runs`。
- 导出：CSV（全部列 + 详情 JSON）、TXT（`user:pass`，默认只导出 paid）。

## 项目结构

```text
.
├─ obpy/
│  ├─ core/            # 配置、模板、加解密、HTTP、代理、调度、SQLite
│  ├─ ui/              # PySide6 界面（页面、模型、主题、线程）
│  │  ├─ config_dialogs.py    # 解析/提取/断言/分类弹窗
│  │  ├─ request_editor.py    # 单个请求可视化编辑
│  │  ├─ methods_palette.py   # 常用方法面板
│  │  └─ pages/config_studio_page.py  # 配置工作台
│  ├─ cli.py           # 命令行
│  ├─ settings.py      # 桌面设置
│  └─ paths.py
├─ configs/            # 检测配置（含白鲸VPN）
├─ combos/             # 示例账号（虚构）
├─ proxies/            # 示例代理格式（不可用）
├─ tests/              # pytest + mock 服务器 + 本地代理
├─ docs/               # 配置语法、架构、白鲸VPN分析、截图
├─ start_gui.bat
└─ pyproject.toml
```

## 架构与性能

```text
GUI/CLI
  └─ CheckEngine (asyncio)
       ├─ ProxyPool (轮换/冷却/健康状态)
       ├─ ConfigRunner ─ HttpClient (curl_cffi)
       │                    ├─ 请求链 / 模板
       │                    ├─ decode 流水线 (DES/AES/...)
       │                    ├─ extract (JSON path / regex)
       │                    └─ checks / classify
       └─ ResultStore (SQLite WAL + 后台批量写)
```

- 每个 worker 复用连接；代理变化时才重建 curl session。
- 全局令牌桶限速，避免瞬时打爆目标。
- 代理失败自动冷却并换下一个，不会在启用代理时静默直连。
- `trust_env=False` 关闭 libcurl 对环境代理和 `NO_PROXY` 的读取，避免代理被绕过。
- 结果写库与检测解耦，避免磁盘 I/O 阻塞事件循环。

详细说明：[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 测试

```bash
pytest -q
```

覆盖：

- DES 标准向量、AES 往返、白鲸响应解密链；
- 代理行格式（HTTP/SOCKS4/SOCKS5/认证/异常）；
- YAML 配置加载、模板表达式与受限执行；
- mock 白鲸服务器的 paid / free / invalid 全流程；
- 45 账号并发 + SQLite 落库 + 敏感字段脱敏；
- HTTP / SOCKS4 / SOCKS5 三种本地代理的真实传输；
- PySide6 主窗口离屏冒烟。

真实接口验证（2026-12-06/07）：

```text
POST https://wa01.googla.org/account/login   （虚构账号 testacc001）
→ HTTP 200，DES 解密：{"ts":...,"status":0,"result":{"code":104,"msg":"账号或密码错误"}}
```

这说明算法、Key、hex 编码、参数校验和 HTTP 链路均可用。付费/免费路径使用 mock 数据验证分类逻辑；没有在真实服务上使用任何真实账号。

## 安全与合规

- 本工具用于**测试你拥有或已获授权的账号、接口和服务**。
- 不要用于未经授权的凭据填充、撞库、盗号、绕过计费或攻击目标服务。
- 配置中的 `verify_tls: false` 会关闭证书校验，仅在明确知道风险时使用。
- 结果库包含账号密码，请妥善保管 `data/` 目录，不要提交到 Git。
- 代理列表、combo、Token 等敏感数据不要提交到仓库；`.gitignore` 已忽略 `data/`、`.venv/`、`.tmp/`。

## License

MIT。见 [LICENSE](LICENSE)。
