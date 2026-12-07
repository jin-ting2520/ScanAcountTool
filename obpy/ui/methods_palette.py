"""常用方法面板（内置表达式 + 自定义 Python 方法；支持独立页面和配置编辑器插入模式）。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.custom_methods import CustomMethodStore
from .custom_method_dialog import CustomMethodDialog
from .highlighters import TemplateHighlighter
from .widgets import Card

METHODS: list[dict[str, str]] = [
    # 哈希 / HMAC
    {"category": "哈希", "name": "MD5", "snippet": "${md5(password)}",
     "desc": "32 位小写 MD5，常用于签名前的密码字段"},
    {"category": "哈希", "name": "SHA-1", "snippet": "${sha1(data)}",
     "desc": "SHA-1 十六进制摘要"},
    {"category": "哈希", "name": "SHA-256", "snippet": "${sha256(data)}",
     "desc": "SHA-256 十六进制摘要"},
    {"category": "哈希", "name": "SHA-384", "snippet": "${sha384(data)}",
     "desc": "SHA-384 十六进制摘要"},
    {"category": "哈希", "name": "SHA-512", "snippet": "${sha512(data)}",
     "desc": "SHA-512 十六进制摘要"},
    {"category": "哈希", "name": "HMAC-MD5", "snippet": "${hmac_md5(key, data)}",
     "desc": "HMAC-MD5(key, message)，返回十六进制"},
    {"category": "哈希", "name": "HMAC-SHA256", "snippet": "${hmac_sha256(key, data)}",
     "desc": "HMAC-SHA256(key, message)，返回十六进制"},
    {"category": "哈希", "name": "CRC32", "snippet": "${crc32(data)}",
     "desc": "CRC32 无符号整数，常用于校验参数"},
    {"category": "哈希", "name": "自定义哈希", "snippet": "${hash_hex(data, 'sha3_256')}",
     "desc": "hashlib 支持的任意算法，如 sha3_256 / blake2b / md4"},
    {"category": "哈希", "name": "自定义 HMAC", "snippet": "${hmac_hex(key, data, 'sha384')}",
     "desc": "任意 hashlib 算法的 HMAC，返回十六进制"},
    {"category": "哈希", "name": "PBKDF2", "snippet": "${pbkdf2_hmac(password, salt, 10000, 'sha256', 32)}",
     "desc": "PBKDF2-HMAC 派生密钥，返回 hex"},
    # 编码
    {"category": "编码", "name": "Base64 编码", "snippet": "${base64_encode(data)}",
     "desc": "UTF-8 文本 Base64 编码"},
    {"category": "编码", "name": "Base64 解码", "snippet": "${base64_decode(body)}",
     "desc": "Base64 解码为文本"},
    {"category": "编码", "name": "Base64URL 编码", "snippet": "${base64url_encode(data)}",
     "desc": "URL 安全 Base64，常用于 JWT/回调参数"},
    {"category": "编码", "name": "Base64URL 解码", "snippet": "${base64url_decode(token)}",
     "desc": "URL 安全 Base64 解码，自动补 padding"},
    {"category": "编码", "name": "URL 编码", "snippet": "${urlencode(username)}",
     "desc": "对参数做 URL 编码，防止特殊字符破坏请求"},
    {"category": "编码", "name": "URL 解码", "snippet": "${urldecode(data)}",
     "desc": "URL 解码"},
    {"category": "编码", "name": "HEX 编码", "snippet": "${hex_encode(data)}",
     "desc": "UTF-8 字节转小写 hex"},
    {"category": "编码", "name": "HEX 解码", "snippet": "${hex_decode(data)}",
     "desc": "hex 字符串转文本"},
    # 压缩
    {"category": "压缩", "name": "Gzip 解压", "snippet": "${gzip_decompress(data, 'base64', 'text')}",
     "desc": "解压 gzip 数据，输入/输出编码可调"},
    {"category": "压缩", "name": "Zlib 解压", "snippet": "${zlib_decompress(data, 'base64', 'text')}",
     "desc": "解压 zlib 数据，输入/输出编码可调"},
    # 加密 / 解密
    {"category": "加解密", "name": "DES 解密", "snippet": "${des_decrypt(data, key, 'ecb', '', 'hex', 'text')}",
     "desc": "DES/ECB 解密；参数依次为密文、key、mode、iv、输入编码、输出编码"},
    {"category": "加解密", "name": "DES 加密", "snippet": "${des_encrypt(data, key, 'ecb', '', 'text', 'hex')}",
     "desc": "DES/ECB 加密，输出 hex"},
    {"category": "加解密", "name": "AES-CBC 解密", "snippet": "${aes_decrypt(data, key, 'cbc', iv, 'base64', 'text')}",
     "desc": "AES-CBC/PKCS#5 解密；key 16/24/32 字节"},
    {"category": "加解密", "name": "AES-CBC 加密", "snippet": "${aes_encrypt(data, key, 'cbc', iv, 'text', 'base64')}",
     "desc": "AES-CBC/PKCS#5 加密，输出 Base64"},
    {"category": "加解密", "name": "3DES 解密", "snippet": "${triple_des_decrypt(data, key, 'ecb', '', 'hex', 'text')}",
     "desc": "3DES/ECB 解密；key 需要 24 字节"},
    {"category": "加解密", "name": "3DES 加密", "snippet": "${triple_des_encrypt(data, key, 'ecb', '', 'text', 'hex')}",
     "desc": "3DES/ECB 加密，输出 hex"},
    {"category": "加解密", "name": "AES-ECB 解密", "snippet": "${aes_decrypt(data, key, 'ecb', '', 'base64', 'text')}",
     "desc": "AES-ECB/PKCS#5 解密"},
    {"category": "加解密", "name": "AES-CTR 解密", "snippet": "${aes_decrypt(data, key, 'ctr', nonce, 'base64', 'text')}",
     "desc": "AES-CTR 解密，nonce 作为 iv 参数"},
    {"category": "加解密", "name": "AES-CFB 解密", "snippet": "${aes_decrypt(data, key, 'cfb', iv, 'base64', 'text')}",
     "desc": "AES-CFB 解密"},
    {"category": "加解密", "name": "AES-OFB 解密", "snippet": "${aes_decrypt(data, key, 'ofb', iv, 'base64', 'text')}",
     "desc": "AES-OFB 解密"},
    {"category": "加解密", "name": "AES-GCM 解密", "snippet": "${aes_gcm_decrypt(data, key, nonce, tag, 'base64', 'text')}",
     "desc": "AES-GCM 解密，tag 支持 Base64/hex"},
    {"category": "加解密", "name": "RSA 解密", "snippet": "${rsa_decrypt(data, private_key, 'pkcs1', 'base64', 'text')}",
     "desc": "RSA 私钥解密，支持 pkcs1/oaep"},
    {"category": "加解密", "name": "RSA 加密", "snippet": "${rsa_encrypt(data, public_key, 'pkcs1', 'text', 'base64')}",
     "desc": "RSA 公钥加密，输出 Base64"},
    {"category": "加解密", "name": "RC4", "snippet": "${rc4_crypt(data, key, 'text', 'hex')}",
     "desc": "RC4 对称加密/解密，输出 hex"},
    {"category": "加解密", "name": "XOR", "snippet": "${xor_crypt(data, key)}",
     "desc": "重复密钥 XOR；可在 decode 步骤里设置 key_hex/offset"},
    {"category": "加解密", "name": "JWT 解码", "snippet": "${json_dumps(jwt_decode(token))}",
     "desc": "解码 JWT payload（不校验签名）"},
    # JSON
    {"category": "JSON", "name": "JSON 路径", "snippet": "result.data.token",
     "desc": "extract 的 JSON 路径写法，支持 a.b[0].c"},
    {"category": "JSON", "name": "json_get", "snippet": "${json_get(decoded, 'result.token')}",
     "desc": "在表达式里安全读取 JSON 字段，缺失返回空"},
    {"category": "JSON", "name": "JSON 解析", "snippet": "${json_loads(body)}",
     "desc": "把响应文本解析为对象/列表"},
    {"category": "JSON", "name": "JSON 序列化", "snippet": "${json_dumps(decoded)}",
     "desc": "把对象/列表转成 JSON 字符串"},
    {"category": "JSON", "name": "JSON 字段断言", "snippet": "json_get(decoded, 'data.token') is not None",
     "desc": "断言 JSON 中指定路径存在"},
    # 正则 / 字符串
    {"category": "正则/字符串", "name": "正则提取", "snippet": "${regex(body, '\"token\"\\s*:\\s*\"([^\"]+)\"', 1)}",
     "desc": "从响应文本提取第一个分组"},
    {"category": "正则/字符串", "name": "正则全部提取", "snippet": "${regex_all(body, 'id=(\\d+)')}",
     "desc": "返回所有匹配结果"},
    {"category": "正则/字符串", "name": "转小写", "snippet": "${lower(data)}",
     "desc": "字符串转小写"},
    {"category": "正则/字符串", "name": "转大写", "snippet": "${upper(data)}",
     "desc": "字符串转大写"},
    {"category": "正则/字符串", "name": "去空白", "snippet": "${strip(data)}",
     "desc": "去掉首尾空白"},
    {"category": "正则/字符串", "name": "包含判断", "snippet": "contains(body, 'success')",
     "desc": "断言响应包含指定文本"},
    {"category": "正则/字符串", "name": "前缀判断", "snippet": "startswith(body, '{')",
     "desc": "断言响应以指定内容开头"},
    {"category": "正则/字符串", "name": "分割字符串", "snippet": "${split(data, ':')}",
     "desc": "按分隔符分割为列表"},
    {"category": "正则/字符串", "name": "合并列表", "snippet": "${join(items, ',')}",
     "desc": "把列表合并为字符串"},
    # 时间 / 随机
    {"category": "时间/随机", "name": "随机 UA", "snippet": "${random_ua()}",
     "desc": "从内置 20 条常见浏览器 User-Agent 中随机返回一条"},
    {"category": "时间/随机", "name": "毫秒时间戳", "snippet": "${now_ms()}",
     "desc": "当前毫秒时间戳，常用于 ts 参数"},
    {"category": "时间/随机", "name": "秒时间戳", "snippet": "${now_ts()}",
     "desc": "当前秒级时间戳（浮点）"},
    {"category": "时间/随机", "name": "ISO 时间", "snippet": "${now_iso()}",
     "desc": "当前 UTC ISO-8601 时间"},
    {"category": "时间/随机", "name": "随机 hex", "snippet": "${random_hex(16)}",
     "desc": "生成 16 位十六进制，例如 device_id"},
    {"category": "时间/随机", "name": "随机整数", "snippet": "${random_int(100000, 999999)}",
     "desc": "生成指定范围随机整数"},
    {"category": "时间/随机", "name": "UUID4", "snippet": "${uuid4()}",
     "desc": "随机 UUID"},
    # URL / 查询参数
    {"category": "URL", "name": "URL 拼接", "snippet": "${urljoin(base_url, path)}",
     "desc": "安全拼接 base URL 与相对路径"},
    {"category": "URL", "name": "查询参数解析", "snippet": "${json_dumps(query_params(query))}",
     "desc": "把 a=1&b=2 解析为 JSON 对象"},
    # HTTP 断言
    {"category": "断言", "name": "状态码 200", "snippet": "http_status == 200",
     "desc": "断言 HTTP 状态码为 200"},
    {"category": "断言", "name": "状态码 2xx", "snippet": "200 <= http_status < 300",
     "desc": "断言 HTTP 状态码为成功范围"},
    {"category": "断言", "name": "响应非空", "snippet": "len(body) > 0",
     "desc": "断言响应正文非空"},
    {"category": "断言", "name": "Content-Type", "snippet": "contains(response['headers'].get('content-type', ''), 'application/json')",
     "desc": "断言响应 Content-Type 包含 application/json"},
    {"category": "断言", "name": "列表任意匹配", "snippet": "has_item(items, 'status', 'active')",
     "desc": "判断 list[dict] 中是否存在指定 key/value"},
    {"category": "断言", "name": "Token 非空", "snippet": "not token",
     "desc": "断言的 if 表达式：token 缺失时触发"},
    {"category": "断言", "name": "默认值", "snippet": "${default(token, '')}",
     "desc": "值为空时返回 fallback"},
    {"category": "断言", "name": "安全转整数", "snippet": "${int_or(value, 0)}",
     "desc": "转换失败时返回默认整数"},
    # 变量
    {"category": "变量", "name": "账号", "snippet": "${username}",
     "desc": "当前 combo 的账号"},
    {"category": "变量", "name": "密码", "snippet": "${password}",
     "desc": "当前 combo 的密码"},
    {"category": "变量", "name": "共享变量", "snippet": "${device_id}",
     "desc": "shared_variables 中的变量，本批次所有账号共享"},
]


class MethodsPalette(QWidget):
    insert_requested = Signal(str)

    def __init__(self, store: CustomMethodStore, parent=None, allow_insert: bool = True):
        super().__init__(parent)
        self.store = store
        self.allow_insert = allow_insert
        self.items: list[dict[str, Any]] = []
        self._build()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        hint = QLabel(
            (
                "常用表达式与字段写法。点击「插入到当前输入框」会写入最近获得焦点的 URL / Body / 条件等文本框；"
                "也可以复制到剪贴板。自定义方法使用 Python 编写并保存到 data/custom_methods.json。"
            ) if self.allow_insert else (
                "常用表达式与字段写法；可复制片段到配置的 URL、Body、断言中使用。"
                "自定义方法使用 Python 编写并保存到 data/custom_methods.json。"
            )
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)
        row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索方法或说明…")
        self.search_edit.textChanged.connect(self.refresh)
        row.addWidget(self.search_edit, 1)
        self.category_combo = QComboBox()
        self.category_combo.setMinimumWidth(130)
        self.category_combo.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.category_combo)
        if self.allow_insert:
            insert_btn = QPushButton("插入到当前输入框")
            insert_btn.setObjectName("PrimaryButton")
            insert_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            insert_btn.clicked.connect(self._insert)
            row.addWidget(insert_btn)
        copy_btn = QPushButton("复制片段")
        copy_btn.setObjectName("GhostButton")
        copy_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        copy_btn.clicked.connect(self._copy)
        row.addWidget(copy_btn)
        root.addLayout(row)

        tools = QHBoxLayout()
        add_btn = QPushButton("＋ 自定义方法")
        add_btn.setObjectName("GhostButton")
        add_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add_btn.clicked.connect(self.open_new_custom)
        edit_btn = QPushButton("编辑自定义")
        edit_btn.setObjectName("GhostButton")
        edit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        edit_btn.clicked.connect(self.open_edit_custom)
        delete_btn = QPushButton("删除自定义")
        delete_btn.setObjectName("DangerButton")
        delete_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        delete_btn.clicked.connect(self.delete_custom)
        tools.addWidget(add_btn)
        tools.addWidget(edit_btn)
        tools.addWidget(delete_btn)
        tools.addStretch(1)
        root.addLayout(tools)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = Card("方法")
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._preview)
        if self.allow_insert:
            self.list_widget.itemDoubleClicked.connect(lambda _: self._insert())
        left.add(self.list_widget, 1)
        splitter.addWidget(left)
        right = Card("片段预览")
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("选择左侧方法查看说明")
        self.preview_highlighter = TemplateHighlighter(self.preview.document(), self)
        right.add(self.preview, 1)
        self.desc_label = QLabel("")
        self.desc_label.setObjectName("Muted")
        self.desc_label.setWordWrap(True)
        right.add(self.desc_label)
        splitter.addWidget(right)
        splitter.setSizes([340, 700])
        root.addWidget(splitter, 1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("Tiny")
        root.addWidget(self.count_label)

    def _custom_items(self) -> list[dict[str, Any]]:
        items = []
        for method in self.store.methods:
            items.append({
                "category": method.category or "自定义",
                "name": method.name,
                "snippet": method.snippet or f"${{{method.name}()}}",
                "desc": method.description or "自定义 Python 方法",
                "custom": True,
                "method_id": method.id,
            })
        return items

    def _filtered(self) -> list[dict[str, Any]]:
        needle = self.search_edit.text().strip().lower()
        category = self.category_combo.currentData() if hasattr(self, "category_combo") else ""
        source = self.items
        if category:
            source = [item for item in source if item["category"] == category]
        if not needle:
            return source
        return [
            item for item in source
            if needle in item["name"].lower() or needle in item["category"].lower()
            or needle in item["desc"].lower() or needle in item["snippet"].lower()
        ]

    def refresh(self) -> None:
        current = self.list_widget.currentRow() if hasattr(self, "list_widget") else 0
        self.items = list(METHODS) + self._custom_items()
        categories: list[str] = []
        counts: dict[str, int] = {}
        for item in self.items:
            category = item["category"]
            if category not in counts:
                categories.append(category)
                counts[category] = 0
            counts[category] += 1
        selected_category = self.category_combo.currentData() if hasattr(self, "category_combo") else ""
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("全部分类", "")
        for category in categories:
            self.category_combo.addItem(f"{category} ({counts[category]})", category)
        selected_index = self.category_combo.findData(selected_category)
        self.category_combo.setCurrentIndex(max(0, selected_index))
        self.category_combo.blockSignals(False)
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for item in self._filtered():
            prefix = "[自定义] " if item.get("custom") else ""
            entry = QListWidgetItem(f"[{item['category']}]  {prefix}{item['name']}")
            entry.setData(Qt.ItemDataRole.UserRole, item)
            self.list_widget.addItem(entry)
        self.list_widget.blockSignals(False)
        self.count_label.setText(f"{self.list_widget.count()} 个方法（自定义 {len(self.store.methods)}）")
        if self.store.errors:
            self.count_label.setToolTip("\n".join(self.store.errors.values()))
        if self.list_widget.count():
            self.list_widget.setCurrentRow(min(max(0, current), self.list_widget.count() - 1))

    def _current(self) -> dict[str, Any] | None:
        item = self.list_widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _preview(self, row: int) -> None:
        item = self._current()
        if item is None:
            self.preview.clear()
            self.desc_label.setText("")
            return
        self.preview.setPlainText(item["snippet"])
        self.desc_label.setText(item["desc"])

    def _insert(self) -> None:
        if not self.allow_insert:
            return
        item = self._current()
        if item is None:
            return
        self.insert_requested.emit(item["snippet"])

    def _copy(self) -> None:
        item = self._current()
        if item is None:
            return
        QApplication.clipboard().setText(item["snippet"])
        self.count_label.setText("已复制到剪贴板")

    def open_new_custom(self) -> None:
        dialog = CustomMethodDialog(self.store, parent=self)
        if dialog.exec() and dialog.result_method is not None:
            self.refresh()
            self.count_label.setText(f"已新增自定义方法 {dialog.result_method.name}")
            self._select_name(dialog.result_method.name)

    def open_edit_custom(self) -> None:
        item = self._current()
        if item is None or not item.get("custom"):
            QMessageBox.information(self, "提示", "请选择一个自定义方法（内置方法不可编辑）。")
            return
        method = self.store.get(str(item["method_id"]))
        if method is None:
            return
        dialog = CustomMethodDialog(self.store, method=method, parent=self)
        if dialog.exec() and dialog.result_method is not None:
            self.refresh()
            self.count_label.setText(f"已保存自定义方法 {dialog.result_method.name}")
            self._select_name(dialog.result_method.name)

    def delete_custom(self) -> None:
        item = self._current()
        if item is None or not item.get("custom"):
            QMessageBox.information(self, "提示", "请选择一个自定义方法。")
            return
        method = self.store.get(str(item["method_id"]))
        if method is None:
            return
        answer = QMessageBox.question(
            self, "删除自定义方法",
            f"确定删除自定义方法 {method.name}？使用到它的配置将无法再解析该表达式。"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.store.delete(method.id)
        self.refresh()
        self.count_label.setText(f"已删除自定义方法 {method.name}")

    def _select_name(self, name: str) -> None:
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row).data(Qt.ItemDataRole.UserRole)
            if item and item.get("name") == name:
                self.list_widget.setCurrentRow(row)
                break
