"""Excel-backed appointment storage and schedule validation.

Patient and staff details remain in their existing workbooks. Appointment rows
store only those record IDs and resolve display names when records are read.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

import patient_store
import staff_store


EXCEL_FILE = (
    Path(__file__).resolve().parent
    / "data"
    / "appointment_records"
    / "hospital_appointments.xlsx"
)
SHEET_NAME = "Appointments"
HEADERS = (
    "Appointment_ID",
    "Patient_ID",
    "Doctor_ID",
    "Department",
    "Appointment_Date",
    "Appointment_Time",
    "Reason_For_Visit",
    "Status",
    "Token_Number",
    "Duty_Assignment_ID",
    "Created_At",
    "Updated_At",
    "Cancelled_By",
    "Cancellation_Reason",
    "Reschedule_Required",
    "Reschedule_Reason",
    "History_JSON",
    "Duration_Minutes",
)
LEGACY_HEADERS = HEADERS[:-1]
STATUSES = frozenset(
    {
        "Scheduled",
        "Checked In",
        "In Consultation",
        "Completed",
        "Cancelled",
        "No Show",
    }
)
APPOINTMENT_DURATION = timedelta(minutes=30)
APPOINTMENT_DURATION_MINUTES = 30


def _appointment_settings() -> dict[str, Any]:
    try:
        import settings_store
        return settings_store.get_settings()["appointments"]
    except (ImportError, OSError, ValueError, KeyError):
        return {"slotDurationMinutes": 30, "bookingLimitDays": 90,
                "cancellationCutoffHours": 0, "tokenReset": "daily",
                "tokenScope": "doctor", "tokenStartNumber": 1}


def _duration() -> timedelta:
    return timedelta(minutes=int(_appointment_settings().get("slotDurationMinutes", 30)))


def _duration_minutes() -> int:
    return int(_duration().total_seconds() // 60)


def _hospital_now() -> datetime:
    try:
        import settings_store
        return settings_store.hospital_now()
    except (ImportError, OSError, ValueError, KeyError):
        return datetime.now()


def _hospital_today() -> date:
    return _hospital_now().date()
_file_lock = threading.RLock()


def _clean_identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required.")
    return value.strip()


def _id_key(value: Any) -> str:
    return str(value or "").strip().casefold()


def _parse_date(value: Any, field: str = "Appointment_Date") -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must use YYYY-MM-DD format.") from error


def _parse_time(value: Any, field: str = "Appointment_Time") -> time:
    if isinstance(value, datetime):
        parsed = value.time()
    elif isinstance(value, time):
        parsed = value
    else:
        try:
            parsed = time.fromisoformat(str(value).strip())
        except (TypeError, ValueError) as error:
            raise ValueError(f"{field} must be a valid time.") from error
    if parsed.second or parsed.microsecond:
        raise ValueError(f"{field} must use whole-minute precision.")
    return parsed


def _serialize_value(value: Any, field: str) -> Any:
    if field == "Appointment_Date" and value is not None:
        return _parse_date(value).isoformat()
    if field == "Appointment_Time" and value is not None:
        return _parse_time(value).strftime("%H:%M")
    if field in {"Created_At", "Updated_At"} and isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if field == "Reschedule_Required":
        if isinstance(value, str):
            return value.strip().casefold() in {"true", "yes", "1"}
        return bool(value)
    return value


def _deserialize_history(value: Any) -> list[dict[str, Any]]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    try:
        history = json.loads(str(value))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Appointment history contains invalid JSON.") from error
    if not isinstance(history, list):
        raise ValueError("Appointment history must be a JSON list.")
    return history


def _serialize_record(record: dict[str, Any]) -> dict[str, Any]:
    serialized = {
        field: _serialize_value(record.get(field), field)
        for field in HEADERS
        if field != "History_JSON"
    }
    serialized["History"] = _deserialize_history(record.get("History_JSON"))
    return serialized


def _validate_headers(worksheet: Any) -> None:
    actual = tuple(
        worksheet.cell(row=1, column=column).value
        for column in range(1, len(HEADERS) + 1)
    )
    extra_header = worksheet.cell(row=1, column=len(HEADERS) + 1).value
    if actual != HEADERS or extra_header not in (None, ""):
        raise ValueError(
            "The Appointments sheet headers do not match the expected template."
        )


def _save_workbook(workbook: Any) -> None:
    EXCEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f"{EXCEL_FILE.stem}.",
            suffix=".xlsx",
            dir=EXCEL_FILE.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        workbook.save(temporary_path)
        os.replace(temporary_path, EXCEL_FILE)
        temporary_path = None
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def initialize_store() -> Path:
    """Create the appointment workbook on first startup and validate its schema."""
    with _file_lock:
        EXCEL_FILE.parent.mkdir(parents=True, exist_ok=True)
        if not EXCEL_FILE.exists():
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = SHEET_NAME
            worksheet.append(HEADERS)
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = f"A1:{chr(64 + len(HEADERS))}1"
            for column, header in enumerate(HEADERS, start=1):
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=column).column_letter
                ].width = min(max(len(header) + 3, 16), 28)
            try:
                _save_workbook(workbook)
            finally:
                workbook.close()

        migration_workbook = load_workbook(EXCEL_FILE)
        try:
            worksheet = migration_workbook[SHEET_NAME] if SHEET_NAME in migration_workbook.sheetnames else None
            if worksheet is not None:
                existing_headers = tuple(worksheet.cell(row=1, column=column).value for column in range(1, len(LEGACY_HEADERS) + 1))
                extra_values = [worksheet.cell(row=1, column=column).value for column in range(len(LEGACY_HEADERS) + 1, worksheet.max_column + 1)]
                if existing_headers == LEGACY_HEADERS and all(value in (None, "") for value in extra_values):
                    duration_column = len(HEADERS)
                    worksheet.cell(row=1, column=duration_column, value="Duration_Minutes")
                    for row_number in range(2, worksheet.max_row + 1):
                        row_values = [worksheet.cell(row=row_number, column=column).value for column in range(1, len(LEGACY_HEADERS) + 1)]
                        if any(value is not None and (not isinstance(value, str) or value.strip()) for value in row_values):
                            worksheet.cell(row=row_number, column=duration_column, value=APPOINTMENT_DURATION_MINUTES)
                    worksheet.column_dimensions[worksheet.cell(row=1, column=duration_column).column_letter].width = 19
                    worksheet.auto_filter.ref = f"A1:{worksheet.cell(row=1, column=duration_column).column_letter}1"
                    _save_workbook(migration_workbook)
        finally:
            migration_workbook.close()

        workbook = load_workbook(EXCEL_FILE, read_only=True, data_only=True)
        try:
            if SHEET_NAME not in workbook.sheetnames:
                raise ValueError(f"Workbook is missing the {SHEET_NAME!r} sheet.")
            _validate_headers(workbook[SHEET_NAME])
        finally:
            workbook.close()
        return EXCEL_FILE


def _load_workbook(*, read_only: bool = False, data_only: bool = False):
    initialize_store()
    workbook = load_workbook(
        EXCEL_FILE,
        read_only=read_only,
        data_only=data_only,
    )
    try:
        if SHEET_NAME not in workbook.sheetnames:
            raise ValueError(f"Workbook is missing the {SHEET_NAME!r} sheet.")
        _validate_headers(workbook[SHEET_NAME])
        return workbook, workbook[SHEET_NAME]
    except Exception:
        workbook.close()
        raise


def _read_records_unlocked() -> list[dict[str, Any]]:
    workbook, worksheet = _load_workbook(read_only=True, data_only=True)
    try:
        records = []
        seen_ids: set[str] = set()
        for values in worksheet.iter_rows(
            min_row=2,
            max_col=len(HEADERS),
            values_only=True,
        ):
            if all(value is None or (isinstance(value, str) and not value.strip()) for value in values):
                continue
            record = dict(zip(HEADERS, values))
            appointment_id = _clean_identifier(record.get("Appointment_ID"), "Appointment_ID")
            normalized_id = appointment_id.casefold()
            if normalized_id in seen_ids:
                raise ValueError("Duplicate Appointment_ID values found in the workbook.")
            seen_ids.add(normalized_id)
            status = str(record.get("Status") or "").strip()
            if status not in STATUSES:
                raise ValueError(f"Appointment {appointment_id} has an invalid Status.")
            record["Appointment_ID"] = appointment_id
            records.append(_serialize_record(record))
        return records
    finally:
        workbook.close()


def list_appointments(
    *,
    date_from: date | str | None = None,
    date_to: date | str | None = None,
    doctor_id: str | None = None,
    department: str | None = None,
    patient_id: str | None = None,
    status: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Read and filter appointments, enriching them from patient/staff workbooks."""
    start_date = _parse_date(date_from, "date_from") if date_from else None
    end_date = _parse_date(date_to, "date_to") if date_to else None
    if start_date and end_date and start_date > end_date:
        raise ValueError("date_from must be on or before date_to.")
    if status and status != "All" and status not in STATUSES:
        raise ValueError(f"Status must be one of: {', '.join(sorted(STATUSES))}.")

    with _file_lock:
        records = _read_records_unlocked()

    patients = {
        _id_key(item.get("Patient_ID")): item
        for item in patient_store.list_patients()
    }
    staff = {
        _id_key(item.get("Staff_ID")): item
        for item in staff_store.list_staff()
    }
    needle = (query or "").strip().casefold()
    filtered = []
    for record in records:
        if start_date and _parse_date(record["Appointment_Date"]) < start_date:
            continue
        if end_date and _parse_date(record["Appointment_Date"]) > end_date:
            continue
        if doctor_id and _id_key(record["Doctor_ID"]) != _id_key(doctor_id):
            continue
        if department and str(record.get("Department") or "").casefold() != department.casefold():
            continue
        if patient_id and _id_key(record["Patient_ID"]) != _id_key(patient_id):
            continue
        if status and status != "All" and record["Status"] != status:
            continue

        patient = patients.get(_id_key(record["Patient_ID"]), {})
        doctor = staff.get(_id_key(record["Doctor_ID"]), {})
        enriched = {
            **record,
            "Patient_Name": patient.get("Full_Name", "Unknown patient"),
            "Doctor_Name": doctor.get("Full_Name", "Unknown doctor"),
            "Doctor_Department": doctor.get("Department"),
            "Can_Mark_No_Show": (
                record.get("Status") == "Scheduled"
                and _hospital_now() >= _appointment_interval(record)[1]
            ),
        }
        if needle:
            searchable = " ".join(
                str(enriched.get(field) or "")
                for field in (
                    "Appointment_ID",
                    "Patient_ID",
                    "Patient_Name",
                    "Doctor_ID",
                    "Doctor_Name",
                    "Department",
                    "Reason_For_Visit",
                    "Token_Number",
                )
            ).casefold()
            if needle not in searchable:
                continue
        filtered.append(enriched)

    return sorted(
        filtered,
        key=lambda record: (
            record["Appointment_Date"],
            record["Appointment_Time"],
            str(record.get("Doctor_ID") or "").casefold(),
            int(record.get("Token_Number") or 0),
        ),
    )


def search_appointments(query: str) -> list[dict[str, Any]]:
    if not query or not query.strip():
        return []
    return list_appointments(query=query)


def get_appointment(appointment_id: str) -> dict[str, Any] | None:
    wanted = _id_key(appointment_id)
    if not wanted:
        return None
    matches = list_appointments(query=appointment_id)
    for record in matches:
        if _id_key(record.get("Appointment_ID")) == wanted:
            return record
    return None


def get_appointment_summary() -> dict[str, int]:
    with _file_lock:
        records = _read_records_unlocked()
    counts = {status: 0 for status in STATUSES}
    for record in records:
        counts[record["Status"]] += 1
    return {
        "total": len(records),
        "scheduled": counts["Scheduled"],
        "checked_in": counts["Checked In"],
        "in_consultation": counts["In Consultation"],
        "completed": counts["Completed"],
        "cancelled": counts["Cancelled"],
        "no_show": counts["No Show"],
        "reschedule_required": sum(bool(record.get("Reschedule_Required")) for record in records),
    }


def _active_doctor(doctor_id: str) -> dict[str, Any]:
    doctor = staff_store.get_staff(doctor_id)
    if doctor is None:
        raise ValueError(f"Unknown Doctor_ID: {doctor_id}.")
    if str(doctor.get("Role") or "").strip().casefold() != "doctor":
        raise ValueError("The selected staff member is not registered as a doctor.")
    if str(doctor.get("Employment_Status") or "").strip() != "Active":
        raise ValueError("Appointments can only be booked with Active doctors.")
    if not str(doctor.get("Department") or "").strip():
        raise ValueError("The selected doctor has no Department in the staff workbook.")
    return doctor


def _validate_patient(patient_id: str) -> dict[str, Any]:
    patient = patient_store.get_patient(patient_id)
    if patient is None:
        raise ValueError(f"Unknown Patient_ID: {patient_id}.")
    return patient


def _clean_booking_fields(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Appointment data must be an object.")
    patient_id = _clean_identifier(data.get("Patient_ID"), "Patient_ID")
    doctor_id = _clean_identifier(data.get("Doctor_ID"), "Doctor_ID")
    appointment_date = _parse_date(data.get("Appointment_Date"))
    appointment_time = _parse_time(data.get("Appointment_Time"))
    reason = _clean_identifier(data.get("Reason_For_Visit"), "Reason_For_Visit")
    if len(reason) > 1000:
        raise ValueError("Reason_For_Visit cannot exceed 1000 characters.")

    patient = _validate_patient(patient_id)
    doctor = _active_doctor(doctor_id)
    doctor_department = str(doctor.get("Department") or "").strip()
    requested_department = str(data.get("Department") or "").strip()
    if requested_department and requested_department.casefold() != doctor_department.casefold():
        raise ValueError("Department must match the selected doctor's Department.")
    if str(patient.get("Record_Status") or "Active") == "Inactive":
        raise ValueError("Appointments cannot be booked for an Inactive patient.")

    start = datetime.combine(appointment_date, appointment_time)
    if start < _hospital_now():
        raise ValueError("Appointments cannot be booked in the past.")
    booking_limit_days = int(_appointment_settings().get("bookingLimitDays", 90))
    if appointment_date > _hospital_today() + timedelta(days=booking_limit_days):
        raise ValueError(f"Appointments can only be booked up to {booking_limit_days} days in advance.")
    return {
        "Patient_ID": str(patient.get("Patient_ID") or patient_id).strip(),
        "Doctor_ID": str(doctor.get("Staff_ID") or doctor_id).strip(),
        "Department": doctor_department,
        "Appointment_Date": appointment_date,
        "Appointment_Time": appointment_time,
        "Reason_For_Visit": reason,
    }


def _appointment_interval(record: dict[str, Any]) -> tuple[datetime, datetime]:
    start = datetime.combine(
        _parse_date(record["Appointment_Date"]),
        _parse_time(record["Appointment_Time"]),
    )
    return start, start + timedelta(minutes=int(record.get("Duration_Minutes") or _duration_minutes()))


def _available_slots_unlocked(
    doctor_id: str,
    appointment_date: date,
    *,
    patient_id: str | None = None,
    exclude_appointment_id: str | None = None,
    existing_appointments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    doctor = _active_doctor(doctor_id)
    day = _parse_date(appointment_date)
    if day < _hospital_today():
        raise ValueError("Availability cannot be checked for a past date.")
    day_start = datetime.combine(day, time.min)
    day_end = day_start + timedelta(days=1)
    now = _hospital_now()

    assignments = staff_store.list_duty_assignments()
    shifts = {
        _id_key(shift.get("Shift_ID")): shift
        for shift in staff_store.list_shifts()
    }
    records = existing_appointments
    if records is None:
        records = _read_records_unlocked()
    excluded = next((record for record in records
                     if _id_key(record.get("Appointment_ID")) == _id_key(exclude_appointment_id)), None)
    duration = (timedelta(minutes=int(excluded.get("Duration_Minutes") or _duration_minutes()))
                if excluded else _duration())
    duration_minutes = int(duration.total_seconds() // 60)

    slots: dict[str, dict[str, Any]] = {}
    for assignment in assignments:
        if _id_key(assignment.get("Staff_ID")) != _id_key(doctor.get("Staff_ID")):
            continue
        if str(assignment.get("Assignment_Status") or "") != "Assigned":
            continue
        shift = shifts.get(_id_key(assignment.get("Shift_ID")))
        if not shift or str(shift.get("Shift_Status") or "") != "Active":
            continue
        try:
            duty_start, duty_end = staff_store._assignment_interval(assignment, shift)
        except (KeyError, TypeError, ValueError):
            continue
        if duty_start >= day_end or duty_end <= day_start:
            continue

        candidate_start = duty_start
        while candidate_start + duration <= duty_end:
            candidate_end = candidate_start + duration
            if (
                candidate_start.date() == day
                and candidate_start >= day_start
                and candidate_end <= day_end
                and candidate_start >= now
            ):
                candidate_interval = (candidate_start, candidate_end)
                occupied = False
                for existing in records:
                    if _id_key(existing.get("Appointment_ID")) == _id_key(exclude_appointment_id):
                        continue
                    if existing.get("Status") == "Cancelled":
                        continue
                    conflicts = _id_key(existing.get("Doctor_ID")) == _id_key(doctor.get("Staff_ID"))
                    if patient_id:
                        conflicts = conflicts or _id_key(existing.get("Patient_ID")) == _id_key(patient_id)
                    if conflicts and staff_store._intervals_overlap(
                        candidate_interval,
                        _appointment_interval(existing),
                    ):
                        occupied = True
                        break

                if not occupied:
                    slot_key = candidate_start.strftime("%H:%M")
                    slots.setdefault(
                        slot_key,
                        {
                            "time": slot_key,
                            "end_time": candidate_end.strftime("%H:%M"),
                            "ends_next_day": candidate_end.date() > day,
                            "duty_assignment_id": assignment.get("Assignment_ID"),
                        },
                    )
            candidate_start += duration

    return {
        "doctor_id": doctor.get("Staff_ID"),
        "doctor_name": doctor.get("Full_Name"),
        "department": doctor.get("Department"),
        "appointment_date": day.isoformat(),
        "duration_minutes": duration_minutes,
        "slots": [slots[key] for key in sorted(slots)],
    }


def get_available_slots(
    doctor_id: str,
    appointment_date: date | str,
    *,
    patient_id: str | None = None,
    exclude_appointment_id: str | None = None,
) -> dict[str, Any]:
    """Return configured-duration openings inside the doctor's active assigned shifts."""
    day = _parse_date(appointment_date)
    if patient_id:
        _validate_patient(patient_id)
    with _file_lock:
        records = _read_records_unlocked()
        return _available_slots_unlocked(
            doctor_id,
            day,
            patient_id=patient_id,
            exclude_appointment_id=exclude_appointment_id,
            existing_appointments=records,
        )


def _existing_ids(records: list[dict[str, Any]]) -> set[str]:
    return {str(record["Appointment_ID"]).strip() for record in records}


def _new_appointment_id(existing_ids: set[str]) -> str:
    numbers = []
    for appointment_id in existing_ids:
        match = re.fullmatch(r"APT-(\d+)", appointment_id, flags=re.IGNORECASE)
        if match:
            numbers.append(int(match.group(1)))
    candidate = max(numbers, default=0) + 1
    normalized = {item.casefold() for item in existing_ids}
    while f"APT-{candidate:06d}".casefold() in normalized:
        candidate += 1
    return f"APT-{candidate:06d}"


def _history_event(
    action: str,
    *,
    actor: str,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "action": action,
        "at": _hospital_now().isoformat(timespec="seconds"),
        "actor": actor,
        "reason": reason,
        "details": details or {},
    }


def _history_cell(history: list[dict[str, Any]]) -> str:
    return json.dumps(history, ensure_ascii=False, separators=(",", ":"))


def _write_row(worksheet: Any, row_number: int, record: dict[str, Any]) -> None:
    for column, field in enumerate(HEADERS, start=1):
        value = record.get(field)
        if field == "History_JSON" and isinstance(value, list):
            value = _history_cell(value)
        worksheet.cell(row=row_number, column=column, value=value)


def _append_record(record: dict[str, Any]) -> None:
    workbook, worksheet = _load_workbook()
    try:
        _write_row(worksheet, worksheet.max_row + 1, record)
        _save_workbook(workbook)
    finally:
        workbook.close()


def _update_record(record: dict[str, Any]) -> None:
    workbook, worksheet = _load_workbook()
    try:
        wanted = _id_key(record.get("Appointment_ID"))
        target_row = None
        for row_number in range(2, worksheet.max_row + 1):
            current_id = worksheet.cell(row=row_number, column=1).value
            if _id_key(current_id) == wanted:
                target_row = row_number
                break
        if target_row is None:
            raise ValueError("Appointment not found while saving changes.")
        _write_row(worksheet, target_row, record)
        _save_workbook(workbook)
    finally:
        workbook.close()


def _history_details(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "Appointment_Date": record.get("Appointment_Date"),
        "Appointment_Time": record.get("Appointment_Time"),
        "Doctor_ID": record.get("Doctor_ID"),
        "Department": record.get("Department"),
        "Token_Number": record.get("Token_Number"),
        "Duty_Assignment_ID": record.get("Duty_Assignment_ID"),
        "Status": record.get("Status"),
        "Duration_Minutes": record.get("Duration_Minutes") or _duration_minutes(),
    }


def _used_tokens(records: list[dict[str, Any]], doctor_id: str, day: date) -> set[int]:
    used: set[int] = set()
    configuration = _appointment_settings()
    daily_reset = configuration.get("tokenReset", "daily") == "daily"
    doctor_scope = configuration.get("tokenScope", "doctor") == "doctor"

    def include(snapshot: dict[str, Any]) -> None:
        if (
            (not doctor_scope or _id_key(snapshot.get("Doctor_ID")) == _id_key(doctor_id))
            and (not daily_reset or (snapshot.get("Appointment_Date")
                 and _parse_date(snapshot["Appointment_Date"]) == day))
        ):
            try:
                token = int(snapshot.get("Token_Number"))
            except (TypeError, ValueError):
                return
            if token > 0:
                used.add(token)

    def include_history(value: Any) -> None:
        if isinstance(value, dict):
            include(value)
            for nested in value.values():
                include_history(nested)
        elif isinstance(value, list):
            for nested in value:
                include_history(nested)

    for record in records:
        include(record)
        include_history(record.get("History", []))
    return used


def _next_token(records: list[dict[str, Any]], doctor_id: str, day: date) -> int:
    used = _used_tokens(records, doctor_id, day)
    token = max(used, default=int(_appointment_settings().get("tokenStartNumber", 1)) - 1) + 1
    while token in used:
        token += 1
    return token


def _available_slot_for_booking(
    fields: dict[str, Any],
    records: list[dict[str, Any]],
    *,
    exclude_appointment_id: str | None = None,
) -> dict[str, Any]:
    availability = _available_slots_unlocked(
        fields["Doctor_ID"],
        fields["Appointment_Date"],
        patient_id=fields["Patient_ID"],
        exclude_appointment_id=exclude_appointment_id,
        existing_appointments=records,
    )
    requested = fields["Appointment_Time"].strftime("%H:%M")
    for slot in availability["slots"]:
        if slot["time"] == requested:
            return slot
    raise ValueError(
        f"That {availability['duration_minutes']}-minute slot is unavailable. Choose an open slot within the doctor's assigned duty hours."
    )


def book_appointment(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and create a booking with a unique ID and daily doctor token."""
    fields = _clean_booking_fields(data)
    with _file_lock:
        records = _read_records_unlocked()
        slot = _available_slot_for_booking(fields, records)
        appointment_id = _new_appointment_id(_existing_ids(records))
        now = _hospital_now().isoformat(timespec="seconds")
        history = [
            _history_event(
                "Booked",
                actor="Appointment desk",
                reason=fields["Reason_For_Visit"],
                details={
                    **{key: value for key, value in fields.items() if key != "Reason_For_Visit"},
                    "Appointment_Date": fields["Appointment_Date"].isoformat(),
                    "Appointment_Time": fields["Appointment_Time"].strftime("%H:%M"),
                    "Token_Number": _next_token(
                        records,
                        fields["Doctor_ID"],
                        fields["Appointment_Date"],
                    ),
                    "Status": "Scheduled",
                    "Duty_Assignment_ID": slot["duty_assignment_id"],
                    "Duration_Minutes": _duration_minutes(),
                },
            )
        ]
        token = _next_token(records, fields["Doctor_ID"], fields["Appointment_Date"])
        record = {
            "Appointment_ID": appointment_id,
            "Patient_ID": fields["Patient_ID"],
            "Doctor_ID": fields["Doctor_ID"],
            "Department": fields["Department"],
            "Appointment_Date": fields["Appointment_Date"].isoformat(),
            "Appointment_Time": fields["Appointment_Time"].strftime("%H:%M"),
            "Reason_For_Visit": fields["Reason_For_Visit"],
            "Status": "Scheduled",
            "Token_Number": token,
            "Duty_Assignment_ID": slot["duty_assignment_id"],
            "Created_At": now,
            "Updated_At": now,
            "Cancelled_By": None,
            "Cancellation_Reason": None,
            "Reschedule_Required": False,
            "Reschedule_Reason": None,
            "History_JSON": history,
            "Duration_Minutes": _duration_minutes(),
        }
        _append_record(record)
    return get_appointment(appointment_id) or _serialize_record(record)


def reschedule_appointment(
    appointment_id: str,
    data: dict[str, Any],
) -> dict[str, Any] | None:
    """Move a Scheduled appointment to another open slot of its stored duration."""
    actor = _clean_identifier(data.get("Rescheduled_By"), "Rescheduled_By")
    reason = _clean_identifier(data.get("Reschedule_Reason"), "Reschedule_Reason")
    fields = _clean_booking_fields(
        {
            "Patient_ID": data.get("Patient_ID"),
            "Doctor_ID": data.get("Doctor_ID"),
            "Department": data.get("Department"),
            "Appointment_Date": data.get("Appointment_Date"),
            "Appointment_Time": data.get("Appointment_Time"),
            "Reason_For_Visit": data.get("Reason_For_Visit"),
        }
    )
    with _file_lock:
        records = _read_records_unlocked()
        target = next(
            (record for record in records if _id_key(record["Appointment_ID"]) == _id_key(appointment_id)),
            None,
        )
        if target is None:
            return None
        if target["Status"] != "Scheduled":
            raise ValueError("Only Scheduled appointments can be rescheduled.")
        if _id_key(fields["Patient_ID"]) != _id_key(target["Patient_ID"]):
            raise ValueError("Rescheduling cannot change the registered patient.")
        slot = _available_slot_for_booking(
            fields,
            records,
            exclude_appointment_id=target["Appointment_ID"],
        )

        history = list(target.get("History", []))
        previous = _history_details(target)
        next_token = target.get("Token_Number")
        if (
            _id_key(target.get("Doctor_ID")) != _id_key(fields["Doctor_ID"])
            or target.get("Appointment_Date") != fields["Appointment_Date"].isoformat()
        ):
            next_token = _next_token(records, fields["Doctor_ID"], fields["Appointment_Date"])
        history.append(
            _history_event(
                "Rescheduled",
                actor=actor,
                reason=reason,
                details={
                    "previous": previous,
                    "new": {
                        "Appointment_Date": fields["Appointment_Date"].isoformat(),
                        "Appointment_Time": fields["Appointment_Time"].strftime("%H:%M"),
                        "Doctor_ID": fields["Doctor_ID"],
                        "Department": fields["Department"],
                        "Token_Number": next_token,
                        "Duty_Assignment_ID": slot["duty_assignment_id"],
                        "Status": "Scheduled",
                        "Duration_Minutes": target.get("Duration_Minutes") or _duration_minutes(),
                    },
                },
            )
        )
        updated = {
            "Appointment_ID": target["Appointment_ID"],
            "Patient_ID": target["Patient_ID"],
            "Doctor_ID": fields["Doctor_ID"],
            "Department": fields["Department"],
            "Appointment_Date": fields["Appointment_Date"].isoformat(),
            "Appointment_Time": fields["Appointment_Time"].strftime("%H:%M"),
            "Reason_For_Visit": fields["Reason_For_Visit"],
            "Status": "Scheduled",
            "Token_Number": next_token,
            "Duty_Assignment_ID": slot["duty_assignment_id"],
            "Created_At": target.get("Created_At"),
            "Updated_At": _hospital_now().isoformat(timespec="seconds"),
            "Cancelled_By": None,
            "Cancellation_Reason": None,
            "Reschedule_Required": False,
            "Reschedule_Reason": None,
            "History_JSON": history,
            "Duration_Minutes": target.get("Duration_Minutes") or _duration_minutes(),
        }
        _update_record(updated)
    return get_appointment(appointment_id)


def cancel_appointment(
    appointment_id: str,
    *,
    cancelled_by: str,
    cancellation_reason: str,
) -> dict[str, Any] | None:
    actor = _clean_identifier(cancelled_by, "Cancelled_By")
    reason = _clean_identifier(cancellation_reason, "Cancellation_Reason")
    with _file_lock:
        records = _read_records_unlocked()
        target = next(
            (record for record in records if _id_key(record["Appointment_ID"]) == _id_key(appointment_id)),
            None,
        )
        if target is None:
            return None
        if target["Status"] != "Scheduled":
            raise ValueError("Only Scheduled appointments can be cancelled.")
        cutoff_hours = int(_appointment_settings().get("cancellationCutoffHours", 0))
        if cutoff_hours:
            start = datetime.combine(_parse_date(target["Appointment_Date"]), _parse_time(target["Appointment_Time"]))
            if start - _hospital_now() < timedelta(hours=cutoff_hours):
                raise ValueError(f"Appointments cannot be cancelled within {cutoff_hours} hours of their start time.")
        target["Status"] = "Cancelled"
        target["Cancelled_By"] = actor
        target["Cancellation_Reason"] = reason
        target["Reschedule_Required"] = False
        target["Reschedule_Reason"] = None
        target["Updated_At"] = _hospital_now().isoformat(timespec="seconds")
        target.setdefault("History", []).append(
            _history_event(
                "Cancelled",
                actor=actor,
                reason=reason,
                details=_history_details(target),
            )
        )
        stored = {**target, "History_JSON": target["History"]}
        _update_record(stored)
    return get_appointment(appointment_id)


_STATUS_TRANSITIONS = {
    "Scheduled": {"Checked In", "No Show"},
    "Checked In": {"In Consultation"},
    "In Consultation": {"Completed"},
    "Completed": set(),
    "Cancelled": set(),
    "No Show": set(),
}


def update_appointment_status(
    appointment_id: str,
    *,
    status: str,
    updated_by: str,
) -> dict[str, Any] | None:
    next_status = _clean_identifier(status, "Status")
    actor = _clean_identifier(updated_by, "Updated_By")
    if next_status not in STATUSES or next_status == "Cancelled":
        raise ValueError("Use the cancellation action to set Cancelled status.")
    with _file_lock:
        records = _read_records_unlocked()
        target = next(
            (record for record in records if _id_key(record["Appointment_ID"]) == _id_key(appointment_id)),
            None,
        )
        if target is None:
            return None
        current_status = target["Status"]
        if next_status not in _STATUS_TRANSITIONS[current_status]:
            raise ValueError(f"Cannot change appointment status from {current_status} to {next_status}.")
        if next_status == "No Show":
            _, appointment_end = _appointment_interval(target)
            if _hospital_now() < appointment_end:
                raise ValueError(f"An appointment can be marked No Show after its {_appointment_interval(target)[1] - _appointment_interval(target)[0]} slot has ended.")
        target["Status"] = next_status
        target["Updated_At"] = _hospital_now().isoformat(timespec="seconds")
        target.setdefault("History", []).append(
            _history_event(
                "Status Updated",
                actor=actor,
                reason=f"{current_status} → {next_status}",
                details={**_history_details(target), "Previous_Status": current_status},
            )
        )
        stored = {**target, "History_JSON": target["History"]}
        _update_record(stored)
    return get_appointment(appointment_id)


def flag_assignment_cancellation(assignment_id: str, reason: str) -> int:
    """Flag scheduled appointments linked to a cancelled duty assignment."""
    assignment_key = _id_key(assignment_id)
    if not assignment_key:
        return 0
    cancellation_reason = str(reason or "Duty assignment was cancelled.").strip()
    changed = 0
    with _file_lock:
        records = _read_records_unlocked()
        workbook, worksheet = _load_workbook()
        try:
            row_by_id = {
                _id_key(worksheet.cell(row=row_number, column=1).value): row_number
                for row_number in range(2, worksheet.max_row + 1)
                if worksheet.cell(row=row_number, column=1).value
            }
            for record in records:
                if (
                    _id_key(record.get("Duty_Assignment_ID")) != assignment_key
                    or record.get("Status") != "Scheduled"
                ):
                    continue
                record["Reschedule_Required"] = True
                record["Reschedule_Reason"] = cancellation_reason
                record["Updated_At"] = _hospital_now().isoformat(timespec="seconds")
                record.setdefault("History", []).append(
                    _history_event(
                        "Reschedule Required",
                        actor="Duty roster",
                        reason=cancellation_reason,
                        details=_history_details(record),
                    )
                )
                _write_row(
                    worksheet,
                    row_by_id[_id_key(record["Appointment_ID"])],
                    {**record, "History_JSON": record["History"]},
                )
                changed += 1
            if changed:
                _save_workbook(workbook)
        finally:
            workbook.close()
    return changed


def _assistant_result(answer: str, sources: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "answer": answer,
        "sources": sources or [],
        "warnings": [],
        "validation_status": "structured",
    }


def is_appointment_question(question: str) -> bool:
    return bool(
        re.search(
            r"\b(appointments?|booking|bookings|reschedul(?:e|ing)|slots?|available|availability|patient queue|token number)\b",
            str(question or ""),
            flags=re.IGNORECASE,
        )
    )


def answer_appointment_question(question: str, patient_id: str | None = None) -> dict[str, Any]:
    """Answer appointment questions from workbook data without calling an LLM."""
    query = str(question or "").strip()
    lowered = query.casefold()
    if re.search(r"\b(book|schedule|reschedule|cancel|move|change|create|modify|update|edit|set|mark)\b", lowered):
        return _assistant_result(
            "I can look up appointment records and available slots, but I cannot change records from chat. Open Appointments to review the patient, doctor, date, and slot before confirming a booking, reschedule, or cancellation."
        )

    appointment_id_match = re.search(r"\bAPT-\d+\b", query, flags=re.IGNORECASE)
    selected_date: date | None = None
    iso_date_match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", query)
    if iso_date_match:
        selected_date = _parse_date(iso_date_match.group(0))
    elif re.search(r"\btoday\b", lowered):
        selected_date = _hospital_today()
    elif re.search(r"\btomorrow\b", lowered):
        selected_date = _hospital_today() + timedelta(days=1)

    if appointment_id_match:
        record = get_appointment(appointment_id_match.group(0))
        if record is None or (patient_id and _id_key(record.get("Patient_ID")) != _id_key(patient_id)):
            return _assistant_result("I could not find that appointment in the selected records.")
        source = _appointment_source(record, "A1")
        return _assistant_result(_format_appointment(record), [source])

    doctors = [
        record
        for record in staff_store.list_staff()
        if str(record.get("Role") or "").casefold() == "doctor"
        and str(record.get("Employment_Status") or "") == "Active"
    ]
    doctor_matches = [
        doctor for doctor in doctors
        if str(doctor.get("Full_Name") or "").strip()
        and str(doctor["Full_Name"]).casefold() in lowered
    ]
    if patient_id and not doctor_matches:
        patient = patient_store.get_patient(patient_id)
        assigned_name = str((patient or {}).get("Doctor_Assigned") or "").strip().casefold()
        doctor_matches = [doctor for doctor in doctors if str(doctor.get("Full_Name") or "").strip().casefold() == assigned_name]

    asks_availability = bool(re.search(r"\b(available|availability|slots?)\b", lowered))
    if asks_availability:
        if not selected_date or len(doctor_matches) != 1:
            return _assistant_result(
                "To check live availability, include one doctor's full name and a date in YYYY-MM-DD format (or say today/tomorrow). I read openings from assigned shifts and current appointments; chat does not create a booking."
            )
        availability = get_available_slots(
            doctor_matches[0]["Staff_ID"],
            selected_date,
            patient_id=patient_id,
        )
        slots = availability["slots"]
        if not slots:
            answer = (
                f"{availability['doctor_name']} has no open {availability['duration_minutes']}-minute appointment slots on "
                f"{selected_date.isoformat()} within assigned active duty hours."
            )
        else:
            labels = [slot["time"] + (" (ends next day)" if slot["ends_next_day"] else "") for slot in slots]
            answer = (
                f"Live openings for {availability['doctor_name']} on {selected_date.isoformat()}: "
                + ", ".join(labels[:24])
                + (f", and {len(labels) - 24} more." if len(labels) > 24 else ".")
            )
        source = {
            "source_id": "A1",
            "filename": "Live duty assignments and appointment records",
            "text": json.dumps(availability, ensure_ascii=False),
        }
        return _assistant_result(answer, [source])

    department_matches = {
        str(doctor.get("Department") or "").strip().casefold()
        for doctor in doctors
        if str(doctor.get("Department") or "").strip().casefold() in lowered
    }
    statuses = [
        status for status in STATUSES
        if status.casefold() in lowered
    ]
    selected_status = statuses[0] if statuses else None
    records = list_appointments(
        date_from=selected_date,
        date_to=selected_date,
        doctor_id=doctor_matches[0]["Staff_ID"] if len(doctor_matches) == 1 else None,
        department=next(iter(department_matches)) if len(department_matches) == 1 else None,
        patient_id=patient_id,
        status=selected_status,
    )
    if not selected_date and not patient_id and not doctor_matches and not department_matches:
        today = _hospital_today()
        records = [
            record for record in records
            if record["Appointment_Date"] >= today.isoformat()
            and record["Status"] not in {"Cancelled", "Completed", "No Show"}
        ]
        records = records[:10]
    if not records:
        scope = f" on {selected_date.isoformat()}" if selected_date else " in the requested records"
        return _assistant_result(f"No matching live appointments were found{scope}.")

    lines = [_format_appointment(record) for record in records[:20]]
    sources = [_appointment_source(record, f"A{index}") for index, record in enumerate(records[:20], start=1)]
    answer = f"Found {len(records)} matching appointment{'s' if len(records) != 1 else ''}:\n" + "\n".join(lines)
    return _assistant_result(answer, sources)


def _format_appointment(record: dict[str, Any]) -> str:
    reschedule_note = " — RESCHEDULING REQUIRED" if record.get("Reschedule_Required") else ""
    return (
        f"{record['Appointment_ID']} · Token {record.get('Token_Number')} · "
        f"{record.get('Patient_Name', record.get('Patient_ID'))} with "
        f"{record.get('Doctor_Name', record.get('Doctor_ID'))} · "
        f"{record['Appointment_Date']} at {record['Appointment_Time']} · "
        f"{record['Status']}{reschedule_note}"
    )


def _appointment_source(record: dict[str, Any], source_id: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "filename": "Live appointment record",
        "text": _format_appointment(record),
    }


__all__ = [
    "APPOINTMENT_DURATION_MINUTES",
    "EXCEL_FILE",
    "HEADERS",
    "SHEET_NAME",
    "STATUSES",
    "answer_appointment_question",
    "book_appointment",
    "cancel_appointment",
    "flag_assignment_cancellation",
    "get_appointment",
    "get_appointment_summary",
    "get_available_slots",
    "initialize_store",
    "is_appointment_question",
    "list_appointments",
    "reschedule_appointment",
    "search_appointments",
    "update_appointment_status",
]
