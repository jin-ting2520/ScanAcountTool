# 配置语法（obpy/v1）

配置可以是 YAML（推荐）或 JSON。根节点是对象，最小可用配置只有一个 `name` 和 `requests`。

## 0. 兼容别名与可视化编辑

配置加载时会归一化常见别名，同时保留未知字段（因此可以在配置里放自定义 `ui`/扩展字段而不影响运行）：

| 规范键 | 可用别名 |
| --- | --- |
| `requests` | `steps` / `request` / `http_requests` |
| `shared_variables` | `globals` / `global_variables` / `shared` |
| `variables` | `vars` |
| `classify` | `classification` / `result_rules` / `results` |
| `defaults` | `options` |
| 请求 `headers` | `header` |
| 请求 `params` | `query` |
| 请求 `body` | `data` / `payload` / `request_body` |
| 请求 `body_type` | `body_format` |
| 请求 `checks` | `assertions` / `assert` / `validations` |
| 请求 `extract` | `parsing` / `parse` / `extractors` |
| 请求 `decode` | `parsers` / `transforms` / `decoders` |

另外：

- `metadata: {author, version, tags, description}` 可以作为顶层字段的替代；
- `headers` / `params` 支持 `{key: value}`、`[{name, value}]`、`[[key, value]]`；
- `extract` 支持映射，也支持带 `name` 的规则列表（见第 5 节）；
- `shared_variables` 每个运行批次计算一次，`variables` 每个 combo 计算一次。

桌面端的「配置编辑」页面会把这些结构加载成表单；未知字段在保存时保留。源码页可直接编辑 YAML/JSON，点击「应用源码到可视化」后再保存。

## 1. 顶层字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schema` | string | 否 | 固定 `obpy/v1` |
| `name` | string | 是 | 配置名称，也用于结果库展示 |
| `description` | string | 否 | 描述 |
| `author` / `version` | string | 否 | 作者与版本 |
| `tags` | list | 否 | 标签 |
| `defaults` | object | 否 | 所有请求的默认参数（见下） |
| `shared_variables` | object | 否 | **每个运行批次计算一次**，所有账号共享 |
| `variables` | object | 否 | **每个 combo 计算一次** |
| `requests` | list | 是 | 请求链，至少一个 |
| `classify` | list | 否 | 全局结果分类规则，按顺序匹配 |
| `default_result` | string | 否 | 没有规则命中时的结果，默认 `valid` |
| `default_label` | string | 否 | 默认结果标签 |
| `hit_statuses` | list | 否 | 算作"命中"的状态，默认 `[paid]` |

### defaults

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `timeout` | `20` | 单请求总超时（秒） |
| `connect_timeout` | `6.0` | 连接代理/目标的超时（秒），先于总超时触发，避免死代理等满 20 秒 |
| `retries` | `1` | 单请求网络失败重试次数 |
| `retry_delay` | `1.0` | 重试基础间隔（秒），第 n 次重试乘 n |
| `follow_redirects` | `true` | 跟随重定向 |
| `verify_tls` | `true` | 校验 TLS 证书 |
| `impersonate` | `null` | curl_cffi TLS 指纹：`chrome` / `firefox` / `safari` 等 |
| `http_version` | `null` | `v1.1` / `v2` / `v3`，留空自动协商 |
| `body_type` | `auto` | 请求体编码：`auto/form/json/raw` |

## 2. 请求字段

```yaml
requests:
  - id: login                 # 唯一 ID；默认 request_1...
    method: POST              # GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS
    url: "${host}/login"      # 支持 ${...} 模板
    headers:
      User-Agent: "${ua}"
    params:                   # 可选；会交给 libcurl 做查询参数编码
      lang: zh
    body: "user=${urlencode(username)}&pass=${md5(password)}"
    body_type: form           # auto / form / json / raw；可省略
    timeout: 20               # 覆盖 defaults
    retries: 0
    retry_delay: 1
    follow_redirects: true
    verify_tls: true
    impersonate: null
    http_version: v2
    decode: [...]             # 响应解码流水线
    extract: {...}             # 字段提取
    checks: [...]              # 失败断言/提前结束
    on_decode_error: error    # error / retry / invalid
    save_response: false
    max_body: 2000000
```

`body_type=auto` 时：dict/list 作为表单提交，字符串/字节作为原始内容。
如果服务端要求 JSON，请显式写 `body_type: json` 并给 `body` 一个对象。

## 3. 模板与表达式

字符串里的 `${expression}` 会在运行时求值。**整串只有一个表达式**时保留原生类型（布尔、数字、列表、字典）；否则拼接成字符串。

### 内置函数

| 分类 | 函数 |
| --- | --- |
| 哈希 | `md5` `sha1` `sha256` `sha384` `sha512` `hash_hex(value,algorithm)` `hmac_md5` `hmac_sha1` `hmac_sha256` `hmac_sha512` `hmac_hex(key,value,algorithm)` `pbkdf2_hmac(...)` `crc32` |
| 编码 | `base64_encode` / `b64e` `base64_decode` / `b64d` `base64url_encode` `base64url_decode` `hex_encode` `hex_decode` `urlencode` `urldecode` |
| 对称加密 | `des_encrypt` `des_decrypt` `triple_des_encrypt` `triple_des_decrypt` `aes_encrypt` `aes_decrypt` `aes_gcm_decrypt` `rc4_crypt` `xor_crypt` |
| 非对称 | `rsa_decrypt` `rsa_encrypt` |
| 压缩 | `gzip_decompress` `zlib_decompress` |
| 其他 | `jwt_decode` `json_loads` `json_dumps` `json_get` `regex` `regex_all` `coalesce` `default` |
| URL | `urljoin(base,path)` `query_params(query)` |
| 文本 | `lower` `upper` `strip` `contains` `startswith` `endswith` `split` `join` `int_or` |
| 列表 | `has_item(items,key,value)` |
| 时间/随机 | `now_ms()` `now_ts()` `now_iso()` `random_hex(n)` `random_int(a,b)` `random_ua()` `uuid4()` |
| 内置 | `len` `str` `int` `float` `bool` `any` `all` `min` `max` `sum` `sorted` `list` `dict` `set` `tuple` `range` `abs` `round` `enumerate` `zip` `isinstance` |

示例：

```yaml
variables:
  device_id: "${random_hex(16)}"
  ua: "okhttp/3.12.13"
  ts: "${now_ms()}"
body: "account=${urlencode(username)}&passwd=${md5(password)}"
```

### 安全边界

表达式使用 Python `eval`，但：

- 没有 `__builtins__`、不能 `import`；
- 禁止访问以 `_` 开头的名称/属性（`().__class__` 会被拒绝）；
- 只能调用白名单函数和内置方法（如 `p.get('id')`、`str(x)`）。

配置本身仍应视为可信文件；不要加载来源不明的配置。

## 4. 解码流水线（decode）

`decode` 是对象列表，按顺序执行，最终结果进入 `decoded` 上下文。

```yaml
decode:
  - type: des
    mode: decrypt
    cipher: ecb
    key: "google.c"
    padding: pkcs5
    input: hex
    output: text
  - type: json
```

### 通用字段

| 字段 | 说明 |
| --- | --- |
| `type` | 步骤类型 |
| `input` | `auto/hex/base64/raw/text`（加密类默认 auto） |
| `output` | `text/hex/base64/raw`（解密默认 text，加密默认 hex） |
| `save_as` | 把本步结果同时存入上下文，后续可 `${name}` 使用 |

### 支持的类型

| type | 关键参数 | 说明 |
| --- | --- | --- |
| `hex` / `hex_decode` | — | 十六进制 → bytes |
| `hex_encode` | — | bytes → 十六进制 |
| `base64` / `b64` | `urlsafe` | Base64 解码 |
| `base64_encode` | `urlsafe` | Base64 编码 |
| `url` / `url_decode` | — | URL 解码 |
| `url_encode` | — | URL 编码 |
| `unicode_encode` / `unicode_escape_encode` | — | 文本 → `\uXXXX` Unicode 转义 |
| `unicode_decode` / `unicode_escape_decode` | — | `\uXXXX` → 文本 |
| `json` | — | 解析 JSON（bytes/str 均可） |
| `des` | `key` `mode` `cipher` `iv` `padding` `key_encoding` | DES；`cipher=ecb/cbc/cfb/ofb/ctr` |
| `3des` / `des3` | 同上 | 3DES，key 24 字节 |
| `aes` | `key` `mode` `cipher` `iv` `padding` | AES-CBC/CTR/CFB/OFB/ECB；key 16/24/32 |
| `aes` + `cipher: gcm` | `nonce` `tag` `aad` | AES-GCM；解密必须提供 `tag` |
| `rc4` | `key` | RC4 |
| `xor` | `key` `key_hex` `offset` | 重复密钥 XOR |
| `rsa` / `rsa_decrypt` | `key`(PEM) `padding`(pkcs1/oaep) `input`(base64/hex/raw) | RSA 解密 |
| `rsa_encrypt` | 同上 | RSA 加密 |
| `regex` | `pattern` `group` `default` | 正则提取 |
| `replace` | `old` `new` | 字符串替换 |
| `substr` | `start` `end` | 截取 |
| `trim` | — | 去首尾空白 |
| `gzip` / `zlib` | — | 解压 |
| `jwt` | — | 解码 JWT payload |

`mode` 也兼容直接写 `encrypt` / `decrypt`；加密类步骤默认解密。
DES 的 key 按 App 习惯处理：超过 8 字节截断，不足补 `\0`；AES 要求合法长度。

## 5. 提取（extract）

值可以是：

```yaml
extract:
  token: "result.token"                    # JSON 路径
  token2: {path: "result.token", default: ""}
  email: {regex: '"email"\\s*:\\s*"([^"]+)"', source: "${body}", group: 1}
  computed: {expr: "int(result.code) + 1"}
```

路径支持：

- `a.b.c`
- `a.b[0].c`
- `a["key.with.dots"]`
- `$` 前缀（可选）

也可以写成规则列表（可视化编辑器会归一化为映射）：

```yaml
extract:
  - name: token
    type: json
    path: result.token
  - name: email
    type: regex
    pattern: '"email"\\s*:\\s*"([^"]+)"'
    group: 1
  - name: uid
    type: expr
    expr: "int(result.user.userID)"
```

缺失字段返回 `null`。提取结果会写入上下文，后续请求/规则可直接用 `${token}`、`${email}`。

## 6. 结果输出（output）

把选定的提取字段组装成 JSON 或文本，保存到 SQLite `results.details_json` 的 `output` 字段，不改变结果表格列。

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

- `format` 支持 `json` / `text`；
- JSON 模式按 `fields` 生成对象；
- `fields` 留空时使用全部提取字段；
- 文本模式优先使用 `template`，没有模板时输出 `key=value` 多行；
- 输出可在结果详情「自定义输出」和原始 JSON 中查看；
- 输出中的敏感 key 仍会按现有规则脱敏。

## 7. 失败断言（checks）

```yaml
checks:
  - if: "code != 0 or not token"
    result: invalid
    label: 登录失败
    reason: "code=${code} msg=${msg}"
    stop: true
    details:
      raw_code: "${code}"
```

- `if` 为真时触发；没有 `if` 表示无条件（else）。
- `result`：`invalid/error/retry/paid/free/valid`。
- `stop` 默认 `true`；设为 `false` 会记录但继续后续请求（最终 classify 可覆盖）。
- 触发后立即结束该 combo，不再发后续请求。

## 8. 全局分类（classify）

按顺序匹配，命中即返回；无 `if` 的规则相当于 `else`。

```yaml
classify:
  - if: >-
      any(isinstance(p, dict) and p.get('id') == 'pack' and p.get('val') == 'vip'
          for p in (packs or []))
    result: paid
    label: 有效付费
    reason: "套餐：${abstract}"
    details:
      plan: "${abstract}"
      packs: "${packs}"
  - result: free
    label: 免费无效
    reason: "没有有效付费套餐"
```

`result` 会写入 SQLite 的 `status`，`label` 写入展示名称。
`hit_statuses` 里的状态会标记 `hit=1`，默认 `paid`。

## 9. 上下文变量

运行时表达式可访问：

| 名称 | 说明 |
| --- | --- |
| `username` / `user` | 账号，来自 combo |
| `password` / `pass` | 密码，来自 combo |
| `combo` | Combo 对象 |
| `run_id` | 本次运行 ID |
| `run` | 共享变量字典 |
| 共享变量 | `host`、`device_id` 等 |
| 每 combo 变量 | `variables` |
| `response` | 当前响应：`status_code` `headers` `text` `elapsed_ms` `url` |
| `http_status` | 当前响应状态码 |
| `body` | 当前响应原文 |
| `content` | 当前响应 bytes |
| `decoded` / `data` | 当前请求 decode 后的结果 |
| `<request.id>` | 该请求 decode 后的结果 |
| 提取字段 | `extract` 的结果 |

## 10. 完整示例

见：

- [`configs/whitewhale_vpn.yaml`](../configs/whitewhale_vpn.yaml)（DES + 两段请求 + 套餐分类）
- [`configs/example_json_api.yaml`](../configs/example_json_api.yaml)（简单 JSON API）

## 11. 自定义方法

顶部导航「常用方法」页面支持新增自定义 Python 方法；新增时会默认填入一个完整示例：

```python
import hashlib
import json


def run(value, salt="scanacount"):
    digest = hashlib.sha256(f"{value}:{salt}".encode("utf-8")).hexdigest()
    return json.dumps({"value": str(value), "digest": digest}, ensure_ascii=False)
```

- 名称必须是合法标识符，不能与内置方法（`md5`、`base64_encode` 等）重名；
- 脚本必须定义 `run(...)`；
- 支持 `import` 标准库和已安装/已打包的第三方库；
- 保存到 `data/custom_methods.json`，并注册为模板函数 `name`；
- 调用片段默认 `${name()}`，可在方法编辑器中改成 `${name(username, 'P-')}`；
- 也可直接使用预置模块：`re`、`json`、`base64`、`hashlib`、`hmac`、`math`、`random`、`string`、`time`、`datetime`、`secrets`、`urllib_parse`、`crypto`。

示例配置：

```yaml
variables:
  upper_name: "${my_upper(username)}"

requests:
  - id: demo
    url: "https://example.com/api/${my_upper(username)}"
```

> 自定义方法会在程序内执行 Python 代码，支持 import 后可访问网络和文件系统；
> 它不是安全沙箱，只添加和运行你自己信任的脚本，不要导入来源不明的 `custom_methods.json`。
> 模板表达式本身仍禁止 `import`，这里的 import 仅限自定义方法脚本。

## 12. 与 OpenBullet 的差异

| 能力 | OpenBullet | ScanAccountTool |
| --- | --- | --- |
| 运行环境 | .NET / C# | Python 3.10+ |
| HTTP | HttpClient | libcurl（curl_cffi），HTTP/2、TLS 指纹 |
| 配置 | .loli（C# 对象树） | YAML/JSON（本项目的 DSL） |
| 并发 | 多线程 | asyncio 协程 + 连接池 |
| 代理 | HTTP/SOCKS | HTTP/HTTPS/SOCKS4/SOCKS5/SOCKS5H |
| 结果 | SQLite/CSV | SQLite WAL + CSV/TXT |
| 加解密 | 插件/脚本 | 内置 DES/AES/3DES/RSA/RC4/XOR/JWT 等 |
| 界面 | WPF | PySide6（Windows/Linux/macOS） |

本项目不直接解析 `.loli` 文件；如果需要从 OpenBullet 迁移，按「请求 → 提取 → 断言 → 分类」重写为 YAML 即可。
