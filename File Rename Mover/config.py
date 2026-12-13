"""Configuration management for File Rename Mover application"""

from pathlib import Path
from typing import Dict, Any, Optional

from json_files import damaged_message, read_json_object, write_json_atomic


class ConfigManager:
    """Manages application configuration with JSON persistence"""

    DEFAULT_CONFIG = {
        "default_source_folder": "",
        "default_destination_folder": "",
        "last_extension": "",
        "last_rename_to": "",
        "sort_by": "name",
        "sort_order": "asc",
        "pattern_type": "numbering",
        "datetime_format": "YYYYMMDD",
        "include_counter": True,
        "folder_structure": "flat",
        "base_name_folder": False,
        "custom_pattern": "{counter}",
        "counter_start": 1,
        # Clean-up of the file's own name ({original} and Prefix): see name_cleanup.py
        "name_cleanup": {"find": "", "replace": "", "case": "as is", "spaces_to_underscores": False},
        # What to do when a pattern without a counter gives a name that is in use:
        # "number" adds _2, _3 ..., "skip" leaves the file, "stop" moves nothing
        "name_clash": "number",
        "verify_hash": False,
        "last_template": "",
        # The folders the form had when it was last used. The "default" folders
        # above are only changed in Settings, so they stay what the user chose.
        "last_source_folder": "",
        "last_destination_folder": ""
    }

    def __init__(self, config_path: Path):
        """
        Initialize the configuration manager

        Args:
            config_path: Path to the configuration file
        """
        self.config_path = config_path
        # Set when the settings file was damaged; the window tells the user
        self.load_warning: Optional[str] = None
        self._config = self._load()

    def _load(self) -> Dict[str, Any]:
        """Load configuration from file or create default"""
        config, kept_as, damaged = read_json_object(self.config_path)
        if config is not None:
            # Merge with defaults to ensure all keys exist
            return {**self.DEFAULT_CONFIG, **config}

        if damaged:
            self.load_warning = damaged_message(
                "settings", self.config_path, kept_as,
                "The app started with its default settings instead."
            )

        # Create default config file if it doesn't exist
        default_config = self.DEFAULT_CONFIG.copy()
        write_json_atomic(self.config_path, default_config)
        return default_config

    def save(self) -> bool:
        """
        Save current configuration to file

        Returns:
            True if successful, False otherwise
        """
        return write_json_atomic(self.config_path, self._config)

    def get(self, key: str, default: Any = None) -> Any:
        """
        Get a configuration value

        Args:
            key: Configuration key
            default: Default value if key doesn't exist

        Returns:
            Configuration value or default
        """
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """
        Set a configuration value

        Args:
            key: Configuration key
            value: Value to set
        """
        self._config[key] = value

    def update(self, updates: Dict[str, Any]) -> None:
        """
        Update multiple configuration values

        Args:
            updates: Dictionary of key-value pairs to update
        """
        self._config.update(updates)

    def get_all(self) -> Dict[str, Any]:
        """
        Get all configuration values

        Returns:
            Copy of all configuration data
        """
        return self._config.copy()
