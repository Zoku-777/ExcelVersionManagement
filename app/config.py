"""Runtime configuration, read from environment variables with sane defaults."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
DATA_DIR = Path(os.environ.get("EVM_DATA_DIR", str(BASE_DIR / "data")))
PROJECT_FILES_DIR = DATA_DIR / "projects"
DB_PATH = Path(os.environ.get("EVM_DB_PATH", str(DATA_DIR / "app.db")))

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ.get(
    "EVM_SECRET_KEY", "dev-secret-key-please-change-me-before-production-42"
)
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("EVM_TOKEN_EXPIRE_MINUTES", "720"))

#: The built-in administrator account name is fixed (it cannot be renamed);
#: only the password may be reset.  Login is case-insensitive, so ``admin``
#: keeps working after the rename to ``Admin``.
DEFAULT_ADMIN_USERNAME = os.environ.get("EVM_ADMIN_USERNAME", "Admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("EVM_ADMIN_PASSWORD", "admin123")

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
MAX_UPLOAD_MB = int(os.environ.get("EVM_MAX_UPLOAD_MB", "50"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

# Maximum number of rows we are willing to parse out of a single worksheet.
MAX_SHEET_ROWS = int(os.environ.get("EVM_MAX_SHEET_ROWS", "200000"))
# Maximum number of detailed change records persisted per log entry.
MAX_LOG_DETAILS = int(os.environ.get("EVM_MAX_LOG_DETAILS", "200"))
# Row count above which the fast (index based) diff algorithm is used.
DIFF_SMART_LIMIT = int(os.environ.get("EVM_DIFF_SMART_LIMIT", "20000"))


def ensure_dirs() -> None:
    """Create the runtime directories if they do not exist yet."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROJECT_FILES_DIR.mkdir(parents=True, exist_ok=True)
