"""Validation of settings documents against the official Claude Code settings schema."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator
from jsonschema.protocols import Validator


def load_validator(path: Path | None) -> Validator:
    """Build the settings validator. Without a schema file, every document is valid."""
    schema = json.loads(path.read_text(encoding="utf-8")) if path else {}
    return Draft7Validator(schema)


def schema_errors(validator: Validator, settings: Mapping[str, Any]) -> list[str]:
    """Human-readable validation errors; empty when the settings are valid."""
    return sorted(
        f"{'.'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
        for error in validator.iter_errors(settings)
    )
