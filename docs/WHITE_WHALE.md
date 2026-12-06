# 白鲸VPN（com.bjchuhai 1.47）接口分析

> 目标：为 `configs/whitewhale_vpn.yaml` 提供可复核的协议依据。
> 样本：`白鲸VPN-白嫖30天.apk`，SHA-256 `44af0f728ce922489a05b184648e7efc32f6d434b93c880affe9641c621681ec`
> 包名/版本：`com.bjchuhai` / versionName `1.47` / versionCode `47`，minSdk 21 / targetSdk 28，`arm64-v8a`
> 分析日期：2026-12-06 ～ 2026-12-07

## 1. 结论

| 方向 | 是否加密 | 算法 / 参数 |
| --- | --- | --- |
| 响应体（服务端 → 客户端） | 是 | `DES/ECB/PKCS5Padding`，Key = `"google.com"` 前 8 字节 = `"google.c"`，密文为 **hex 字符串**，明文 UTF-8 JSON |
| 请求体 | 否 | `application/x-www-form-urlencoded`：`account=账号&passwd=MD5(密码)`（小写 32 位 hex） |
| URL Query | 否、无签名 | 13 个固定基础参数（见下） |
| 域名下发 | 是 | 同一套 DES；启动时从伪装成 `.jpg/.png` 的地址拉取 `hostMain` / `hostBackup` |

没有 AES、没有 RSA、没有请求签名；登录请求的密码只是 MD5。

## 2. 登录

```http
POST https://wa01.googla.org/account/login?platform=2&api_version=14&app_version=1.47&lang=zh&_key=&market_id=A1000&pkg=com.bjchuhai&device_id=<16位hex>&model=Pixel%207&sys_version=13&ts=<毫秒>&sub_pkg=com.bjchuhai&version_code=47
Content-Type: application/x-www-form-urlencoded
User-Agent: okhttp/3.12.13

account=<账号>&passwd=<MD5(密码)>
```

基础参数（`Utils.appendBaseParams`，顺序即客户端 append 顺序）：

| 参数 | 来源 |
| --- | --- |
| `platform` | `2`（Android） |
| `api_version` | `"14"` |
| `app_version` | `1.47` |
| `lang` | `zh` |
| `_key` | 登录后 `result._key`，登录前为空 |
| `market_id` | `A1000` |
| `pkg` | `com.bjchuhai` |
| `device_id` | Android ID（16 位 hex） |
| `model` | 机型 |
| `sys_version` | 系统版本 |
| `ts` | 当前毫秒时间戳 |
| `sub_pkg` | `com.bjchuhai` |
| `version_code` | `47` |

服务端会强制校验基础参数：缺少时返回 `code=101`、`arg` 指出第一个缺失项（实测先校验 `pkg`）。

## 3. 响应

HTTP 头是 `Content-Type: application/json`，但正文实际是 hex 字符串。解密流程：

```text
hex -> bytes -> DES/ECB/PKCS5 解密 -> UTF-8 JSON
```

实测（虚构账号 `testacc001` / `Test123456`，2026-12-06）：

```json
{"ts":1796580751895,"status":0,"result":{"code":104,"msg":"账号或密码错误","datas":{}}}
```

Java 侧等价实现（`top.niunaijun.switchhttp.utils.DesBox`）：

```java
Cipher.getInstance("DES");              // 默认 DES/ECB/PKCS5Padding
byte[] key = new byte[8];               // "google.com" 只取前 8 字节
System.arraycopy(secret.getBytes(), 0, key, 0, 8); // 明文密钥实际是 "google.c"
decrypt(new String(hexStr2ByteArr(body)));         // hex -> bytes -> decrypt
```

登录成功时 `result._key` 是后续请求的令牌，放在 query 的 `_key`。

## 4. 用户详情与账号类型

```http
GET https://wa01.googla.org/pack/info/me?platform=2&...&_key=<result._key>&ts=<毫秒>
```

响应同样是 DES-hex，解密后：

```jsonc
{
  "status": 1,
  "result": {
    "myPack": [
      // 例：有效付费
      {"id": "pack", "title": "套餐", "content": "VIP会员 30 天", "val": "vip"}
      // 例：免费
      // {"id": "traffic", "title": "流量", "content": "免费流量 1GB", "val": ""}
    ],
    "abstractInfo": "VIP会员 30 天",
    "warningType": 0,
    "warningMsg": "",
    "latestNoticeTime": 0,
    "latestTicketTime": 0,
    "noticeNewId": 0,
    "latestBuy": "2026-11-30 12:00:00"
  }
}
```

### 付费判定：复刻 App 的 `UserInfo.isVip()`

APK 的 `com.speed.shadowsocks.biz.model.UserInfo` 被控制流平坦化/字符串混淆。
通过解析 smali 状态机并模拟执行，得到精确真值表：

| id | val | `isVip()` |
| --- | --- | --- |
| `pack`（忽略大小写） | `vip`（忽略大小写） | **true** |
| 其他 | 其他 | false |

`UserPack` 构造时遍历 `result.myPack`，只要任一元素 `UserInfo.isVip()==true`，
就把 `UserPack.isVip` 置为 1；UI 用它显示 VIP 图标。

因此本项目配置使用同一条件：

```python
any(
    isinstance(p, dict)
    and str(p.get("id", "")).strip().lower() == "pack"
    and str(p.get("val", "")).strip().lower() == "vip"
    for p in (result.get("myPack") or [])
)
```

- **有效付费**：登录成功，且 `myPack` 中存在 `id=pack` + `val=vip`；
- **免费无效**：登录成功，但没有该套餐；
- **无效**：登录失败（如 code 104）或 `_key` 失效导致 `abstractInfo` 变成未登录。

### 令牌失效的边界行为

`_key` 伪造/过期时，`/pack/info/me` 仍返回 HTTP 200 + `status=1`，但：

```json
{"myPack":[],"abstractInfo":"未登录（点击此处登录或注册）", ..., "warningMsg":"马上注册享免费VPN流量"}
```

即服务端把无效令牌**降级为未登录**，不报错。配置因此额外检查：

```yaml
- if: "abstract and '未登录' in str(abstract)"
  result: invalid
```

404/网关错误页是普通 HTML，不是 hex；DES 解密会失败。配置的 `on_decode_error` 默认按 `error` 处理。

## 5. 域名下发（wa01.googla.org 的来源）

`wa01.googla.org` 不在 APK 字符串里，是服务端下发的：

1. `Utils.CONFIG_URLS` 写死 6 个伪装成图片的地址，例如
   `http://27.124.2.241:8021/imgs/logo_2021_a.jpg`；
2. `SwitchCore.getJsonContent()` 用同一套 DES 解密；
3. 实测解出：

```json
{"hostMain":["https://wa01.googla.org","https://co01.jurasic.net"],"hostBackup":["http://139.224.27.183"]}
```

所以配置默认使用 `hostMain[0]`。如果目标更换域名，只需改 `shared_variables.host`。

## 6. 验证记录

| 项目 | 结果 |
| --- | --- |
| DES 标准向量 `133457799BBCDFF1` / `0123456789ABCDEF` | `85E813540F0AB405`，通过 |
| 真实登录（虚构账号） | HTTP 200，解密得到 `code=104 账号或密码错误` |
| 真实 `/pack/info/me`（无 `_key`） | HTTP 200，解密得到 `abstractInfo=未登录…`、`myPack=[]` |
| 本地 mock：paid / free / invalid | 分别得到 `paid` / `free` / `invalid` |
| HTTP / SOCKS4 / SOCKS5 本地代理 | 均成功走代理并解密响应 |
| `NO_PROXY` 绕过测试 | 修复前会直连；设置 `trust_env=False` 后强制走代理 |

> 付费/免费的真实账号路径使用 mock 响应验证（因为仓库不包含真实账号）；分类条件来自 APK 字节码，且登录/解密链路已在真实服务器验证。没有在真实服务上使用任何真实账号。

## 7. 合法使用

本分析仅针对用户提供的 APK 与其自有/授权测试账号，用于接口兼容性测试。
请勿将本项目用于未经授权的凭据填充、撞库、盗号或绕过计费。
