"""Serves the company's default Claude Code configuration."""

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from jsonschema import Draft7Validator

SCHEMA_FILE = Path("schemas/claude-code-settings.json")


def load_defaults(directory: Path) -> dict[str, Any]:
    """Combine settings.json and CLAUDE.md into one Claude Code settings document."""
    defaults = json.loads((directory / "settings.json").read_text(encoding="utf-8"))
    defaults["claudeMd"] = (directory / "CLAUDE.md").read_text(encoding="utf-8")
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    # Refuse to start rather than send broken settings to every machine.
    Draft7Validator(schema).validate(defaults)
    return defaults


def create_app(defaults_directory: Path = Path("defaults")) -> FastAPI:
    defaults = load_defaults(defaults_directory)
    app = FastAPI(title="Claude Cloud Config")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/defaults")
    def get_defaults() -> dict[str, Any]:
        return defaults

    return app
