# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file build for ScanAccountTool.

Run from the project root with:
    .venv\\Scripts\\python.exe -m PyInstaller --noconfirm --clean ScanAccountTool.spec

Output: dist/ScanAccountTool.exe
"""

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

for package in ("curl_cffi", "Crypto"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# 首次启动会把这些配置复制到 exe 同级 configs/（见 obpy/paths.py）
datas += [
    ("configs/example_json_api.yaml", "configs"),
    ("combos", "combos"),
    ("proxies", "proxies"),
    ("assets/icon.ico", "assets"),
]

a = Analysis(
    ["run_gui.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineCore"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ScanAccountTool",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icon.ico",
)
