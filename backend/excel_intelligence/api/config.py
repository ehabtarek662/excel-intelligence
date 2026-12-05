import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


MAX_UPLOAD_MB = _int("EI_MAX_UPLOAD_MB", 50)
MAX_ROWS = _int("EI_MAX_ROWS", 1_000_000)
RETENTION_DAYS = _int("EI_RETENTION_DAYS", 0)  # 0 = keep until the user deletes
DATA_DIR = Path(os.environ.get("EI_DATA_DIR") or (Path.home() / ".excel-intelligence")).expanduser()
STATIC_DIR = os.environ.get("EI_STATIC_DIR", "")
PRIVACY_TEXT = (
    "Your files are processed on the machine that runs this server and stored in its data folder "
    f"({DATA_DIR}). Nothing is sent to any other service unless you configure an AI provider and, for non-local providers, "
    "explicitly allow it. Even then only column names and summary numbers are sent, never raw rows. You can delete any dataset at any time."
)
