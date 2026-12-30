"""Shared pytest configuration."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# UI tests run headless. This must be set before PyQt6 creates a QApplication.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Never read a developer's real JarvisHUD config during tests.
os.environ.setdefault("JARVIS_HUD_ENV_FILE", str(ROOT / "tests" / ".no-such-env-file"))
