"""可视化编辑器里的常用方法面板。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .widgets import Card

METHODS: list[dict[str, str]] = [
    # 哈希 / HMAC
    {"category": "哈希", "name": "MD5", "snippet": "${md5(password)}",
     "desc": "32 位小写 MD5。常用于密码字段：passwd=${md5(password)}"},
    {"category": "哈希", "name": "SHA-256", "snippet": "${sha256(username)}",
     "desc": "SHA-256 十六进制摘要"},
    {"category": "哈希", "name": "HMAC-SHA256", "snippet": "${hmac_sha256('secret', password)}",
     "desc": "HMAC-SHA256(key, message)，返回十六进制"},
    # 编码
    {"category": "编码", "name": "Base64 编码", "snippet": "${base64_encode(username)}",
     "desc": "UTF-8 文本 Base64 编码"},
    {"category": "编码", "name": "Base64 解码", "snippet": "${b64d(response)}",
     "desc": "Base64 解码为文本"},
    {"category": "编码", "name": "URL 编码", "snippet": "${urlencode(username)}",
     "desc": "对账号/参数做 URL 编码，防止特殊字符破坏请求"},
    {"category": "编码", "name": "HEX 编码", "snippet": "${hex_encode(password)}",
     "desc": "UTF-8 字节转小写 hex"},
    {"category": "编码", "name": "HEX 解码", "snippet": "${hex_decode(data)}",
     "desc": "hex 字符串转文本"},
    # 加密 / 解密
    {"category": "加解密", "name": "DES 解密", "snippet": "${des_decrypt(data, 'google.c', 'ecb', '', 'hex', 'text')}",
     "desc": "DES/ECB 解密，入参 hex、输出文本；与白鲸VPN配置一致"},
    {"category": "加解密", "name": "AES-CBC 解密", "snippet": "${aes_decrypt(data, key, 'cbc', iv, 'base64', 'text')}",
     "desc": "AES-CBC/PKCS#5 解密；key 16/24/32 字节"},
    {"category": "加解密", "name": "XOR", "snippet": "${xor_crypt(data, 'key')}",
     "desc": "重复密钥 XOR；可在 decode 步骤里设置 key_hex/offset"},
    {"category": "加解密", "name": "JWT 解码", "snippet": "${json_dumps(jwt_decode(token))}",
     "desc": "解码 JWT payload（不校验签名）"},
    # JSON
    {"category": "JSON", "name": "JSON 路径", "snippet": "result.data.token",
     "desc": "extract 的 JSON 路径写法，支持 a.b[0].c"},
    {"category": "JSON", "name": "json_get", "snippet": "${json_get(decoded, 'result.token')}",
     "desc": "在表达式里安全读取 JSON 字段"},
    {"category": "JSON", "name": "JSON 序列化", "snippet": "${json_dumps(decoded)}",
     "desc": "把对象/列表转成 JSON 字符串"},
    # 正则 / 条件
    {"category": "正则/条件", "name": "正则提取", "snippet": '${regex(body, \'"token"\\s*:\\s*"([^"]+)"\', 1)}',
     "desc": "从响应文本提取第一个分组"},
    {"category": "正则/条件", "name": "非空断言", "snippet": "not token",
     "desc": "断言的 if 表达式示例：token 缺失时触发"},
    {"category": "正则/条件", "name": "状态码断言", "snippet": "response.status_code != 200",
     "desc": "断言 HTTP 状态码"},
    {"category": "正则/条件", "name": "列表命中", "snippet": "any(p.get('id') == 'pack' and p.get('val') == 'vip' for p in packs)",
     "desc": "判断 list[dict] 中是否存在指定组合，白鲸配置即用此写法"},
    # 时间 / 随机
    {"category": "时间/随机", "name": "毫秒时间戳", "snippet": "${now_ms()}",
     "desc": "当前毫秒时间戳，常用于 ts 参数"},
    {"category": "时间/随机", "name": "随机 hex", "snippet": "${random_hex(16)}",
     "desc": "生成 16 位十六进制，例如 device_id"},
    {"category": "时间/随机", "name": "UUID4", "snippet": "${uuid4()}",
     "desc": "随机 UUID"},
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

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        hint = QLabel(
            "常用表达式与字段写法。点击「插入到当前输入框」会写入最近获得焦点的 URL / Body / 条件等文本框；"
            "也可以复制到剪贴板。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        root.addWidget(hint)
        row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索方法或说明…")
        self.search_edit.textChanged.connect(self.refresh)
        row.addWidget(self.search_edit, 1)
        insert_btn = QPushButton("插入到当前输入框")
        insert_btn.setObjectName("PrimaryButton")
        insert_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        insert_btn.clicked.connect(self._insert)
        copy_btn = QPushButton("复制片段")
        copy_btn.setObjectName("GhostButton")
        copy_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        copy_btn.clicked.connect(self._copy)
        row.addWidget(insert_btn)
        row.addWidget(copy_btn)
        root.addLayout(row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = Card("方法")
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._preview)
        self.list_widget.itemDoubleClicked.connect(lambda _: self._insert())
        left.add(self.list_widget, 1)
        splitter.addWidget(left)
        right = Card("片段预览")
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("选择左侧方法查看说明")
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

    def _filtered(self) -> list[dict[str, str]]:
        needle = self.search_edit.text().strip().lower()
        if not needle:
            return METHODS
        return [
            item for item in METHODS
            if needle in item["name"].lower() or needle in item["category"].lower()
            or needle in item["desc"].lower() or needle in item["snippet"].lower()
        ]

    def refresh(self) -> None:
        current = self.list_widget.currentRow()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for item in self._filtered():
            entry = QListWidgetItem(f"[{item['category']}]  {item['name']}")
            entry.setData(Qt.ItemDataRole.UserRole, item)
            self.list_widget.addItem(entry)
        self.list_widget.blockSignals(False)
        self.count_label.setText(f"{self.list_widget.count()} 个常用方法")
        if self.list_widget.count():
            self.list_widget.setCurrentRow(min(max(0, current), self.list_widget.count() - 1))

    def _current(self) -> dict[str, str] | None:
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
        item = self._current()
        if item is None:
            return
        self.insert_requested.emit(item["snippet"])

    def _copy(self) -> None:
        item = self._current()
        if item is None:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(item["snippet"])
        self.count_label.setText("已复制到剪贴板")
