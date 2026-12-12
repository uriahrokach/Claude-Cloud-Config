"""Validation of settings documents against the official Claude Code settings schema."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator


class SettingsValidator:
    def __init__(self, schema: Mapping[str, Any] | None) -> None:
        self._validator = Draft7Validator(schema) if schema is not None else None

    @classmethod
    def from_file(cls, path: Path | None) -> SettingsValidator:
        if path is None:
            return cls(schema=None)
        return cls(schema=json.loads(path.read_text(encoding="utf-8")))

    def errors(self, settings: Mapping[str, Any]) -> list[str]:
        """Human-readable validation errors; empty when valid or when no schema is loaded."""
        if self._validator is None:
            return []
        return sorted(
            f"{'.'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
            for error in self._validator.iter_errors(settings)
        )
