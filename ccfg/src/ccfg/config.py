"""Where the client finds its server and keeps its files.

The server URL comes from ``CCFG_SERVER_URL`` or a system-wide ``config.toml`` written by the
OS package (``/etc/ccfg/config.toml`` on Linux, ``C:\\ProgramData\\ccfg\\config.toml`` on Windows).
Claude Code runs the policy helper with its own environment, so the file is the reliable source.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from platformdirs import site_config_path, user_cache_path, user_data_path

APP_NAME = "ccfg"


class ConfigError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ClientConfig:
    server_url: str
    cache_dir: Path
    data_dir: Path

    @classmethod
    def load(cls) -> ClientConfig:
        server_url = os.environ.get("CCFG_SERVER_URL") or _server_url_from_file()
        if not server_url:
            raise ConfigError(
                f"no server configured: set CCFG_SERVER_URL or server_url in {system_config_file()}"
            )
        return cls(
            server_url=server_url.rstrip("/"),
            cache_dir=cache_dir(),
            data_dir=Path(os.environ.get("CCFG_DATA_DIR") or user_data_path(APP_NAME)),
        )


def cache_dir() -> Path:
    """Per-user cache. Needs no server configuration, so hooks can read it cheaply."""
    return Path(os.environ.get("CCFG_CACHE_DIR") or user_cache_path(APP_NAME))


def system_config_file() -> Path:
    override = os.environ.get("CCFG_CONFIG_FILE")
    if override:
        return Path(override)
    if os.name == "posix":
        # platformdirs follows XDG_CONFIG_DIRS (/etc/xdg); packages conventionally use /etc.
        return Path("/etc") / APP_NAME / "config.toml"
    return site_config_path(APP_NAME, appauthor=False) / "config.toml"


def _server_url_from_file() -> str | None:
    path = system_config_file()
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle).get("server_url")
    except FileNotFoundError:
        return None
