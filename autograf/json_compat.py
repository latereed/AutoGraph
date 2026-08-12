"""Parse JSON objects from strict and markdown-wrapped model responses."""

from __future__ import annotations

import json
from typing import Any


def parse_json_object(value: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if not isinstance(value, str):
        raise TypeError("model response must be a JSON string or object")

    text = value.strip().lstrip("\ufeff")
    if not text:
        raise ValueError("model returned an empty response instead of a JSON object")

    decoder = json.JSONDecoder()
    starts = [0, *(index for index, character in enumerate(text) if character == "{" and index > 0)]
    for start in starts:
        try:
            parsed, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    preview = " ".join(text[:160].splitlines())
    raise ValueError(f"model response contained no valid JSON object; response started with: {preview!r}")
