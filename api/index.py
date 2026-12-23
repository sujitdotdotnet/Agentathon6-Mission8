"""Vercel entrypoint: exposes the Starlette ASGI app from redteam_api.py.

vercel.json routes requests here while keeping the original path (/agent, /chat,
/judge, /health, and /api/* aliases) intact.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redteam_api import app  # noqa: E402,F401  (Vercel expects a top-level `app`)
