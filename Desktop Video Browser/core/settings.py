import json
import os
from typing import Optional

class AppSettings:
    def __init__(self):
        self.last_opened_folder: Optional[str] = None
        # String representation of window geometry (e.g. base64 encoded QByteArray)
        self.geometry: Optional[str] = None
        self.sort_mode: Optional[str] = None
        # Info pane (prompt / settings / properties of the selected video)
        self.info_visible: bool = True
        self.info_tab: int = 0
        # Pane widths (base64 encoded QSplitter state)
        self.splitter_state: Optional[str] = None

    @classmethod
    def load(cls, path: str) -> "AppSettings":
        settings = cls()
        if not os.path.exists(path):
            return settings

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                settings.last_opened_folder = data.get("last_opened_folder")
                settings.geometry = data.get("geometry")
                settings.sort_mode = data.get("sort_mode")
                settings.info_visible = bool(data.get("info_visible", True))
                settings.info_tab = int(data.get("info_tab", 0) or 0)
                settings.splitter_state = data.get("splitter_state")
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            # Gracefully handle missing or invalid file by returning defaults
            pass

        return settings

    def save(self, path: str) -> None:
        data = {
            "last_opened_folder": self.last_opened_folder,
            "geometry": self.geometry,
            "sort_mode": self.sort_mode,
            "info_visible": self.info_visible,
            "info_tab": self.info_tab,
            "splitter_state": self.splitter_state,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except OSError:
            # Handle cases where writing to the file fails (like permissions)
            pass
