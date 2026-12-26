#!/usr/bin/env python3
"""概率实验室启动入口。

用法：
    python3 server.py --port 8765
    python3 -m probability_lab --port 8765
    ./bin/start.sh

真正的服务实现位于 ``probability_lab/server.py``。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probability_lab.server import main  # noqa: E402

if __name__ == "__main__":
    main()