"""Local preferences for Speaking practice."""
from __future__ import annotations

from typing import Any

import db

DEFAULTS: dict[str, Any] = {
    "target_band": 7.0,
    "help_language": "zh",
    "asr_model": "small",
    "asr_model_path": "",
    "codex_model": "",
    "font_size": 16,
}

PUBLIC_TO_STORAGE = {
    "targetBand": "target_band",
    "helpLanguage": "help_language",
    "asrModel": "asr_model",
    "asrModelPath": "asr_model_path",
    "codexModel": "codex_model",
    "fontSize": "font_size",
}


def get_settings(conn) -> dict[str, Any]:
    stored = db.get_setting(conn, "speaking", {})
    stored = stored if isinstance(stored, dict) else {}
    values = {**DEFAULTS, **{key: stored[key] for key in DEFAULTS if key in stored}}
    return {
        "targetBand": values["target_band"],
        "helpLanguage": values["help_language"],
        "asrModel": values["asr_model"],
        "asrModelPath": values["asr_model_path"],
        "codexModel": values["codex_model"],
        "fontSize": values["font_size"],
    }


def update_settings(conn, payload: dict[str, Any]) -> dict[str, Any]:
    if not payload or set(payload) - set(PUBLIC_TO_STORAGE):
        raise ValueError("provide one or more supported Speaking settings")

    stored = db.get_setting(conn, "speaking", {})
    values = {**DEFAULTS, **(stored if isinstance(stored, dict) else {})}
    for public_key, value in payload.items():
        storage_key = PUBLIC_TO_STORAGE[public_key]
        if public_key == "targetBand":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("targetBand must be a number from 4.0 to 9.0 in half-point steps")
            numeric = float(value)
            if numeric < 4.0 or numeric > 9.0 or numeric * 2 != round(numeric * 2):
                raise ValueError("targetBand must be a number from 4.0 to 9.0 in half-point steps")
            value = numeric
        elif public_key == "helpLanguage":
            if not isinstance(value, str) or value not in {"zh", "en"}:
                raise ValueError("helpLanguage must be 'zh' or 'en'")
        elif public_key == "asrModel":
            if not isinstance(value, str) or value not in {"small", "medium"}:
                raise ValueError("asrModel must be 'small' or 'medium'")
        elif public_key in {"asrModelPath", "codexModel"}:
            maximum = 1000 if public_key == "asrModelPath" else 120
            if not isinstance(value, str) or len(value.strip()) > maximum:
                raise ValueError(f"{public_key} must be text of {maximum} characters or fewer")
            value = value.strip()
        elif public_key == "fontSize":
            if isinstance(value, bool) or not isinstance(value, int) or value < 12 or value > 24:
                raise ValueError("fontSize must be an integer from 12 to 24")
        values[storage_key] = value

    db.set_setting(conn, "speaking", values)
    return get_settings(conn)
