"""Validated, atomic JSON configuration storage for the MediCare application."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "data" / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
AUDIT_FILE = CONFIG_DIR / "settings_audit.json"
NOTIFICATION_STATE_FILE = CONFIG_DIR / "notification_state.json"
_lock = threading.RLock()

DEFAULT_SETTINGS: dict[str, Any] = {
    "general": {
        "hospitalName": "MediCare Hospital",
        "logoDataUrl": "",
        "address": "",
        "email": "",
        "contactNumber": "",
        "timeZone": "Asia/Kolkata",
        "language": "English",
        "dateFormat": "DD/MM/YYYY",
    },
    "appearance": {
        "theme": "system",
        "accentColor": "#147d79",
        "fontSize": "medium",
    },
    "appointments": {
        "slotDurationMinutes": 30,
        "tokenReset": "daily",
        "tokenScope": "doctor",
        "tokenStartNumber": 1,
        "bookingLimitDays": 90,
        "cancellationCutoffHours": 2,
    },
    "laboratory": {
        "reportHeader": "LABORATORY REPORT",
        "reportFooter": "This report presents laboratory data only and does not provide a diagnosis or treatment recommendation.",
        "requireVerification": True,
    },
    "ai": {
        "ollamaModel": "llama3.2:3b",
        "retrievalChunkCount": 3,
        "distanceThreshold": 0.65,
    },
    "notifications": {
        "appointmentReminders": True,
        "pendingLabTests": True,
        "labReportAvailability": True,
        "staffDutyAlerts": True,
        "attendanceAlerts": True,
    },
}


def _merge(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _validate_shape(settings: Any) -> dict[str, Any]:
    if not isinstance(settings, dict):
        raise ValueError("Settings must be a JSON object.")
    merged = _merge(DEFAULT_SETTINGS, settings)
    for group, fields in DEFAULT_SETTINGS.items():
        if not isinstance(merged.get(group), dict):
            raise ValueError(f"{group} settings must be an object.")
        unknown = set(merged[group]) - set(fields)
        if unknown:
            raise ValueError(f"Unsupported {group} setting: {sorted(unknown)[0]}.")

    general = merged["general"]
    for key, maximum in (("hospitalName", 120), ("address", 500), ("email", 254), ("contactNumber", 40), ("language", 40)):
        value = str(general.get(key, "")).strip()
        if len(value) > maximum:
            raise ValueError(f"{key} must be at most {maximum} characters.")
        general[key] = value
    if not general["hospitalName"]:
        raise ValueError("Hospital name is required.")
    email = general["email"]
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        raise ValueError("Enter a valid hospital email address.")
    logo = str(general.get("logoDataUrl") or "")
    if len(logo) > 700_000 or (logo and not logo.startswith(("data:image/png;base64,", "data:image/jpeg;base64,"))):
        raise ValueError("Logo must be a PNG or JPEG data URL smaller than 512 KB.")
    if general.get("timeZone") not in {"Asia/Kolkata", "UTC", "Asia/Dubai", "Europe/London", "America/New_York", "America/Los_Angeles", "Asia/Singapore"}:
        raise ValueError("Select a supported time zone.")
    if general.get("dateFormat") not in {"DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"}:
        raise ValueError("Select a supported date format.")

    appearance = merged["appearance"]
    if appearance.get("theme") not in {"light", "dark", "system"}:
        raise ValueError("Theme must be light, dark, or system.")
    if appearance.get("fontSize") not in {"small", "medium", "large"}:
        raise ValueError("Font size must be small, medium, or large.")
    color = str(appearance.get("accentColor") or "")
    if len(color) != 7 or not color.startswith("#") or any(char not in "0123456789abcdefABCDEF" for char in color[1:]):
        raise ValueError("Accent colour must be a six-digit hexadecimal colour.")

    appointments = merged["appointments"]
    if appointments.get("slotDurationMinutes") not in {15, 20, 30, 45, 60}:
        raise ValueError("Appointment slot duration must be 15, 20, 30, 45, or 60 minutes.")
    if appointments.get("tokenReset") not in {"daily", "never"}:
        raise ValueError("Token reset must be daily or never.")
    if appointments.get("tokenScope") not in {"doctor", "hospital"}:
        raise ValueError("Token scope must be doctor or hospital.")
    if not isinstance(appointments.get("tokenStartNumber"), int) or not 1 <= appointments["tokenStartNumber"] <= 9999:
        raise ValueError("Token start number must be between 1 and 9999.")
    if not isinstance(appointments.get("bookingLimitDays"), int) or not 1 <= appointments["bookingLimitDays"] <= 365:
        raise ValueError("Booking limit must be between 1 and 365 days.")
    if not isinstance(appointments.get("cancellationCutoffHours"), int) or not 0 <= appointments["cancellationCutoffHours"] <= 168:
        raise ValueError("Cancellation cutoff must be between 0 and 168 hours.")

    laboratory = merged["laboratory"]
    for key, maximum in (("reportHeader", 300), ("reportFooter", 2000)):
        laboratory[key] = str(laboratory.get(key) or "").strip()
        if len(laboratory[key]) > maximum:
            raise ValueError(f"{key} must be at most {maximum} characters.")
    if not isinstance(laboratory.get("requireVerification"), bool):
        raise ValueError("Require verification must be true or false.")

    ai = merged["ai"]
    model = str(ai.get("ollamaModel") or "").strip()
    if not model or len(model) > 120 or any(char in model for char in "\r\n"):
        raise ValueError("Enter a valid local Ollama model name.")
    ai["ollamaModel"] = model
    if not isinstance(ai.get("retrievalChunkCount"), int) or not 1 <= ai["retrievalChunkCount"] <= 10:
        raise ValueError("Retrieval chunk count must be between 1 and 10.")
    if not isinstance(ai.get("distanceThreshold"), (int, float)) or not 0 <= ai["distanceThreshold"] <= 2:
        raise ValueError("Distance threshold must be between 0 and 2.")
    ai["distanceThreshold"] = float(ai["distanceThreshold"])

    if any(not isinstance(value, bool) for value in merged["notifications"].values()):
        raise ValueError("Notification preferences must be true or false.")
    return merged


def _atomic_json_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def initialize_settings() -> dict[str, Any]:
    with _lock:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if not SETTINGS_FILE.exists():
            _atomic_json_write(SETTINGS_FILE, DEFAULT_SETTINGS)
        try:
            loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            validated = _validate_shape(loaded)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            # Startup must leave a usable validated configuration in place.
            _atomic_json_write(SETTINGS_FILE, DEFAULT_SETTINGS)
            return copy.deepcopy(DEFAULT_SETTINGS)
        if loaded != validated:
            _atomic_json_write(SETTINGS_FILE, validated)
        return validated


def get_settings() -> dict[str, Any]:
    with _lock:
        if not SETTINGS_FILE.exists():
            return initialize_settings()
        loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return _validate_shape(loaded)


def hospital_now() -> datetime:
    try:
        time_zone = get_settings()["general"]["timeZone"]
        return datetime.now(ZoneInfo(time_zone)).replace(tzinfo=None)
    except (OSError, ValueError, KeyError):
        return datetime.now()


def hospital_today():
    return hospital_now().date()


def save_settings(update: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        current = get_settings()
        candidate = _validate_shape(_merge(current, update))
        _atomic_json_write(SETTINGS_FILE, candidate)
        changed_groups = [key for key in DEFAULT_SETTINGS if current.get(key) != candidate.get(key)]
        if changed_groups:
            audit = []
            if AUDIT_FILE.exists():
                try:
                    audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    audit = []
            audit.append({"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                          "event": "settings_updated", "changed_categories": changed_groups,
                          "actor": "Local application session (authentication unavailable)"})
            _atomic_json_write(AUDIT_FILE, audit[-1000:])
        return candidate


def restore_defaults() -> dict[str, Any]:
    with _lock:
        old = get_settings()
        _atomic_json_write(SETTINGS_FILE, DEFAULT_SETTINGS)
        audit = []
        if AUDIT_FILE.exists():
            try:
                audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                audit = []
        audit.append({"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                      "event": "settings_restored_to_defaults",
                      "changed_categories": [key for key in DEFAULT_SETTINGS if old.get(key) != DEFAULT_SETTINGS[key]],
                      "actor": "Local application session (authentication unavailable)"})
        _atomic_json_write(AUDIT_FILE, audit[-1000:])
        return copy.deepcopy(DEFAULT_SETTINGS)


def record_audit_event(category: str, record_id: str, event: str) -> None:
    """Append a limited audit trace without logging patient/staff field values."""
    with _lock:
        audit = []
        if AUDIT_FILE.exists():
            try:
                audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                audit = []
        audit.append({"timestamp": hospital_now().isoformat(timespec="seconds"),
                      "event": str(event)[:80], "category": str(category)[:80],
                      "record_id": str(record_id)[:120],
                      "actor": "Local application session (authentication unavailable)"})
        _atomic_json_write(AUDIT_FILE, audit[-1000:])


def get_notification_state() -> set[str]:
    with _lock:
        try:
            data = json.loads(NOTIFICATION_STATE_FILE.read_text(encoding="utf-8"))
            return set(str(value) for value in data.get("read", []))
        except (OSError, json.JSONDecodeError, AttributeError):
            return set()


def mark_notifications_read(notification_ids: list[str]) -> None:
    with _lock:
        read = get_notification_state()
        read.update(str(value) for value in notification_ids)
        _atomic_json_write(NOTIFICATION_STATE_FILE, {"read": sorted(read)[-2000:]})

