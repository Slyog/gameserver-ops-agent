from __future__ import annotations


PRESETS: dict[str, dict[str, int]] = {
    "mid_rate": {
        "XPMultiplier": 2,
        "HarvestAmountMultiplier": 3,
        "TamingSpeedMultiplier": 5,
    },
    "high_xp": {
        "XPMultiplier": 5,
    },
    "vanilla": {
        "XPMultiplier": 1,
        "HarvestAmountMultiplier": 1,
        "TamingSpeedMultiplier": 1,
    },
}


CONFIG_KEY_ORDER = [
    "XPMultiplier",
    "HarvestAmountMultiplier",
    "TamingSpeedMultiplier",
]


def merge_presets(preset_names: list[str]) -> dict[str, int]:
    values: dict[str, int] = {}
    for preset_name in preset_names:
        preset = PRESETS.get(preset_name)
        if preset is None:
            raise ValueError(f"unknown preset: {preset_name}")
        values.update(preset)
    return values


def format_game_user_settings(values: dict[str, int]) -> str:
    lines = [f"{key}={values[key]}" for key in CONFIG_KEY_ORDER if key in values]
    return "\n".join(lines) + "\n"
