from __future__ import annotations

from pathlib import Path


def test_windows_launchers_use_crlf():
    root = Path(__file__).resolve().parents[1]
    for name, command in (("start_gui.bat", "-m obpy gui"),
                          ("obpy_cli.bat", "-m obpy"),
                          ("build_exe.bat", "PyInstaller")):
        data = (root / name).read_bytes()
        assert data, name
        assert b"\r\n" in data, f"{name} 必须使用 CRLF 换行，否则 cmd.exe 会拆行解析"
        assert data.count(b"\n") == data.count(b"\r\n"), f"{name} 含有 LF-only 行"
        assert command.encode("ascii") in data, name
