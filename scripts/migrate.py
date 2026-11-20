#!/usr/bin/env python3
"""Apply SQL migrations with psycopg or --transport neon-http."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lead_desk.migrate import main

if __name__ == "__main__":
    raise SystemExit(main())
