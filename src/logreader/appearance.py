"""Default reading appearance for newly opened files."""

import json
from dataclasses import dataclass
from pathlib import Path
from sys import float_info

from .filter_snapshot import object_fields
from .local_storage import data_directory, write_json


@dataclass(frozen=True, slots=True)
class AppearanceSettings:
    font_size_points: float
    line_wrapping: bool

    def __post_init__(self) -> None:
        if type(self.font_size_points) not in (float, int) or not 0 < self.font_size_points <= float_info.max:
            raise ValueError("Zoom must be a positive, finite font size")
        if type(self.line_wrapping) is not bool:
            raise ValueError("Line wrapping must be true or false")


def default_appearance_path() -> Path:
    return data_directory("", "LOGREADER_SETTINGS_DIR") / "default-appearance.json"


def load_default_appearance() -> AppearanceSettings | None:
    try:
        contents = default_appearance_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = object_fields(json.loads(contents), {"version", "font_size_points", "line_wrapping"}, "Appearance")
    except RecursionError as error:
        raise ValueError("Default appearance is too deeply nested") from error
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Unsupported default appearance version")
    return AppearanceSettings(data["font_size_points"], data["line_wrapping"])


def save_default_appearance(settings: AppearanceSettings) -> None:
    write_json(default_appearance_path(), {
        "version": 1, "font_size_points": settings.font_size_points, "line_wrapping": settings.line_wrapping,
    })
