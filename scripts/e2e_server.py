"""Serve the built app against a throwaway data directory for Playwright."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.main import create_app
from backend.providers import Providers


if __name__ == "__main__":
    with TemporaryDirectory(prefix="research-playwright-") as directory:
        uvicorn.run(create_app(directory, provider=Providers()), host="127.0.0.1", port=8766, log_level="warning")
