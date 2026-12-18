# -*- coding: utf-8 -*-
"""
兼容壳：verify_startup.py 已正名为 smoke.py（冒烟测试）。

保留这个文件是为了旧命令、旧文档里的 `verify_startup.py` 调用不失效。
新代码请用 `_dev/smoke.py`。
"""

import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    runpy.run_path(os.path.join(HERE, "smoke.py"), run_name="__main__")
except SystemExit as exc:
    # smoke.py 结尾是 raise SystemExit(main())，把退出码原样透传
    code = exc.code
    raise SystemExit(0 if code is None else code)
