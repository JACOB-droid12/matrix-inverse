"""Typed, validated preferences stored only in local QSettings."""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any

from PySide6.QtCore import QObject, QRect, QSettings, Signal

from core.workspace_layout import (
    WorkspaceLayouts,
    decode_workspace_layout,
    encode_workspace_layout,
)
from styles.theme import DEFAULT_THEME, normalize_theme


@dataclass(frozen=True)
class Preferences:
    theme: str = DEFAULT_THEME
    table_mode: bool = False
    reduced_motion: bool = False
    sound_enabled: bool = True
    volume: float = 0.7
    playback_speed: str = "normal"
    reading_pause: str = "standard"
    display_precision: int = 10
    math_zoom: float = 1.0
    geometry: QRect | None = None
    panel_layout: WorkspaceLayouts | None = None

    def __post_init__(self) -> None:
        _validate_preferences(self)


_ENUMS = {
    "theme": {"light", "dark"},
    "playback_speed": {"slow", "normal", "fast"},
    "reading_pause": {"brief", "standard", "generous"},
}
_BOOLEANS = {"table_mode", "reduced_motion", "sound_enabled"}
_CATEGORIES = {
    "appearance": ("theme", "table_mode", "display_precision", "math_zoom"),
    "motion": ("reduced_motion", "playback_speed", "reading_pause"),
    "sound": ("sound_enabled", "volume"),
    "window": ("geometry", "panel_layout"),
}


def _validate_preferences(value: Preferences) -> None:
    for name, choices in _ENUMS.items():
        if getattr(value, name) not in choices:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} is not supported.")
    for name in _BOOLEANS:
        if type(getattr(value, name)) is not bool:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} must be true or false.")
    if isinstance(value.volume, bool) or not isinstance(value.volume, (int, float)):
        raise ValueError("Volume must be numeric.")
    if not math.isfinite(value.volume) or not 0.0 <= value.volume <= 1.0:
        raise ValueError("Volume must be between 0 and 1.")
    if (
        not isinstance(value.display_precision, int)
        or isinstance(value.display_precision, bool)
        or not 1 <= value.display_precision <= 15
    ):
        raise ValueError("Display precision must be between 1 and 15 digits.")
    if isinstance(value.math_zoom, bool) or not isinstance(value.math_zoom, (int, float)):
        raise ValueError("Math zoom must be numeric.")
    if not math.isfinite(value.math_zoom) or not 0.75 <= value.math_zoom <= 2.0:
        raise ValueError("Math zoom must be between 0.75 and 2.0.")
    if value.geometry is not None and not isinstance(value.geometry, QRect):
        raise ValueError("Window geometry must be a QRect or None.")
    if value.panel_layout is not None:
        if type(value.panel_layout) is not WorkspaceLayouts:
            raise ValueError("Panel layout must be a WorkspaceLayouts value or None.")
        try:
            encode_workspace_layout(value.panel_layout)
        except (TypeError, ValueError) as error:
            raise ValueError("Panel layout must contain registered workspace layouts.") from error


class PreferencesStore(QObject):
    """Own all QSettings access and announce complete, validated snapshots."""

    preferences_changed = Signal(object)

    def __init__(self, settings: QSettings | None = None, parent=None):
        super().__init__(parent)
        self.settings = settings or QSettings("GaussianVisualSolver", "GaussianVisualSolver")
        self.preferences = self.load()

    def load(self) -> Preferences:
        defaults = Preferences()
        values: dict[str, Any] = {}
        legacy_keys = {"theme": "theme", "table_mode": "tableMode", "reduced_motion": "reducedMotion"}
        for field in (
            "theme", "table_mode", "reduced_motion", "sound_enabled", "volume",
            "playback_speed", "reading_pause", "display_precision", "math_zoom", "geometry",
            "panel_layout",
        ):
            key = legacy_keys.get(field, _setting_key(field))
            raw = self.settings.value(key, None)
            if raw is None:
                values[field] = getattr(defaults, field)
                continue
            try:
                values[field] = _coerce_setting(field, raw)
            except (TypeError, ValueError, OverflowError):
                values[field] = getattr(defaults, field)
        return Preferences(**values)

    def update(self, **changes) -> Preferences:
        allowed = set(Preferences.__dataclass_fields__)
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"Unknown preference: {sorted(unknown)[0]}.")
        normalized = dict(changes)
        if "theme" in normalized:
            normalized["theme"] = str(normalized["theme"]).strip().lower()
        for field in ("playback_speed", "reading_pause"):
            if field in normalized:
                normalized[field] = str(normalized[field]).strip().lower()
        for field in ("volume", "math_zoom"):
            if field in normalized:
                if isinstance(normalized[field], bool):
                    raise ValueError(f"{field.replace('_', ' ').capitalize()} must be numeric.")
                normalized[field] = float(normalized[field])
        if "display_precision" in normalized:
            raw = normalized["display_precision"]
            if isinstance(raw, bool):
                raise ValueError("Display precision must be a whole number.")
            try:
                parsed = int(raw)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("Display precision must be a whole number.") from error
            if str(raw).strip() not in {str(parsed), f"{parsed}.0"}:
                raise ValueError("Display precision must be a whole number.")
            normalized["display_precision"] = parsed
        next_value = replace(self.preferences, **normalized)
        if next_value == self.preferences:
            return self.preferences
        for field, value in normalized.items():
            key = _setting_key(field)
            if field == "panel_layout" and value is None:
                self.settings.remove(key)
            else:
                self.settings.setValue(key, _encode_setting(field, value))
        self.settings.sync()
        self.preferences = next_value
        self.preferences_changed.emit(next_value)
        return next_value

    def apply_ephemeral(self, **changes) -> Preferences:
        """Apply a transient UI override without writing it to local settings."""
        next_value = replace(self.preferences, **changes)
        if next_value != self.preferences:
            self.preferences = next_value
            self.preferences_changed.emit(next_value)
        return self.preferences

    def save(self, preferences: Preferences) -> Preferences:
        if not isinstance(preferences, Preferences):
            raise TypeError("Expected a Preferences value.")
        changes = {
            name: getattr(preferences, name)
            for name in Preferences.__dataclass_fields__
            if getattr(preferences, name) != getattr(self.preferences, name)
        }
        return self.update(**changes)

    def reset_category(self, category: str) -> Preferences:
        if category not in _CATEGORIES:
            raise ValueError(f"Unknown preference category: {category}.")
        defaults = Preferences()
        return self.update(**{field: getattr(defaults, field) for field in _CATEGORIES[category]})

    @staticmethod
    def clamp_geometry(rect: QRect, available_screens: list[QRect]) -> QRect:
        """Keep a saved window visible on at least one currently attached screen."""
        if not available_screens:
            return QRect(80, 80, 1280, 820)
        screens = [screen for screen in available_screens if isinstance(screen, QRect) and screen.isValid()]
        if not screens:
            return QRect(80, 80, 1280, 820)
        valid_rect = isinstance(rect, QRect) and rect.isValid()
        area = max(
            screens,
            key=lambda screen: screen.intersected(rect).width() * screen.intersected(rect).height()
            if valid_rect else 0,
        )
        if not valid_rect:
            rect = QRect(area.x() + 80, area.y() + 80, 1280, 820)
        width = min(max(rect.width(), 800), area.width())
        height = min(max(rect.height(), 580), area.height())
        x = min(max(rect.x(), area.left()), area.right() - width + 1)
        y = min(max(rect.y(), area.top()), area.bottom() - height + 1)
        return QRect(x, y, width, height)


def _setting_key(field: str) -> str:
    return {
        "table_mode": "tableMode",
        "reduced_motion": "reducedMotion",
        "sound_enabled": "soundEnabled",
        "playback_speed": "playbackSpeed",
        "reading_pause": "readingPause",
        "display_precision": "displayPrecision",
        "math_zoom": "mathZoom",
        "geometry": "windowGeometry",
        "panel_layout": "panelLayout",
    }.get(field, field)


def _coerce_setting(field: str, value: object):
    if field == "panel_layout":
        return decode_workspace_layout(value).value
    if field == "theme":
        return str(normalize_theme(str(value)))
    if field in {"playback_speed", "reading_pause"}:
        result = str(value).strip().lower()
        if result not in _ENUMS[field]:
            raise ValueError("Unsupported enum")
        return result
    if field in _BOOLEANS:
        if type(value) is bool:
            return value
        normalized = str(value).strip().lower()
        if normalized in {"true", "1"}:
            return True
        if normalized in {"false", "0"}:
            return False
        raise ValueError("Invalid boolean")
    if field in {"volume", "math_zoom"}:
        if isinstance(value, bool):
            raise ValueError("Invalid number")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Invalid number")
        if field == "volume" and not 0.0 <= number <= 1.0:
            raise ValueError("Out of bounds")
        if field == "math_zoom" and not 0.75 <= number <= 2.0:
            raise ValueError("Out of bounds")
        return number
    if field == "display_precision":
        if isinstance(value, bool):
            raise ValueError("Invalid precision")
        number = int(value)
        if str(value).strip() not in {str(number), f"{number}.0"} or not 1 <= number <= 15:
            raise ValueError("Invalid precision")
        return number
    if field == "geometry":
        if isinstance(value, QRect):
            rect = QRect(value)
            if not rect.isValid() or rect.width() > 10000 or rect.height() > 10000:
                raise ValueError("Invalid geometry")
            return rect
        numbers = [int(item) for item in value]
        if len(numbers) != 4:
            raise ValueError("Invalid geometry")
        rect = QRect(*numbers)
        if not rect.isValid() or rect.width() > 10000 or rect.height() > 10000:
            raise ValueError("Invalid geometry")
        return rect
    return value


def _encode_setting(field: str, value):
    if field == "panel_layout":
        return encode_workspace_layout(value)
    return [value.x(), value.y(), value.width(), value.height()] if field == "geometry" and value else value


__all__ = ["Preferences", "PreferencesStore"]
