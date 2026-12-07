# 架构说明

## 1. 总览

```text
┌───────────────────────────── GUI (PySide6) / CLI ─────────────────────────────┐
│  RunPage / ConfigStudioPage / ProxyPage / ComboPage / ResultsPage / SettingsPage│
│  RunnerThread(QThread)  →  asyncio event loop                                  │
└──────────────────────────────────┬─────────────────────────────────────────────┘
                                   │
                        ┌──────────▼──────────┐
                        │     CheckEngine      │
                        │  queue + workers     │
                        │  stats + rate limit  │
                        └───────┬─────────────┘
              ┌─────────────────┼──────────────────┐
              │                 │                  │
     ┌────────▼────────┐ ┌──────▼───────┐ ┌────────▼────────┐
     │   ProxyPool      │ │ ConfigRunner │ │   ResultStore   │
     │ 轮换/冷却/健康   │ │ 请求链/解码  │ │ SQLite WAL 线程 │
     └────────┬────────┘ │ 提取/分类   │ └────────┬────────┘
              │          └──────┬───────┘          │
              │                 │                  │
              ▼                 ▼                  ▼
        Proxy entries      HttpClient         results / runs
                           (curl_cffi)
```

## 2. 核心模块

| 文件 | 职责 |
| --- | --- |
| `obpy/core/config.py` | YAML/JSON 加载、别名归一化、字段校验、`ConfigDocument`、SHA256 |
| `obpy/core/template.py` | `${...}` 模板、受限表达式、内置函数 |
| `obpy/core/crypto.py` | DES/3DES/AES/RSA/RC4/XOR/哈希原语 |
| `obpy/core/transforms.py` | decode 流水线、hex/base64/JSON/正则 |
| `obpy/core/extractor.py` | JSON 路径与正则提取 |
| `obpy/core/http_client.py` | curl_cffi 异步会话、代理 URL、错误分类、代理检测 |
| `obpy/core/runner.py` | 单个 combo 的请求链、断言、分类、脱敏 |
| `obpy/core/proxies.py` | 代理解析（文本/JSON/API）、静态池、动态 URL 拉取、轮换冷却 |
| `obpy/core/engine.py` | 并发队列、限速、重试、统计、落库；支持静态/动态代理 |
| `obpy/core/storage.py` | SQLite schema、后台批量写入、查询/导出 |
| `obpy/core/custom_methods.py` | 自定义 Python 方法持久化、执行与模板注册 |
| `obpy/ui/config_dialogs.py` | 解析步骤、提取规则、断言/分类弹窗 |
| `obpy/ui/request_editor.py` | 单请求可视化编辑（URL/Body/Headers/解析/断言） |
| `obpy/ui/methods_palette.py` | 常用方法片段面板 + 自定义方法管理（支持独立页面模式） |
| `obpy/ui/methods_picker.py` | 从配置编辑器打开的方法选择器，插入片段 |
| `obpy/ui/custom_method_dialog.py` | 自定义方法脚本编辑与测试，新增时预填完整示例 |
| `obpy/ui/highlighters.py` | `${...}` / `{name}` 变量引用高亮 |
| `obpy/ui/config_debug_dialog.py` | 用一组 combo 真实执行配置的调试窗口 |
| `obpy/ui/pages/methods_page.py` | 顶部导航的常用方法页面 |
| `obpy/ui/module_picker.py` | 新增模块选择（请求/解析/断言/常见方法） |
| `obpy/ui/pages/run_page.py` | 多配置任务列表、任务级设置、实时统计/结果/日志 |
| `obpy/ui/pages/config_studio_page.py` | 配置列表：列表/表单/源码/模块化新增/取消编辑 |
| `obpy/ui/runner_thread.py` | asyncio 引擎放入 QThread，信号回 GUI |
| `obpy/ui/pages/*` | 各页面 |

## 3. 一次 combo 的生命周期

```text
worker 取 combo
  → 选代理（若启用）
  → 为该代理准备 HttpClient（复用/切换）
  → 清空 cookie
  → ConfigRunner:
       对每个 request:
         render URL/headers/body
         rate limiter.wait()
         client.request()
         decode 链 (DES/AES/JSON/...)
         extract (JSON path/regex)
         checks (失败提前结束)
  → classify (paid/free/invalid/...)
  → ProxyPool.release(ok/fail + 延迟)
  → stats + on_result + storage.submit
```

### 并发模型

- 单 asyncio 事件循环，N 个 worker 协程；每个 worker 顺序执行自己的 combo。
- 每个 worker 复用 `HttpClient`（libcurl session）以减少 TLS 握手；代理变化时才重建。
- 账号请求之间不共享 cookie（每个 combo 前 `cookies.clear()`），避免串号。
- `asyncio.Queue` 预填 combo + 每 worker 一个 `None` 哨兵；停止时 worker 检查事件后自然退出。
- 限速器为全局令牌桶，精度到请求级；`rate_limit=0` 关闭。
- 多配置运行时，每个配置对应一个 `RunnerThread`/`CheckEngine`，各自队列、统计和结果；共享 SQLite 结果库。

### 重试与代理

- `ConfigRunner` 对单请求做 `defaults.retries` 次重试（网络层）。
- 返回 `retry` 的结果由 `CheckEngine` 做 combo 级重试，重新 `ProxyPool.acquire()`，因此会换代理。
- 代理失败：`release(ok=False)` → 冷却 `proxy_cooldown` 秒；连续失败达到阈值标记 dead。
- **不静默直连**：启用代理但没有可用代理时，结果记为 `retry`/`error`，不会回退到直连。

## 4. 代理隐蔽性设计

1. `trust_env=False`：libcurl 不读取 `http_proxy` / `https_proxy` / `NO_PROXY`，避免环境变量导致绕过。
2. 显式 `proxies={"http": ..., "https": ..., "all": ...}`。
3. `socks5h://` 远端 DNS，避免本地 DNS 泄露。
4. 失败冷却 + 轮换，不重复打一个坏代理。
5. 可配置 `impersonate=chrome/firefox/...`，让 TLS/HTTP2 指纹更接近浏览器。
6. 代理健康检测只访问 `proxy_check_url`，不发送账号数据。
7. 任务级代理来源：
   - 静态文件 / URL 列表：启动时一次性载入 `ProxyPool`；
   - 动态 URL：`ProxyPool.fetcher` 在需要时直接请求 API，解析文本/JSON 为 `Proxy`；
   - 文件/API 无 scheme 时按对应协议解析，避免 `ip:port` 被误判成 HTTP；
8. 结果中的密码、`_key`、token 等在入库/展示前脱敏。

## 5. 数据存储

SQLite WAL，`results` 与 `runs` 两张表。写入在单独线程中批量执行，GUI 查询使用独立连接，不阻塞事件循环。

关键字段：

- `status`：`paid/free/invalid/error/retry/valid`
- `hit`：是否命中 `hit_statuses`
- `details_json`：提取字段 + 请求元信息（敏感字段替换为 `***`）
- `requests_json`：每个请求的 method/url/status/耗时/解码预览
- `proxy`：脱敏后的代理地址
- `created_at`：本地时区 ISO 时间

唯一约束 `(run_id, username, password)` 防止同一批次重复写入。

## 6. GUI 线程模型

- GUI 主线程只做渲染和轻量查询。
- `RunnerThread` 内创建 asyncio loop；引擎回调直接 `Signal.emit`，Qt 自动排队到 GUI 线程。
- `stop/pause/resume` 由 GUI 调 `loop.call_soon_threadsafe(engine.request_*)`。
- 关闭窗口时先停止并等待线程，再关闭 `ResultStore`。
- 主窗口使用顶部导航栏（运行控制台/配置列表/常用方法/代理池/账号/结果库/设置），内容区为 `QStackedWidget`。

## 7. 性能取舍

- **curl_cffi vs aiohttp/httpx**：选择 libcurl 是为了 SOCKS4 支持、连接池、HTTP/2、TLS 指纹；代价是 Windows 上建议 Selector 事件循环（已设置）。
- **每 worker 一个会话**：兼顾连接复用与代理隔离；如果代理每 combo 都变，会重建会话，这是代理轮换的固有成本。
- **结果写库异步化**：批量提交，避免 SQLite 锁等待拖慢网络协程。
- **GUI 表格上限**：实时表 2000 行，完整数据在 SQLite 查询页。

## 8. 多配置运行控制台

- 每个任务在详情页拥有独立的 combo 数据源；
- 每个任务支持断点续跑：按配置 SHA + combo 路径记录已完成账号哈希，配置目录移动/复制不影响识别；超时/代理错误不记录，停止或重启后继续剩余账号；
- 进入运行页只显示任务列表；点击任务行切换到独立的详情页（列表隐藏）；
- 详情页可返回列表；每个配置对应一个 `RunTask`；
- 任务表格单行显示配置、代理、并发、状态、进度和计数；
- 详情页左侧设置该任务的 combo、代理方式、并发、重试、限速、延迟和停止策略；右侧仅展示该任务的统计、结果和日志；
- 「开始全部」为每个待运行任务创建独立 `RunnerThread`，共享 `ResultStore`，互不阻塞；
- 代理池页面支持多条远程源，每行保存 `url`、`protocol`、`enabled`；
- 「获取并导入」按行协议解析无 scheme 的 `ip:port`，去重后直接加入代理池，不自动检测；
- 远程源配置保存到 `AppSettings.remote_proxy_sources`（`data/settings.json`）；
- 运行任务可选择「代理池已配置代理」，直接使用导入后的代理池，不显示协议输入；
- 代理导入/获取后不会自动检测，只有代理池页面手动点击「检测全部」才执行健康检测；
- 代理池内所有代理 dead 后，`ProxyPool` 通过 `fetcher` 重新请求已配置的 URL（请求 URL / 代理池远程源）；
- 任务代理方式仅三种：代理池已配置代理 / 请求 URL / 代理文件；
- 每个代理默认最多 3 个并发请求（任务详情可调，0 为不限）；连接超时默认 6 秒；连接超时/代理错误立即标记 dead，避免死代理被 100 个 worker 同时占用；
- 代理连接/超时失败不会在同一个代理上做请求级重试，而是返回 `retry` 给引擎，换一个代理再做账号级重试；`retry`/`error` 不计入已检测，也不会写入断点；
- 每个任务拥有独立 `ProxyPool`，代理 dead / 冷却状态只作用于当前任务，不共享给其他配置；详情页显示本任务代理池的可用、冷却、已淘汰数量；
- 启动代理池任务时会排除手动检测为 `ok=false` 的代理；未检测的代理仍可参与运行；若代理池全部被排除但配置了远程源，则改为按需从源重新获取；
- 池子全部 dead 时每 5 秒重试代理源；如果源返回同一批代理，最多每 30 秒重置一次 dead 状态，避免 `add_proxies` 因 key 重复跳过导致永远“可用 0”；详情页显示最近刷新时间、新增数量和源错误；
- 请求 URL 与代理文件都按 HTTP / SOCKS4 / SOCKS5 分别配置输入；无 scheme 的 `ip:port` 按对应协议解析；

## 9. 配置列表与模块化编辑

原「检测配置」和「配置编辑」已合并为顶部导航中的 **配置列表**：

1. **全部配置**：左侧列表展示 `configs/` 下所有 YAML/JSON，支持搜索、新建、导入、删除；
2. **可视化编辑**：基础信息、默认参数、共享/账号变量、请求列表 + 单请求编辑器、分类规则；
3. **源码**：YAML/JSON 源码可直接编辑并应用；`${...}` / `{name}` 变量引用高亮。

辅助操作：

- 请求列表的「＋ 新增模块」弹出请求 / 解析 / 断言 / 常见方法四类模块；
- 「常见方法」打开 `MethodPickerDialog`，将片段插入最近编辑的输入框；管理页在顶部导航；
- 「调试」打开 `ConfigDebugDialog`，用临时 `Combo` 执行 `ConfigRunner.run`，展示状态/提取/请求/解码预览，不写结果库；
- 「解析」再细分解码步骤与字段提取；
- 「取消编辑」丢弃未保存修改并从磁盘重新加载。

常用方法管理页在顶部导航；配置编辑器的「新增模块 → 常见方法」仍保留选择器用于插入片段。

`ConfigDocument` 保留原始 dict（包括未知字段），可视化编辑只更新已知键；保存前统一
`normalize_config_data()` + `config_from_dict()` 校验，因此手写配置和可视化编辑不会互相破坏。
`assertions`/`checks`、`parsing`/`extract`、`classification`/`classify` 等别名在加载时归一化，
这也让老配置和不同习惯的配置都能进入同一个表单。

## 10. 常用方法与变量高亮

- 「常用方法」是顶部导航独立页面，内置方法用于搜索/复制片段，自定义方法在页面内增删改；
- 新增自定义方法默认填入完整示例（import、哈希、Base64、JSON、参数、异常）；
- 自定义方法支持 `import` 标准库/已安装模块；脚本可访问网络/文件系统，不是安全沙箱；
- 配置源码、请求 URL/Body、断言原因/详情使用 `TemplateHighlighter` 高亮 `${...}` 与 `{name}`；
- `${...}` 支持表达式；`{name}` 仅做简单变量替换。
- `username` / `password` 固定来自 combo，`user` / `pass` 是别名；可视化变量区会提示。
- Decode 类型是固定白名单；新增 Unicode 转义编码/解码。

## 11. 打包

`ScanAccountTool.spec` 使用 PyInstaller 生成单文件无控制台 `dist/ScanAccountTool.exe`。
`obpy/paths.py` 在 `sys.frozen` 时把 `APP_ROOT` 指向 exe 所在目录，数据/配置写在 exe 同级，
首次启动会把 `_MEIPASS` 中内置的 `configs/` 示例复制到外部目录。`--smoke-test` 用于打包后自检。

## 12. 限制与后续方向

- 不解析 OpenBullet `.loli` 配置，需要手工迁移为 YAML。
- 没有浏览器自动化/验证码识别；纯 HTTP 接口检测。
- 付费/免费规则是配置级表达式，不是硬编码；不同站点可写不同 `classify`。
- 可扩展：代理订阅自动刷新、Discord/Webhook 通知、多配置队列、指标 Prometheus。
