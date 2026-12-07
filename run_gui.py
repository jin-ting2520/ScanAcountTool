#!/usr/bin/env python
"""源码目录直接启动 GUI，也是 PyInstaller 的入口脚本。

用法：
    python run_gui.py
    python run_gui.py --smoke-test
"""

import sys

from obpy.ui.app import run_gui

if __name__ == "__main__":
    raise SystemExit(run_gui("--smoke-test" in sys.argv))
