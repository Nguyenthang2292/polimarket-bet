from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Load .env into os.environ BEFORE any AWS / boto3 client is imported.
# boto3 reads credentials directly from os.environ, NOT from pydantic-settings.
# Using python-dotenv here ensures both systems share the same values.
# ---------------------------------------------------------------------------
from dotenv import load_dotenv

_env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=_env_path, override=False)

from src.gui.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()

