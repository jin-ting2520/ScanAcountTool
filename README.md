# ScanAccountTool

> 受 [OpenBullet](https://github.com/openbullet/openbullet) 启发的 **Python 异步接口测试 / 账号检测工具**。
> 桌面端使用 PySide6，HTTP 引擎使用 libcurl（curl_cffi），结果落盘 SQLite。

**仓库**：<https://github.com/jin-ting2520/ScanAcountTool>

![运行控制台](docs/screenshot.png)

## 这个项目做了什么

ScanAccountTool 把一个检测任务拆成「配置 + 账号 + 代理 + 并发参数」四部分：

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
| 并发 | 多配置任务同时运行；每个任务独立的并发、限速、重试、代理和结果 |
| 运行控制台 | 单行任务列表，点击行查看该配置的代理/参数/结果/日志；添加配置、开始全部、停止全部 |
| 代理导入 | 任务级仅三种方式：代理池已配置代理、请求 URL、代理文件；URL/文件按 HTTP / SOCKS4 / SOCKS5 分别填写 |
| 协议解析 | 代理文件或 URL 返回 `47.113.219.226:59394` 这类无协议条目时，按对应协议的输入解析；显式 `socks5://` 等优先 |
| 代理池 | 文件 / URL / 粘贴导入；远程代理源可添加多条 URL、每行选择 HTTP / SOCKS4 / SOCKS5，同一协议可重复 |
| 代理失效恢复 | 代理池全部被 ban/标记为 dead 后，自动重新请求已配置的代理 URL 获取新代理 |
| 配置 DSL | 请求链、模板变量、JSON 路径提取、正则、断言、分类规则、共享变量；兼容 `assertions`/`parsing`/`classification` 等别名 |
| 配置列表 | 顶部导航；全部配置、可视化编辑请求、解析/解码、字段提取、断言、分类、变量；支持源码/YAML 双向编辑、取消编辑、调试 |
| 变量 | `username` / `password` 固定来自 combo，`user` / `pass` 是别名 |
| 自定义方法 | 顶部菜单「常用方法」；新增时默认填入完整示例，支持 Python import，保存为 `${my_method(...)}` 表达式 |
| 变量高亮 | 配置源码、URL、Body、断言原因/详情中的 `${host}`、`{host}` 引用会高亮显示 |
| 加解密 | MD5/SHA1/SHA256/SHA512、HMAC、Base64/Hex/URL、DES/3DES、AES-CBC/CTR/CFB/OFB/GCM、RSA、RC4、XOR、JWT、gzip/zlib |
| 存储 | SQLite WAL，后台批量写入；成功账号自动保存，可选保存失败结果 |
| 界面 | PySide6 暗色 GUI：顶部导航、多任务运行控制台、配置列表、常用方法、代理池、账号、结果库、设置 |
| 打包 | 提供 PyInstaller spec + `build_exe.bat`，可生成单文件 `dist/ScanAccountTool.exe` |
| CLI | 无界面批量运行、限速、导出、代理检测、配置校验 |
| 结果输出 | 按配置把指定提取字段组装成 JSON 或文本，写入数据库 `details_json.output`，不改变结果表格列 |
| 测试 | 40 个单元/集成测试；本地 mock 服务器覆盖 付费 / 免费 / 无效 和三种代理 |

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

- **顶部导航**：运行控制台、配置列表、常用方法、代理池、账号 Combo、结果库、设置。
- **运行控制台**：账号 combo 为全局数据源；添加多个配置后每个任务占一行，点击行查看该任务的代理、并发/限速/重试、实时统计、结果和日志；支持开始全部 / 停止全部 / 单任务启停。
- **代理来源（任务级）**：只有三种方式：
  - **代理池已配置代理**：直接使用代理池，不显示协议输入框；
  - **请求 URL**：HTTP / SOCKS4 / SOCKS5 各一个 URL 输入框；
  - **代理文件**：HTTP / SOCKS4 / SOCKS5 各一个文件选择框。

  文件或 URL 里只有 `47.113.219.226:59394` 时，按对应协议解析；带 `socks5://` 等显式 scheme 时优先使用显式值。导入/获取代理不会自动检测，只有代理池页面手动点击「检测全部」才会检测。
- **配置列表**：合并了原「检测配置」和「配置编辑」，左侧显示全部配置，右侧提供：
  - 可视化编辑：请求、解析/解码、字段提取、断言、分类、变量、默认参数；
  - YAML/JSON 源码；
  - **调试**：输入一组 combo，真实执行当前配置，查看状态、提取字段、请求轨迹和解码预览；
  - 新建 / 导入 / 保存 / 另存为 / **取消编辑** / 校验 / 删除。
- **常用方法**：独立顶部页面，提供内置表达式参考、搜索、复制片段、自定义 Python 方法新增/编辑/删除；不再放在配置编辑标签页内。
- **代理池**：文件 / URL / 粘贴导入；远程代理源可添加多条 URL 并逐行选择协议；获取后直接加入代理池使用，不自动检测；手动点击「检测全部」才检测；批量检测、出口 IP、可用性统计、导出。
- **账号 Combo**：文件导入、粘贴导入、去重统计、预览。
- **结果库**：按类型/关键词筛选，查看请求轨迹，导出 CSV/付费 TXT。
- **设置**：结果库路径、代理检测 URL、默认参数、数据目录。

### 多配置运行

![多配置运行控制台](docs/screenshot.png)

账号 combo 是全局数据源，添加配置后每个配置生成一行任务：

- 进入运行控制台时只显示任务列表；
- 「开始全部」并发启动所有待运行任务；
- 点击任意任务行进入该任务的独立详情页，列表隐藏；
- 详情页左侧设置代理来源和运行参数，右侧显示当前任务的统计、结果和日志；
- 点击「← 返回任务列表」回到列表；
- 每个任务独立保存结果，互不影响。

![任务详情](docs/run_detail.png)

### 配置列表

![配置列表](docs/studio.png)

点击请求列表中的「＋ 新增模块」会弹出模块选择：

- **请求**：新增一个 HTTP 请求；
- **解析**：再选择「解码/解密步骤」或「字段提取」，添加到当前请求；
- **断言**：为当前请求新增 if / result / stop 规则；
- **常见方法**：打开方法选择器，把内置/自定义片段插入到最近编辑的 URL、Body 或条件输入框。

常用方法的管理页在顶部导航「常用方法」，配置编辑器不再单独占用一个标签页。

### 可视化调试

配置列表顶部新增「调试」按钮，可以输入一组 combo 直接执行当前配置：

- `username` / `password` 固定来自 combo，`user` / `pass` 是它们的别名；
- 可追加 `shared_variables` 覆盖 JSON；
- 显示状态、标签、原因、耗时、提取字段；
- 显示每个请求的状态码、URL、耗时；
- 显示响应和解码后的预览；
- 调试不会写入结果库，但会真实发送 HTTP 请求。

![配置调试](docs/debug.png)

### 结果输出

配置可以把提取字段组装成 JSON 或字符串，保存到数据库 `details_json.output`，结果表格列保持固定，不动态加列：

```yaml
output:
  format: json
  fields: [email, nickname, abstract]
```

```yaml
output:
  format: text
  template: "${email} | ${nickname} | ${abstract}"
```

- `fields` 留空时使用全部提取字段；
- `format: text` 时优先使用 `template`，否则输出 `key=value` 多行；
- 保存在结果详情「自定义输出」和原始 JSON 中；
- 不会新增数据库列，也不会改变结果表格列。

### 解析/解码类型

解析步骤目前是固定类型下拉框，支持 Hex、Base64、URL、**Unicode 转义编码/解码**、JSON、DES/3DES/AES/RC4/XOR/RSA、Gzip/Zlib、JWT、正则、替换、截取等。

### 远程代理源

代理池页面「远程代理源」可以添加多条源，每行独立配置：

- 启用勾选；
- 代理 URL；
- 协议（HTTP / HTTPS、SOCKS4、SOCKS5）；
- 同一协议可以添加多行；
- 「获取并导入」会按每行协议解析无 scheme 的 `ip:port`，合并去重后直接加入代理池，不会自动检测；
- 代理池/远程源中的代理全部失效后，运行中的任务会重新请求已启用源 URL 获取新代理；
- 配置保存在 `data/settings.json`，重启后仍然保留。

![远程代理源](docs/proxy_sources.png)

### 常用方法

顶部导航「常用方法」是独立页面，提供：

- 内置方法搜索、分类筛选和说明（哈希/HMAC、编码、压缩、加解密、JSON、正则、字符串、URL、时间随机、HTTP 断言等通用接口测试方法）；
- 「随机 UA」方法：从内置 20 条常见浏览器 User-Agent 中随机返回一条；
- 复制 `${...}` 片段；
- 自定义 Python 方法的新增、编辑、删除；
- 自定义方法默认填入一个完整示例（import、哈希、Base64、JSON、参数和异常处理）。

![常用方法页面](docs/methods.png)

内置方法已通用化，不依赖白鲸 VPN；白鲸配置中的 DES key `google.c` 是目标接口专用参数，仍保留在 [configs/whitewhale_vpn.yaml](configs/whitewhale_vpn.yaml) 中，配置本身未改。

### 自定义方法

点击「＋ 自定义方法」会默认生成完整示例，包括名称、说明、调用片段和可运行脚本：

```python
import base64
import hashlib
import json
import re


def run(value, salt="scanacount", upper=True):
    text = f"{value}:{salt}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    data = {"value": str(value), "digest": digest, "encoded": encoded}
    result = json.dumps(data, ensure_ascii=False)
    return result.upper() if upper else result
```

- 支持 `import` 标准库和当前环境已安装/已打包的第三方库；
- 脚本必须定义 `run(...)`；
- 保存到 `data/custom_methods.json`，注册为模板函数 `name`；
- 调用片段可写成 `${name(username)}`；
- 脚本能访问网络和文件系统，不是安全沙箱；只添加你信任的代码。

![新增自定义方法默认示例](docs/custom_method_dialog.png)

### 变量引用高亮

配置源码、请求 URL/Body、断言原因/详情中的变量引用会高亮显示：

- `${host}`、`${md5(password)}` 等表达式；
- `{host}`、`{username}` 等简单变量简写。

`${...}` 支持表达式；`{name}` 只做简单变量替换，不执行表达式。

![变量高亮](docs/source_highlight.png)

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

## LadderVPN 登录检测配置

配置文件：[`configs/laddervpn_login.yaml`](configs/laddervpn_login.yaml)

已确认的登录流程：

```text
POST https://www.laddervpn.org/ucenter/login
Content-Type: application/x-www-form-urlencoded
email=<urlencode(username)>
password=<urlencode(password)>
```

- 登录失败会重定向回 `/ucenter/login` 或显示 `Sign-in failed`；
- 配置会再访问 `/ucenter/index`，提取套餐页标题和套餐关键词；
- 当前把登录成功标记为 **valid / 登录有效**，并输出 `login_title`、`panel_title`、`plan_hint`、`final_url`。

> `/ucenter/index#/ladder/manageplan` 是 Angular 单页应用，套餐数据由前端接口加载；  
> 免费账号页面也可能出现 VIP/升级字样，不能只凭页面文本判付费。  
> 要完成 paid/free 分类，需要用**授权测试账号**抓取套餐接口响应后再补 `classify` 规则。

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

## 打包 EXE

需要 Windows + Python 3.10+：

```bat
build_exe.bat
```

脚本会安装 PyInstaller 并执行 [`ScanAccountTool.spec`](ScanAccountTool.spec)，生成：

```text
dist\ScanAccountTool.exe
```

这是单文件、无控制台窗口的 GUI 程序。首次启动会在 exe 同级创建：

```text
configs\              # 自动释放内置配置（白鲸VPN/示例）
data\                 # results.db、settings.json、custom_methods.json
```

因此请把 exe 放在**可写目录**（例如 `D:\Tools\ScanAccountTool\`），不要放在 `Program Files` 根目录。升级时替换 exe 即可，`configs/` 和 `data/` 不会被覆盖。

也可以直接使用 Python 源码运行；打包产物末尾的 `--smoke-test` 参数用于无界面自检：

```bat
dist\ScanAccountTool.exe --smoke-test
```

> **Windows 任务栏图标**：程序启动时会设置 `AppUserModelID`，并从 `assets/icon.ico` 加载多尺寸图标。如果替换旧 exe 后任务栏仍显示旧图标，这是 Windows 图标缓存：取消固定/重新固定任务栏图标，或重启资源管理器（`taskkill /f /im explorer.exe & start explorer.exe`）即可。

## 项目结构

```text
.
├─ obpy/
│  ├─ core/            # 配置、模板、加解密、HTTP、代理、调度、SQLite、自定义方法
│  ├─ ui/              # PySide6 界面（页面、模型、主题、线程）
│  │  ├─ config_dialogs.py    # 解析/提取/断言/分类弹窗
│  │  ├─ request_editor.py    # 单个请求可视化编辑
│  │  ├─ methods_palette.py   # 常用方法面板（内置 + 自定义）
│  │  ├─ custom_method_dialog.py # 自定义 Python 方法
│  │  ├─ module_picker.py     # 新增模块选择
│  │  └─ pages/config_studio_page.py  # 配置列表/工作台
│  ├─ cli.py           # 命令行
│  ├─ settings.py      # 桌面设置
│  └─ paths.py         # 源码/打包路径
├─ assets/             # 应用图标
├─ configs/            # 检测配置（白鲸VPN / LadderVPN / 示例）
├─ combos/             # 示例账号（虚构）
├─ proxies/            # 示例代理格式（不可用）
├─ tests/              # pytest + mock 服务器 + 本地代理
├─ docs/               # 配置语法、架构、白鲸VPN分析、截图
├─ ScanAccountTool.spec   # PyInstaller 构建配置
├─ build_exe.bat       # 一键构建 EXE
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
