"""Development launcher.

Run with::

    python main.py

In production the container starts uvicorn directly (see ``Dockerfile``).
"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "app.main:app",
        host=os.environ.get("EVM_HOST", "0.0.0.0"),
        port=int(os.environ.get("EVM_PORT", "8000")),
        reload=os.environ.get("EVM_RELOAD", "0") == "1",
        log_level=os.environ.get("EVM_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()
