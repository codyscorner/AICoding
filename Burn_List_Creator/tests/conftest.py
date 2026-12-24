import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(scope="session")
def app():
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication
    from ui import theme
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a
