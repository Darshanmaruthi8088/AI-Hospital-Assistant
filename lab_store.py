"""Excel-backed laboratory workflow for the MediCare demonstration app.

Patient and staff details stay in their existing workbooks. Laboratory rows
keep their IDs and resolve names from those sources when returned to callers.
The configured catalogue ranges and prices are marked as demonstration data.
"""

from __future__ import annotations

import json
import base64
import math
import os
import re
import tempfile
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

import appointment_store
import patient_store
import staff_store


EXCEL_FILE = (
    Path(__file__).resolve().parent
    / "data"
    / "lab_records"
    / "hospital_lab_management.xlsx"
)

CATALOGUE_SHEET = "Test Catalogue"
PARAMETERS_SHEET = "Test Parameters"
REQUESTS_SHEET = "Test Requests"
SAMPLES_SHEET = "Samples"
RESULTS_SHEET = "Test Results"
AUDIT_SHEET = "Audit History"

CATALOGUE_HEADERS = (
    "Test_ID", "Test_Name", "Category", "Sample_Type", "Price_INR",
    "Preparation_Instructions", "Processing_Time_Hours", "Active", "Demo_Data",
)
PARAMETER_HEADERS = (
    "Parameter_ID", "Test_ID", "Parameter_Name", "Data_Type", "Unit",
    "Reference_Low", "Reference_High", "Qualitative_Reference", "Demo_Data",
)
REQUEST_HEADERS = (
    "Lab_Request_ID", "Patient_ID", "Referring_Doctor_ID", "Appointment_ID",
    "Test_IDs_JSON", "Priority", "Requested_At", "Requested_By", "Status",
    "Verified_By", "Verified_At", "Report_Released_At", "Report_Version",
    "Is_Amended",
)
SAMPLE_HEADERS = (
    "Sample_ID", "Lab_Request_ID", "Test_ID", "Sample_Type", "Sample_Status",
    "Collection_Time", "Collected_By", "Assigned_Technician_ID", "Rejection_Reason",
    "Recollection_Of",
)
RESULT_HEADERS = (
    "Result_ID", "Lab_Request_ID", "Sample_ID", "Test_ID", "Parameter_ID",
    "Parameter_Name", "Result_Value", "Unit", "Reference_Range", "Flag",
    "Observation", "Entered_By", "Entered_At", "Superseded", "Amends_Result_ID",
)
AUDIT_HEADERS = (
    "Audit_ID", "Lab_Request_ID", "Entity_Type", "Entity_ID", "Action",
    "Actor_ID", "Timestamp", "Details_JSON",
)
SHEET_HEADERS = {
    CATALOGUE_SHEET: CATALOGUE_HEADERS,
    PARAMETERS_SHEET: PARAMETER_HEADERS,
    REQUESTS_SHEET: REQUEST_HEADERS,
    SAMPLES_SHEET: SAMPLE_HEADERS,
    RESULTS_SHEET: RESULT_HEADERS,
    AUDIT_SHEET: AUDIT_HEADERS,
}

REQUEST_STATUSES = frozenset({
    "Requested", "Sample Collected", "In Progress", "Results Entered",
    "Verified", "Report Released", "Cancelled", "Sample Rejected",
    "Recollection Required",
})
PRIORITIES = frozenset({"Routine", "Urgent", "STAT"})
_file_lock = threading.RLock()


def _hospital_now() -> datetime:
    try:
        import settings_store
        return settings_store.hospital_now()
    except (ImportError, OSError, ValueError, KeyError):
        return datetime.now()


def _hospital_today() -> date:
    return _hospital_now().date()

# All seed prices and ranges are demonstration values, not clinical guidance.
_SEED_TESTS = [
    ("CBC", "Complete Blood Count (CBC)", "Hematology", "EDTA Whole Blood", 350, "No fasting required.", 4),
    ("GLUCOSE", "Blood Glucose (Fasting)", "Biochemistry", "Fluoride Plasma", 120, "Fast for 8–12 hours if the ordering clinician requested a fasting test.", 2),
    ("HBA1C", "HbA1c", "Biochemistry", "EDTA Whole Blood", 450, "No fasting required.", 4),
    ("LIPID", "Lipid Profile", "Biochemistry", "Serum", 650, "Fasting may be requested by the clinician; follow the order instructions.", 6),
    ("LFT", "Liver Function Test", "Biochemistry", "Serum", 700, "No special preparation unless instructed by the clinician.", 6),
    ("KFT", "Kidney Function Test", "Biochemistry", "Serum", 650, "No special preparation unless instructed by the clinician.", 6),
    ("THYROID", "Thyroid Profile", "Immunology", "Serum", 800, "Tell the care team about current medicines; follow clinician instructions.", 8),
    ("URINE", "Urine Analysis", "Clinical Pathology", "Midstream Urine", 180, "Use the sterile container and collection instructions provided by the laboratory.", 3),
    ("VITD", "Vitamin D (25-OH)", "Immunology", "Serum", 900, "No fasting required unless instructed by the clinician.", 24),
    ("BLOODGROUP", "Blood Group and Rh", "Hematology", "EDTA Whole Blood", 250, "No special preparation required.", 4),
]

_SEED_PARAMETERS = [
    ("CBC", "Hemoglobin", "Numeric", "g/dL", 12.0, 17.0, ""),
    ("CBC", "WBC Count", "Numeric", "10^9/L", 4.0, 11.0, ""),
    ("CBC", "Platelet Count", "Numeric", "10^9/L", 150.0, 400.0, ""),
    ("GLUCOSE", "Glucose", "Numeric", "mg/dL", 70.0, 99.0, ""),
    ("HBA1C", "HbA1c", "Numeric", "%", 4.0, 5.6, ""),
    ("LIPID", "Total Cholesterol", "Numeric", "mg/dL", 0.0, 200.0, ""),
    ("LIPID", "HDL Cholesterol", "Numeric", "mg/dL", 40.0, 100.0, ""),
    ("LIPID", "LDL Cholesterol", "Numeric", "mg/dL", 0.0, 130.0, ""),
    ("LIPID", "Triglycerides", "Numeric", "mg/dL", 0.0, 150.0, ""),
    ("LFT", "ALT", "Numeric", "U/L", 7.0, 56.0, ""),
    ("LFT", "AST", "Numeric", "U/L", 10.0, 40.0, ""),
    ("LFT", "Total Bilirubin", "Numeric", "mg/dL", 0.2, 1.2, ""),
    ("KFT", "Creatinine", "Numeric", "mg/dL", 0.6, 1.3, ""),
    ("KFT", "Urea", "Numeric", "mg/dL", 15.0, 45.0, ""),
    ("KFT", "eGFR", "Numeric", "mL/min/1.73m2", 60.0, 140.0, ""),
    ("THYROID", "TSH", "Numeric", "mIU/L", 0.4, 4.0, ""),
    ("THYROID", "Free T4", "Numeric", "ng/dL", 0.8, 1.8, ""),
    ("THYROID", "Free T3", "Numeric", "pg/mL", 2.0, 4.4, ""),
    ("URINE", "Appearance", "Qualitative", "", None, None, "Clear;Slightly cloudy"),
    ("URINE", "Protein", "Qualitative", "", None, None, "Negative;Trace"),
    ("URINE", "Glucose", "Qualitative", "", None, None, "Negative"),
    ("VITD", "25-OH Vitamin D", "Numeric", "ng/mL", 20.0, 80.0, ""),
    ("BLOODGROUP", "ABO Group", "Qualitative", "", None, None, "A;B;AB;O"),
    ("BLOODGROUP", "Rh Type", "Qualitative", "", None, None, "Positive;Negative"),
]


def _id_key(value: Any) -> str:
    return str(value or "").strip().casefold()


def _parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must use YYYY-MM-DD format.") from error


def _parse_datetime(value: Any, field: str, *, default_now: bool = False) -> datetime:
    if value in (None, "") and default_now:
        return _hospital_now().replace(microsecond=0)
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip())
        except (TypeError, ValueError) as error:
            raise ValueError(f"{field} must be an ISO date-time.") from error
    if parsed.tzinfo is not None:
        raise ValueError(f"{field} must not include a timezone.")
    return parsed.replace(microsecond=0)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {"true", "yes", "1", "active"}


def _json_list(value: Any, field: str) -> list:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"{field} contains invalid JSON.") from error
    if not isinstance(parsed, list):
        raise ValueError(f"{field} must be a JSON list.")
    return parsed


def _serialize_rows(sheet_name: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        if sheet_name == CATALOGUE_SHEET:
            row["Active"] = _as_bool(row.get("Active"))
            row["Demo_Data"] = _as_bool(row.get("Demo_Data"))
        elif sheet_name == PARAMETERS_SHEET:
            row["Demo_Data"] = _as_bool(row.get("Demo_Data"))
        elif sheet_name == REQUESTS_SHEET:
            row["Test_IDs"] = _json_list(row.pop("Test_IDs_JSON", None), "Test_IDs_JSON")
            row["Is_Amended"] = _as_bool(row.get("Is_Amended"))
            row["Report_Version"] = int(row.get("Report_Version") or 1)
        elif sheet_name == SAMPLES_SHEET:
            row["Collection_Time"] = (
                row["Collection_Time"].isoformat(sep=" ", timespec="seconds")
                if isinstance(row.get("Collection_Time"), datetime)
                else row.get("Collection_Time")
            )
        elif sheet_name == RESULTS_SHEET:
            row["Superseded"] = _as_bool(row.get("Superseded"))
    return rows


def _read_sheet(workbook: Any, sheet_name: str) -> list[dict[str, Any]]:
    worksheet = workbook[sheet_name]
    headers = SHEET_HEADERS[sheet_name]
    rows = []
    for values in worksheet.iter_rows(min_row=2, max_col=len(headers), values_only=True):
        if all(value is None or (isinstance(value, str) and not value.strip()) for value in values):
            continue
        row = dict(zip(headers, values))
        rows.append(row)
    return _serialize_rows(sheet_name, rows)


def _validate_headers(worksheet: Any, headers: tuple[str, ...]) -> None:
    actual = tuple(worksheet.cell(row=1, column=i).value for i in range(1, len(headers) + 1))
    extra = [worksheet.cell(row=1, column=i).value for i in range(len(headers) + 1, worksheet.max_column + 1)]
    if actual != headers or any(value not in (None, "") for value in extra):
        raise ValueError(f"The {worksheet.title!r} worksheet headers do not match the lab template.")


def _append_dict(worksheet: Any, headers: tuple[str, ...], data: dict[str, Any]) -> None:
    worksheet.append([data.get(header) for header in headers])


def _save_workbook(workbook: Any) -> None:
    EXCEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f"{EXCEL_FILE.stem}.", suffix=".xlsx", dir=EXCEL_FILE.parent, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
        workbook.save(temp_path)
        os.replace(temp_path, EXCEL_FILE)
        temp_path = None
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _seed_catalogue(workbook: Any) -> None:
    catalogue = workbook[CATALOGUE_SHEET]
    parameters = workbook[PARAMETERS_SHEET]
    if catalogue.max_row > 1 or parameters.max_row > 1:
        return
    for test_id, name, category, sample, price, prep, hours in _SEED_TESTS:
        _append_dict(catalogue, CATALOGUE_HEADERS, {
            "Test_ID": test_id,
            "Test_Name": name,
            "Category": category,
            "Sample_Type": sample,
            "Price_INR": price,
            "Preparation_Instructions": prep,
            "Processing_Time_Hours": hours,
            "Active": True,
            "Demo_Data": True,
        })
    for index, (test_id, name, kind, unit, low, high, qualitative) in enumerate(_SEED_PARAMETERS, start=1):
        _append_dict(parameters, PARAMETER_HEADERS, {
            "Parameter_ID": f"PAR-{index:04d}",
            "Test_ID": test_id,
            "Parameter_Name": name,
            "Data_Type": kind,
            "Unit": unit,
            "Reference_Low": low,
            "Reference_High": high,
            "Qualitative_Reference": qualitative,
            "Demo_Data": True,
        })


def initialize_store() -> Path:
    """Create the requested workbook/sheets without replacing existing rows."""
    with _file_lock:
        EXCEL_FILE.parent.mkdir(parents=True, exist_ok=True)
        if not EXCEL_FILE.exists():
            workbook = Workbook()
            first = workbook.active
            first.title = CATALOGUE_SHEET
            for sheet_name, headers in SHEET_HEADERS.items():
                worksheet = workbook[sheet_name] if sheet_name in workbook.sheetnames else workbook.create_sheet(sheet_name)
                worksheet.append(headers)
                worksheet.freeze_panes = "A2"
                worksheet.auto_filter.ref = f"A1:{worksheet.cell(row=1, column=len(headers)).column_letter}1"
                for column, header in enumerate(headers, start=1):
                    worksheet.column_dimensions[worksheet.cell(row=1, column=column).column_letter].width = min(max(len(header) + 3, 14), 32)
            _seed_catalogue(workbook)
            try:
                _save_workbook(workbook)
            finally:
                workbook.close()
        else:
            workbook = load_workbook(EXCEL_FILE)
            changed = False
            try:
                seed_catalogue = (
                    workbook[CATALOGUE_SHEET].max_row == 1
                    and workbook[PARAMETERS_SHEET].max_row == 1
                )
                for sheet_name, headers in SHEET_HEADERS.items():
                    if sheet_name not in workbook.sheetnames:
                        worksheet = workbook.create_sheet(sheet_name)
                        worksheet.append(headers)
                        worksheet.freeze_panes = "A2"
                        changed = True
                    _validate_headers(workbook[sheet_name], headers)
                _seed_catalogue(workbook)
                changed = changed or seed_catalogue
                if changed:
                    _save_workbook(workbook)
            finally:
                workbook.close()
        return EXCEL_FILE


def _open_workbook():
    initialize_store()
    workbook = load_workbook(EXCEL_FILE)
    for name, headers in SHEET_HEADERS.items():
        _validate_headers(workbook[name], headers)
    return workbook


def _next_id(prefix: str, values: list[Any]) -> str:
    numbers = []
    pattern = re.compile(rf"{re.escape(prefix)}-(\d+)$", re.IGNORECASE)
    for value in values:
        match = pattern.fullmatch(str(value or "").strip())
        if match:
            numbers.append(int(match.group(1)))
    return f"{prefix}-{max(numbers, default=0) + 1:06d}"


def _add_audit(workbook: Any, request_id: str, entity_type: str, entity_id: str,
               action: str, actor: str, details: dict[str, Any] | None = None) -> None:
    rows = _read_sheet(workbook, AUDIT_SHEET)
    audit_id = _next_id("AUD", [row.get("Audit_ID") for row in rows])
    _append_dict(workbook[AUDIT_SHEET], AUDIT_HEADERS, {
        "Audit_ID": audit_id,
        "Lab_Request_ID": request_id,
        "Entity_Type": entity_type,
        "Entity_ID": entity_id,
        "Action": action,
        "Actor_ID": actor,
        "Timestamp": _hospital_now().replace(microsecond=0).isoformat(sep=" "),
        "Details_JSON": json.dumps(details or {}, ensure_ascii=False),
    })


def _get_catalogue(workbook: Any) -> list[dict[str, Any]]:
    return _read_sheet(workbook, CATALOGUE_SHEET)


def _get_parameters(workbook: Any) -> list[dict[str, Any]]:
    return _read_sheet(workbook, PARAMETERS_SHEET)


def _lookup(rows: list[dict[str, Any]], field: str, value: Any) -> dict[str, Any] | None:
    wanted = _id_key(value)
    return next((row for row in rows if _id_key(row.get(field)) == wanted), None)


def _get_staff(staff_id: str, roles: set[str] | None = None) -> dict[str, Any]:
    staff = staff_store.get_staff(staff_id)
    if staff is None:
        raise ValueError(f"Unknown Staff_ID: {staff_id}.")
    if str(staff.get("Employment_Status") or "").casefold() != "active":
        raise ValueError(f"Staff member {staff_id} is not active.")
    role = str(staff.get("Role") or "").strip().casefold()
    if roles and role not in {item.casefold() for item in roles}:
        raise ValueError(f"Staff member {staff_id} does not have a permitted role for this action.")
    return staff


def _is_on_duty(staff_id: str, moment: datetime) -> bool:
    shifts = {_id_key(row.get("Shift_ID")): row for row in staff_store.list_shifts()}
    assignments = staff_store.list_duty_assignments()
    for assignment in assignments:
        if _id_key(assignment.get("Staff_ID")) != _id_key(staff_id):
            continue
        if str(assignment.get("Assignment_Status") or "") != "Assigned":
            continue
        shift = shifts.get(_id_key(assignment.get("Shift_ID")))
        if not shift or str(shift.get("Shift_Status") or "") != "Active":
            continue
        try:
            start, end = staff_store._assignment_interval(assignment, shift)
        except (KeyError, TypeError, ValueError):
            continue
        if start <= moment < end:
            return True
    return False


def list_technician_availability(on_date: date | str | None = None,
                                 at_time: time | str | None = None) -> list[dict[str, Any]]:
    day = _parse_date(on_date, "on_date") if on_date else _hospital_today()
    parsed_time: time | None = None
    if at_time:
        try:
            parsed_time = at_time if isinstance(at_time, time) else time.fromisoformat(str(at_time))
        except ValueError as error:
            raise ValueError("at_time must use HH:MM format.") from error
        if parsed_time.tzinfo is not None:
            raise ValueError("at_time must not include a timezone.")
    moment = datetime.combine(day, parsed_time or time(12, 0))
    staff = [row for row in staff_store.list_staff()
             if str(row.get("Role") or "").casefold() == "lab technician"
             and str(row.get("Employment_Status") or "").casefold() == "active"]
    return [{
        "Staff_ID": row.get("Staff_ID"),
        "Full_Name": row.get("Full_Name"),
        "Department": row.get("Department"),
        "On_Duty": _is_on_duty(str(row.get("Staff_ID")), moment),
        "Checked_At": moment.isoformat(timespec="minutes"),
    } for row in staff]


def list_catalogue(*, active_only: bool = False) -> list[dict[str, Any]]:
    with _file_lock:
        workbook = _open_workbook()
        try:
            tests = _get_catalogue(workbook)
            params = _get_parameters(workbook)
            output = []
            for test in tests:
                if active_only and not test.get("Active"):
                    continue
                test["Parameters"] = [p for p in params if _id_key(p.get("Test_ID")) == _id_key(test.get("Test_ID"))]
                output.append(test)
            return output
        finally:
            workbook.close()


def create_catalogue_test(data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("Test_Name") or "").strip()
    sample_type = str(data.get("Sample_Type") or "").strip()
    category = str(data.get("Category") or "").strip()
    if not name or not sample_type or not category:
        raise ValueError("Test_Name, Category and Sample_Type are required.")
    try:
        price = float(data.get("Price_INR"))
        hours = float(data.get("Processing_Time_Hours"))
    except (TypeError, ValueError) as error:
        raise ValueError("Price_INR and Processing_Time_Hours must be numeric.") from error
    if price < 0 or hours <= 0 or not math.isfinite(price + hours):
        raise ValueError("Price must be non-negative and processing time must be positive.")
    test_id = str(data.get("Test_ID") or re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")).strip()
    if not test_id or len(test_id) > 60:
        raise ValueError("Test_ID must contain 1–60 characters.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            tests = _get_catalogue(workbook)
            if _lookup(tests, "Test_ID", test_id):
                raise ValueError(f"Test_ID {test_id} already exists.")
            params = data.get("Parameters") or []
            if not isinstance(params, list) or not params:
                raise ValueError("At least one Test Parameter is required.")
            row = {
                "Test_ID": test_id,
                "Test_Name": name,
                "Category": category,
                "Sample_Type": sample_type,
                "Price_INR": price,
                "Preparation_Instructions": str(data.get("Preparation_Instructions") or "").strip(),
                "Processing_Time_Hours": hours,
                "Active": bool(data.get("Active", True)),
                "Demo_Data": bool(data.get("Demo_Data", False)),
            }
            _append_dict(workbook[CATALOGUE_SHEET], CATALOGUE_HEADERS, row)
            existing_parameters = _get_parameters(workbook)
            for item in params:
                _append_parameter(workbook, test_id, item, existing_parameters)
            _save_workbook(workbook)
            return {**row, "Parameters": [p for p in _get_parameters(workbook) if _id_key(p.get("Test_ID")) == _id_key(test_id)]}
        finally:
            workbook.close()


def _append_parameter(workbook: Any, test_id: str, item: dict[str, Any],
                      existing: list[dict[str, Any]]) -> dict[str, Any]:
    name = str(item.get("Parameter_Name") or "").strip()
    kind = str(item.get("Data_Type") or "Numeric").strip()
    if not name or kind not in {"Numeric", "Qualitative"}:
        raise ValueError("Every parameter needs a name and Data_Type Numeric or Qualitative.")
    parameter_id = str(item.get("Parameter_ID") or f"PAR-{len(existing) + 1:04d}").strip()
    if _lookup(existing, "Parameter_ID", parameter_id):
        raise ValueError(f"Parameter_ID {parameter_id} already exists.")
    low, high = item.get("Reference_Low"), item.get("Reference_High")
    if kind == "Numeric":
        try:
            low, high = float(low), float(high)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Numeric parameter {name} requires numeric low and high ranges.") from error
        if not math.isfinite(low) or not math.isfinite(high) or low > high:
            raise ValueError(f"Numeric parameter {name} has an invalid reference range.")
    else:
        low, high = None, None
        if not str(item.get("Qualitative_Reference") or "").strip():
            raise ValueError(f"Qualitative parameter {name} needs a qualitative reference description.")
    row = {
        "Parameter_ID": parameter_id,
        "Test_ID": test_id,
        "Parameter_Name": name,
        "Data_Type": kind,
        "Unit": str(item.get("Unit") or "").strip(),
        "Reference_Low": low,
        "Reference_High": high,
        "Qualitative_Reference": str(item.get("Qualitative_Reference") or "").strip(),
        "Demo_Data": bool(item.get("Demo_Data", False)),
    }
    _append_dict(workbook[PARAMETERS_SHEET], PARAMETER_HEADERS, row)
    existing.append(row)
    return row


def add_catalogue_parameter(test_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    with _file_lock:
        workbook = _open_workbook()
        try:
            if not _lookup(_get_catalogue(workbook), "Test_ID", test_id):
                return None
            row = _append_parameter(workbook, test_id, data, _get_parameters(workbook))
            _save_workbook(workbook)
            return row
        finally:
            workbook.close()


def update_catalogue_parameter(test_id: str, parameter_id: str,
                               data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"Parameter_Name", "Data_Type", "Unit", "Reference_Low", "Reference_High", "Qualitative_Reference", "Demo_Data"}
    if set(data) - allowed:
        raise ValueError("Unsupported parameter fields were provided.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            if not _lookup(_get_catalogue(workbook), "Test_ID", test_id):
                return None
            rows = _get_parameters(workbook)
            target = next((row for row in rows
                           if _id_key(row.get("Test_ID")) == _id_key(test_id)
                           and _id_key(row.get("Parameter_ID")) == _id_key(parameter_id)), None)
            if target is None:
                return None
            merged = {**target, **data}
            name = str(merged.get("Parameter_Name") or "").strip()
            kind = merged.get("Data_Type")
            if not name or kind not in {"Numeric", "Qualitative"}:
                raise ValueError("Parameter_Name and a valid Data_Type are required.")
            if kind == "Numeric":
                try:
                    low, high = float(merged.get("Reference_Low")), float(merged.get("Reference_High"))
                except (TypeError, ValueError) as error:
                    raise ValueError("Numeric parameters require numeric low and high reference values.") from error
                if not math.isfinite(low) or not math.isfinite(high) or low > high:
                    raise ValueError("Numeric parameter reference range is invalid.")
                merged["Reference_Low"], merged["Reference_High"] = low, high
                merged["Qualitative_Reference"] = ""
            else:
                if not str(merged.get("Qualitative_Reference") or "").strip():
                    raise ValueError("Qualitative parameters require a qualitative reference description.")
                merged["Reference_Low"], merged["Reference_High"] = None, None
            row_number = next(i for i, row in enumerate(rows, start=2)
                              if _id_key(row.get("Test_ID")) == _id_key(test_id)
                              and _id_key(row.get("Parameter_ID")) == _id_key(parameter_id))
            sheet = workbook[PARAMETERS_SHEET]
            for field in PARAMETER_HEADERS:
                sheet.cell(row=row_number, column=PARAMETER_HEADERS.index(field) + 1, value=merged.get(field))
            _save_workbook(workbook)
            return merged
        finally:
            workbook.close()


def update_catalogue_test(test_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = set(CATALOGUE_HEADERS) - {"Test_ID", "Demo_Data"}
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"Unsupported catalogue fields: {', '.join(sorted(unknown))}.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            rows = _get_catalogue(workbook)
            target = _lookup(rows, "Test_ID", test_id)
            if target is None:
                return None
            updates = dict(data)
            if "Price_INR" in updates and float(updates["Price_INR"]) < 0:
                raise ValueError("Price_INR cannot be negative.")
            if "Processing_Time_Hours" in updates and float(updates["Processing_Time_Hours"]) <= 0:
                raise ValueError("Processing_Time_Hours must be positive.")
            if "Active" in updates:
                updates["Active"] = bool(updates["Active"])
            sheet = workbook[CATALOGUE_SHEET]
            row_number = next(i for i, row in enumerate(rows, start=2) if _id_key(row["Test_ID"]) == _id_key(test_id))
            for key, value in updates.items():
                sheet.cell(row=row_number, column=CATALOGUE_HEADERS.index(key) + 1, value=value)
            _save_workbook(workbook)
            return _lookup(_get_catalogue(workbook), "Test_ID", test_id)
        finally:
            workbook.close()


def _enrich_request(workbook: Any, raw: dict[str, Any]) -> dict[str, Any]:
    row = dict(raw)
    patient = patient_store.get_patient(str(row.get("Patient_ID") or "")) or {}
    doctor = staff_store.get_staff(str(row.get("Referring_Doctor_ID") or "")) or {}
    tests = _get_catalogue(workbook)
    params = _get_parameters(workbook)
    test_ids = row.get("Test_IDs", [])
    row["Tests"] = []
    for test_id in test_ids:
        test = _lookup(tests, "Test_ID", test_id)
        if test:
            row["Tests"].append({**test, "Parameters": [p for p in params if _id_key(p.get("Test_ID")) == _id_key(test_id)]})
    row["Test_Names"] = [item.get("Test_Name") for item in row["Tests"]]
    row["Patient_Name"] = patient.get("Full_Name", "Unknown patient")
    row["Doctor_Name"] = doctor.get("Full_Name", "Unknown doctor")
    row["Samples"] = [sample for sample in _read_sheet(workbook, SAMPLES_SHEET) if _id_key(sample.get("Lab_Request_ID")) == _id_key(row.get("Lab_Request_ID"))]
    row["Results"] = [result for result in _read_sheet(workbook, RESULTS_SHEET)
                      if _id_key(result.get("Lab_Request_ID")) == _id_key(row.get("Lab_Request_ID")) and not result.get("Superseded")]
    row["Audit_History"] = [item for item in _read_sheet(workbook, AUDIT_SHEET)
                            if _id_key(item.get("Lab_Request_ID")) == _id_key(row.get("Lab_Request_ID"))]
    if row.get("Verified_By"):
        row["Verifier_Name"] = (staff_store.get_staff(str(row["Verified_By"])) or {}).get("Full_Name", row["Verified_By"])
    else:
        row["Verifier_Name"] = None
    return row


def list_requests(*, patient_id: str | None = None, doctor_id: str | None = None,
                  technician_id: str | None = None, test_id: str | None = None,
                  date_from: date | str | None = None, date_to: date | str | None = None,
                  priority: str | None = None, status: str | None = None,
                  query: str | None = None) -> list[dict[str, Any]]:
    start = _parse_date(date_from, "date_from") if date_from else None
    end = _parse_date(date_to, "date_to") if date_to else None
    if start and end and start > end:
        raise ValueError("date_from must be on or before date_to.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            requests = _read_sheet(workbook, REQUESTS_SHEET)
            output = []
            for request in requests:
                requested = _parse_datetime(request["Requested_At"], "Requested_At").date()
                if patient_id and _id_key(request.get("Patient_ID")) != _id_key(patient_id):
                    continue
                if doctor_id and _id_key(request.get("Referring_Doctor_ID")) != _id_key(doctor_id):
                    continue
                if start and requested < start or end and requested > end:
                    continue
                if priority and str(request.get("Priority")) != priority:
                    continue
                if status and str(request.get("Status")) != status:
                    continue
                if test_id and not any(_id_key(item) == _id_key(test_id) for item in request.get("Test_IDs", [])):
                    continue
                enriched = _enrich_request(workbook, request)
                if technician_id and not any(_id_key(sample.get("Assigned_Technician_ID")) == _id_key(technician_id)
                                             for sample in enriched["Samples"]):
                    continue
                if query:
                    haystack = " ".join(str(enriched.get(key) or "") for key in (
                        "Lab_Request_ID", "Patient_ID", "Patient_Name", "Referring_Doctor_ID",
                        "Doctor_Name", "Priority", "Status", "Requested_By",
                    ) + ("Test_Names",))
                    haystack += " " + " ".join(str(sample.get("Assigned_Technician_ID") or "") for sample in enriched["Samples"])
                    if query.casefold() not in haystack.casefold():
                        continue
                output.append(enriched)
            return sorted(output, key=lambda item: str(item.get("Requested_At") or ""), reverse=True)
        finally:
            workbook.close()


def get_request(request_id: str) -> dict[str, Any] | None:
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id)
            return _enrich_request(workbook, target) if target else None
        finally:
            workbook.close()


def get_summary() -> dict[str, int]:
    records = list_requests()
    return {
        "total_requests": len(records),
        "pending_requests": sum(item["Status"] == "Requested" for item in records),
        "samples_collected": sum(
            sample.get("Sample_Status") == "Collected"
            for item in records for sample in item.get("Samples", [])
        ),
        "tests_in_progress": sum(
            len(item.get("Test_IDs", [])) for item in records if item["Status"] == "In Progress"
        ),
        "completed_tests": sum(
            len(item.get("Test_IDs", [])) for item in records if item["Status"] == "Report Released"
        ),
        "reports_awaiting_verification": sum(item["Status"] == "Results Entered" for item in records),
    }


def create_request(data: dict[str, Any]) -> dict[str, Any]:
    patient_id = str(data.get("Patient_ID") or "").strip()
    doctor_id = str(data.get("Referring_Doctor_ID") or "").strip()
    test_ids = data.get("Test_IDs")
    priority = str(data.get("Priority") or "Routine").strip()
    actor = str(data.get("Requested_By") or "Front Desk").strip()
    if not patient_id or patient_store.get_patient(patient_id) is None:
        raise ValueError(f"Unknown Patient_ID: {patient_id or '(blank)'}.")
    if not doctor_id:
        raise ValueError("Referring_Doctor_ID is required.")
    _get_staff(doctor_id, {"Doctor"})
    if priority not in PRIORITIES:
        raise ValueError(f"Priority must be one of: {', '.join(sorted(PRIORITIES))}.")
    if not isinstance(test_ids, list) or not test_ids:
        raise ValueError("At least one Test_ID must be selected.")
    if len({_id_key(item) for item in test_ids}) != len(test_ids):
        raise ValueError("Duplicate tests are not allowed in one request.")
    appointment_id = str(data.get("Appointment_ID") or "").strip() or None
    if appointment_id:
        linked = appointment_store.get_appointment(appointment_id)
        if linked is None:
            raise ValueError(f"Unknown Appointment_ID: {appointment_id}.")
        if _id_key(linked.get("Patient_ID")) != _id_key(patient_id):
            raise ValueError("Appointment_ID belongs to a different patient.")
        if _id_key(linked.get("Doctor_ID")) != _id_key(doctor_id):
            raise ValueError("The referring doctor must match the linked appointment doctor.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            tests = _get_catalogue(workbook)
            for test_id in test_ids:
                test = _lookup(tests, "Test_ID", test_id)
                if not test or not test.get("Active"):
                    raise ValueError(f"Test_ID {test_id} is unknown or inactive.")
                if not any(_id_key(item.get("Test_ID")) == _id_key(test_id) for item in _get_parameters(workbook)):
                    raise ValueError(f"Test {test_id} has no configured parameters.")
            records = _read_sheet(workbook, REQUESTS_SHEET)
            request_id = _next_id("LAB", [row.get("Lab_Request_ID") for row in records])
            now = _hospital_now().replace(microsecond=0).isoformat(sep=" ")
            row = {
                "Lab_Request_ID": request_id,
                "Patient_ID": patient_id,
                "Referring_Doctor_ID": doctor_id,
                "Appointment_ID": appointment_id,
                "Test_IDs_JSON": json.dumps(test_ids),
                "Priority": priority,
                "Requested_At": now,
                "Requested_By": actor or "Front Desk",
                "Status": "Requested",
                "Verified_By": None,
                "Verified_At": None,
                "Report_Released_At": None,
                "Report_Version": 1,
                "Is_Amended": False,
            }
            _append_dict(workbook[REQUESTS_SHEET], REQUEST_HEADERS, row)
            _add_audit(workbook, request_id, "Request", request_id, "Requested", actor or "Front Desk", {"Test_IDs": test_ids, "Priority": priority})
            _save_workbook(workbook)
            request = _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id)
            return _enrich_request(workbook, request)
        finally:
            workbook.close()


def _request_target(workbook: Any, request_id: str) -> tuple[int, dict[str, Any]] | None:
    for row_number, row in enumerate(_read_sheet(workbook, REQUESTS_SHEET), start=2):
        if _id_key(row.get("Lab_Request_ID")) == _id_key(request_id):
            return row_number, row
    return None


def collect_samples(request_id: str, *, collected_by: str, assigned_technician_id: str,
                    test_ids: list[str] | None = None, collection_time: datetime | str | None = None) -> dict[str, Any] | None:
    collected_by = str(collected_by or "").strip()
    tech_id = str(assigned_technician_id or "").strip()
    if not collected_by or not tech_id:
        raise ValueError("Collected_By and Assigned_Technician_ID are required.")
    now = _parse_datetime(collection_time, "Collection_Time", default_now=True)
    collector = _get_staff(collected_by, {"Lab Technician", "Administrator"})
    technician = _get_staff(tech_id, {"Lab Technician"})
    if str(collector.get("Role")).casefold() == "lab technician" and not _is_on_duty(collected_by, now):
        raise ValueError("The collecting technician is not assigned to duty at the collection time.")
    if not _is_on_duty(tech_id, now):
        raise ValueError("The assigned technician is not on duty at the collection time.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if target is None:
                return None
            row_number, request = target
            if request["Status"] not in {"Requested", "Sample Rejected", "Recollection Required", "Sample Collected"}:
                raise ValueError(f"Samples cannot be collected while request status is {request['Status']}.")
            requested_tests = request.get("Test_IDs", [])
            selected = test_ids or requested_tests
            if len({_id_key(item) for item in selected}) != len(selected):
                raise ValueError("Duplicate tests are not allowed in one sample collection action.")
            if any(not any(_id_key(item) == _id_key(test) for item in requested_tests) for test in selected):
                raise ValueError("A selected test is not part of this laboratory request.")
            samples = _read_sheet(workbook, SAMPLES_SHEET)
            tests = _get_catalogue(workbook)
            created = []
            for test_id in selected:
                active_sample = next((sample for sample in reversed(samples)
                    if _id_key(sample.get("Lab_Request_ID")) == _id_key(request_id)
                    and _id_key(sample.get("Test_ID")) == _id_key(test_id)
                    and sample.get("Sample_Status") == "Collected"), None)
                if active_sample:
                    continue
                test = _lookup(tests, "Test_ID", test_id)
                if not test:
                    raise ValueError(f"Test_ID {test_id} is no longer configured.")
                last_sample = next((sample for sample in reversed(samples)
                    if _id_key(sample.get("Lab_Request_ID")) == _id_key(request_id)
                    and _id_key(sample.get("Test_ID")) == _id_key(test_id)), None)
                if last_sample and last_sample.get("Sample_Status") != "Sample Rejected":
                    raise ValueError(f"A sample for test {test_id} has already been collected.")
                sample_id = _next_id("SMP", [sample.get("Sample_ID") for sample in samples] + [item["Sample_ID"] for item in created])
                sample_row = {
                    "Sample_ID": sample_id,
                    "Lab_Request_ID": request_id,
                    "Test_ID": test_id,
                    "Sample_Type": test.get("Sample_Type"),
                    "Sample_Status": "Collected",
                    "Collection_Time": now.isoformat(sep=" "),
                    "Collected_By": collected_by,
                    "Assigned_Technician_ID": technician["Staff_ID"],
                    "Rejection_Reason": None,
                    "Recollection_Of": last_sample.get("Sample_ID") if last_sample else None,
                }
                created.append(sample_row)
            if not created:
                raise ValueError("No new samples were collected; samples already exist for the selected tests.")
            for sample_row in created:
                _append_dict(workbook[SAMPLES_SHEET], SAMPLE_HEADERS, sample_row)
                _add_audit(workbook, request_id, "Sample", sample_row["Sample_ID"], "Sample Collected", collected_by,
                           {"Test_ID": sample_row["Test_ID"], "Assigned_Technician_ID": technician["Staff_ID"], "Collection_Time": sample_row["Collection_Time"]})
            _set_request_cell(workbook, row_number, "Status", "Sample Collected")
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def _set_request_cell(workbook: Any, row_number: int, field: str, value: Any) -> None:
    workbook[REQUESTS_SHEET].cell(row=row_number, column=REQUEST_HEADERS.index(field) + 1, value=value)


def reject_sample(sample_id: str, *, rejected_by: str, reason: str) -> dict[str, Any] | None:
    actor = _get_staff(str(rejected_by or ""), {"Lab Technician", "Administrator"})
    if str(actor.get("Role")).casefold() == "lab technician" and not _is_on_duty(str(actor["Staff_ID"]), _hospital_now()):
        raise ValueError("The rejecting technician is not on duty now.")
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("Sample rejection reason is required.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            samples = _read_sheet(workbook, SAMPLES_SHEET)
            target = next(((i, sample) for i, sample in enumerate(samples, start=2)
                           if _id_key(sample.get("Sample_ID")) == _id_key(sample_id)), None)
            if target is None:
                return None
            row_number, sample = target
            if sample.get("Sample_Status") != "Collected":
                raise ValueError("Only a collected sample can be rejected.")
            req = _request_target(workbook, sample["Lab_Request_ID"])
            if not req:
                raise ValueError("Sample is not linked to a valid laboratory request.")
            req_row, request = req
            if request.get("Status") not in {"Requested", "Sample Collected", "Sample Rejected", "Recollection Required"}:
                raise ValueError("Samples cannot be rejected after processing or result entry has begun.")
            sample_sheet = workbook[SAMPLES_SHEET]
            sample_sheet.cell(row=row_number, column=SAMPLE_HEADERS.index("Sample_Status") + 1, value="Sample Rejected")
            sample_sheet.cell(row=row_number, column=SAMPLE_HEADERS.index("Rejection_Reason") + 1, value=reason)
            _set_request_cell(workbook, req_row, "Status", "Recollection Required")
            _add_audit(workbook, sample["Lab_Request_ID"], "Sample", sample_id, "Sample Rejected", actor["Staff_ID"], {"Reason": reason})
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", sample["Lab_Request_ID"]))
        finally:
            workbook.close()


def start_processing(request_id: str, *, technician_id: str) -> dict[str, Any] | None:
    actor = _get_staff(technician_id, {"Lab Technician"})
    if not _is_on_duty(technician_id, _hospital_now()):
        raise ValueError("Technician is not on duty now.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if not target:
                return None
            row_number, request = target
            if request["Status"] != "Sample Collected":
                raise ValueError("Only requests with collected samples can move to In Progress.")
            _set_request_cell(workbook, row_number, "Status", "In Progress")
            _add_audit(workbook, request_id, "Request", request_id, "In Progress", actor["Staff_ID"])
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def _numeric_flag(value: str, parameter: dict[str, Any]) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{parameter['Parameter_Name']} requires a numeric result.") from error
    if not math.isfinite(number):
        raise ValueError("Numeric results must be finite.")
    low = float(parameter["Reference_Low"])
    high = float(parameter["Reference_High"])
    return "Low" if number < low else "High" if number > high else "Within Range"


def enter_results(request_id: str, *, entered_by: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    actor = _get_staff(str(entered_by or ""), {"Lab Technician", "Administrator"})
    if str(actor.get("Role")).casefold() == "lab technician" and not _is_on_duty(entered_by, _hospital_now()):
        raise ValueError("Technician is not on duty now.")
    if not isinstance(results, list):
        raise ValueError("Results must be supplied as a list of parameter values.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if not target:
                return None
            row_number, request = target
            if request["Status"] != "In Progress":
                raise ValueError("Results can only be entered for requests in In Progress status.")
            params = _get_parameters(workbook)
            samples = _read_sheet(workbook, SAMPLES_SHEET)
            results_existing = _read_sheet(workbook, RESULTS_SHEET)
            active_samples = {}
            for test_id in request.get("Test_IDs", []):
                candidate = next((sample for sample in reversed(samples)
                    if _id_key(sample.get("Lab_Request_ID")) == _id_key(request_id)
                    and _id_key(sample.get("Test_ID")) == _id_key(test_id)
                    and sample.get("Sample_Status") == "Collected"), None)
                if not candidate:
                    raise ValueError(f"Test {test_id} needs an accepted collected sample before result entry.")
                active_samples[_id_key(test_id)] = candidate
            expected = {_id_key(test_id) + "|" + _id_key(param.get("Parameter_ID")): (test_id, param)
                        for test_id in request.get("Test_IDs", []) for param in params
                        if _id_key(param.get("Test_ID")) == _id_key(test_id)}
            supplied = {}
            for item in results:
                key = _id_key(item.get("Test_ID")) + "|" + _id_key(item.get("Parameter_ID"))
                if key not in expected:
                    raise ValueError("A result references a parameter not requested for this lab request.")
                if key in supplied:
                    raise ValueError("Duplicate result entries are not allowed.")
                supplied[key] = item
            missing = set(expected) - set(supplied)
            if missing:
                names = [expected[key][1]["Parameter_Name"] for key in sorted(missing)]
                raise ValueError("Missing required parameters: " + ", ".join(names) + ".")
            for key in supplied:
                test_id, parameter = expected[key]
                if any(_id_key(old.get("Lab_Request_ID")) == _id_key(request_id)
                       and _id_key(old.get("Test_ID")) == _id_key(test_id)
                       and _id_key(old.get("Parameter_ID")) == _id_key(parameter["Parameter_ID"])
                       and not old.get("Superseded") for old in results_existing):
                    raise ValueError(f"A result already exists for {parameter['Parameter_Name']}; use the correction endpoint.")
            created = []
            for key, item in supplied.items():
                test_id, parameter = expected[key]
                value = str(item.get("Result_Value") or "").strip()
                if not value:
                    raise ValueError(f"Result_Value is required for {parameter['Parameter_Name']}.")
                if parameter["Data_Type"] == "Numeric":
                    flag = _numeric_flag(value, parameter)
                    ref = f"{parameter['Reference_Low']}–{parameter['Reference_High']}"
                else:
                    flag = "Not Applicable"
                    ref = str(parameter.get("Qualitative_Reference") or "")
                sample = active_samples[_id_key(test_id)]
                result_id = _next_id("RES", [old.get("Result_ID") for old in results_existing] + [row["Result_ID"] for row in created])
                created.append({
                    "Result_ID": result_id,
                    "Lab_Request_ID": request_id,
                    "Sample_ID": sample["Sample_ID"],
                    "Test_ID": test_id,
                    "Parameter_ID": parameter["Parameter_ID"],
                    "Parameter_Name": parameter["Parameter_Name"],
                    "Result_Value": value,
                    "Unit": parameter.get("Unit"),
                    "Reference_Range": ref,
                    "Flag": flag,
                    "Observation": str(item.get("Observation") or "").strip(),
                    "Entered_By": actor["Staff_ID"],
                    "Entered_At": _hospital_now().replace(microsecond=0).isoformat(sep=" "),
                    "Superseded": False,
                    "Amends_Result_ID": None,
                })
            for result in created:
                _append_dict(workbook[RESULTS_SHEET], RESULT_HEADERS, result)
            _set_request_cell(workbook, row_number, "Status", "Results Entered")
            _add_audit(workbook, request_id, "Results", request_id, "Results Entered", actor["Staff_ID"], {"Result_IDs": [r["Result_ID"] for r in created]})
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def correct_result(result_id: str, *, corrected_by: str, result_value: str,
                   observation: str | None = None, correction_reason: str) -> dict[str, Any] | None:
    actor = _get_staff(str(corrected_by or ""), {"Lab Technician", "Administrator"})
    if str(actor.get("Role")).casefold() == "lab technician" and not _is_on_duty(str(actor["Staff_ID"]), _hospital_now()):
        raise ValueError("The correcting technician is not on duty now.")
    reason = str(correction_reason or "").strip()
    if not reason:
        raise ValueError("Correction_Reason is required.")
    value = str(result_value or "").strip()
    if not value:
        raise ValueError("Result_Value is required.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            all_results = _read_sheet(workbook, RESULTS_SHEET)
            target = next(((i, row) for i, row in enumerate(all_results, start=2)
                           if _id_key(row.get("Result_ID")) == _id_key(result_id)), None)
            if target is None:
                return None
            row_number, old = target
            if old.get("Superseded"):
                raise ValueError("Superseded result records cannot be corrected again.")
            req_target = _request_target(workbook, old["Lab_Request_ID"])
            if not req_target:
                raise ValueError("The result is not linked to a valid laboratory request.")
            req_row, request = req_target
            if request["Status"] not in {"Results Entered", "Verified", "Report Released"}:
                raise ValueError("Results can only be corrected after entry and before cancellation.")
            parameter = _lookup(_get_parameters(workbook), "Parameter_ID", old["Parameter_ID"])
            if not parameter:
                raise ValueError("The configured parameter for this result no longer exists.")
            if parameter["Data_Type"] == "Numeric":
                flag = _numeric_flag(value, parameter)
                ref = f"{parameter['Reference_Low']}–{parameter['Reference_High']}"
            else:
                flag = "Not Applicable"
                ref = str(parameter.get("Qualitative_Reference") or "")
            workbook[RESULTS_SHEET].cell(row=row_number, column=RESULT_HEADERS.index("Superseded") + 1, value=True)
            new_id = _next_id("RES", [row.get("Result_ID") for row in all_results])
            new_result = {**old, "Result_ID": new_id, "Result_Value": value,
                          "Flag": flag, "Reference_Range": ref,
                          "Observation": str(observation or "").strip(),
                          "Entered_By": actor["Staff_ID"],
                          "Entered_At": _hospital_now().replace(microsecond=0).isoformat(sep=" "),
                          "Superseded": False, "Amends_Result_ID": old["Result_ID"]}
            _append_dict(workbook[RESULTS_SHEET], RESULT_HEADERS, new_result)
            _set_request_cell(workbook, req_row, "Status", "Results Entered")
            _set_request_cell(workbook, req_row, "Verified_By", None)
            _set_request_cell(workbook, req_row, "Verified_At", None)
            _set_request_cell(workbook, req_row, "Report_Released_At", None)
            _set_request_cell(workbook, req_row, "Report_Version", int(request.get("Report_Version") or 1) + 1)
            _set_request_cell(workbook, req_row, "Is_Amended", True)
            action = "Released Result Amended; Reverification Required" if request["Status"] == "Report Released" else "Result Corrected"
            _add_audit(workbook, request["Lab_Request_ID"], "Result", new_id, action, actor["Staff_ID"], {
                "Supersedes_Result_ID": old["Result_ID"], "Correction_Reason": reason,
                "Previous_Report_Version": request.get("Report_Version"),
                "New_Report_Version": int(request.get("Report_Version") or 1) + 1,
            })
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request["Lab_Request_ID"]))
        finally:
            workbook.close()


def verify_results(request_id: str, *, verified_by: str, verification_note: str = "") -> dict[str, Any] | None:
    actor = _get_staff(str(verified_by or ""), {"Doctor", "Lab Technician", "Administrator"})
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if not target:
                return None
            row_number, request = target
            if request["Status"] != "Results Entered":
                raise ValueError("Only requests with Results Entered can be verified.")
            current_results = [r for r in _read_sheet(workbook, RESULTS_SHEET)
                               if _id_key(r.get("Lab_Request_ID")) == _id_key(request_id) and not r.get("Superseded")]
            if not current_results:
                raise ValueError("There are no current results to verify.")
            if any(_id_key(result.get("Entered_By")) == _id_key(actor["Staff_ID"]) for result in current_results):
                raise ValueError("The verifier must be a different staff member from the result entrant.")
            now = _hospital_now().replace(microsecond=0).isoformat(sep=" ")
            _set_request_cell(workbook, row_number, "Status", "Verified")
            _set_request_cell(workbook, row_number, "Verified_By", actor["Staff_ID"])
            _set_request_cell(workbook, row_number, "Verified_At", now)
            _add_audit(workbook, request_id, "Report", request_id, "Verified", actor["Staff_ID"], {"Verification_Note": verification_note})
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def release_report(request_id: str, *, released_by: str) -> dict[str, Any] | None:
    actor = _get_staff(str(released_by or ""), {"Doctor", "Administrator"})
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if not target:
                return None
            row_number, request = target
            try:
                import settings_store
                verification_required = settings_store.get_settings()["laboratory"]["requireVerification"]
            except (ImportError, OSError, ValueError, KeyError):
                verification_required = True
            if verification_required and (request["Status"] != "Verified" or not request.get("Verified_By")):
                raise ValueError("Report release is permitted only after verification.")
            if not verification_required and request["Status"] not in {"Results Entered", "Verified"}:
                raise ValueError("Report release requires entered results.")
            now = _hospital_now().replace(microsecond=0).isoformat(sep=" ")
            _set_request_cell(workbook, row_number, "Status", "Report Released")
            _set_request_cell(workbook, row_number, "Report_Released_At", now)
            _add_audit(workbook, request_id, "Report", request_id, "Report Released", actor["Staff_ID"], {
                "Report_Version": request.get("Report_Version", 1), "Verified_By": request.get("Verified_By"),
                "Verification_Required": verification_required})
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def cancel_request(request_id: str, *, cancelled_by: str, reason: str) -> dict[str, Any] | None:
    actor = _get_staff(str(cancelled_by or ""), {"Doctor", "Lab Technician", "Administrator", "Receptionist"})
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("Cancellation reason is required.")
    with _file_lock:
        workbook = _open_workbook()
        try:
            target = _request_target(workbook, request_id)
            if not target:
                return None
            row_number, request = target
            if request["Status"] in {"Cancelled", "Report Released"}:
                raise ValueError(f"A request with status {request['Status']} cannot be cancelled.")
            _set_request_cell(workbook, row_number, "Status", "Cancelled")
            _add_audit(workbook, request_id, "Request", request_id, "Cancelled", actor["Staff_ID"], {"Reason": reason})
            _save_workbook(workbook)
            return _enrich_request(workbook, _lookup(_read_sheet(workbook, REQUESTS_SHEET), "Lab_Request_ID", request_id))
        finally:
            workbook.close()


def get_patient_history(patient_id: str) -> list[dict[str, Any]]:
    if patient_store.get_patient(patient_id) is None:
        raise ValueError(f"Unknown Patient_ID: {patient_id}.")
    return list_requests(patient_id=patient_id)


def _is_structured_question(question: str) -> bool:
    query = question.casefold()
    data_terms = ("lab test", "test result", "test history", "lab history", "result", "reference range",
                  "pending test", "pending lab", "report available", "report status",
                  "test status", "technician availability", "lab technician", "released report", "lab report", "laboratory report",
                  "my results", "my test", "cbc result", "blood test result")
    return any(term in query for term in data_terms)


def is_laboratory_knowledge_question(question: str) -> bool:
    query = str(question or "").casefold()
    markers = ("prepar", "fasting", "before my test", "before the test", "specimen",
               "sample collection rule", "laboratory rule", "lab rule", "laboratory policy",
               "lab policy", "laboratory timing", "lab timing", "hospital policy")
    return any(marker in query for marker in markers)


def _catalogue_reference_answer(query: str) -> str:
    catalogue = list_catalogue(active_only=False)
    words = [word for word in re.findall(r"[a-z0-9]+", query) if len(word) >= 4]
    matched = [test for test in catalogue if
               _id_key(test.get("Test_ID")) in query
               or _id_key(test.get("Test_Name")) in query
               or any(word in str(test.get("Test_Name") or "").casefold() for word in words)]
    if not matched:
        return "I could not identify a test in the catalogue. Name the test to see its configured reference range. Seeded ranges are demonstration data."
    lines = []
    for test in matched:
        lines.append(f"{test['Test_Name']}:")
        for parameter in test.get("Parameters", []):
            reference = (f"{parameter['Reference_Low']}–{parameter['Reference_High']} {parameter.get('Unit') or ''}"
                         if parameter.get("Data_Type") == "Numeric"
                         else str(parameter.get("Qualitative_Reference") or ""))
            lines.append(f"{parameter['Parameter_Name']}: {reference}")
    return "Configured catalogue ranges (seeded values are demonstrations):\n" + "\n".join(lines)


def answer_structured_question(question: str, *, patient_id: str | None = None) -> dict[str, Any] | None:
    """Answer record questions only from workbook data, never from the LLM."""
    if not _is_structured_question(question):
        return None
    q = question.casefold()
    if any(term in q for term in ("book", "cancel", "verify", "release", "change", "correct", "edit")):
        answer = "I can look up laboratory records here, but I cannot create, change, verify, cancel, or release a lab record in chat. Use the Laboratory workflow and confirm the action there."
        return {"answer": answer, "sources": [], "warnings": [], "validation_status": "structured"}
    if "technician availability" in q or "lab technician" in q:
        now = _hospital_now().replace(second=0, microsecond=0)
        availability = list_technician_availability(now.date(), now.time())
        available = [item for item in availability if item["On_Duty"]]
        answer = ("On-duty laboratory technicians now: " + ", ".join(f"{i['Full_Name']} ({i['Staff_ID']})" for i in available)
                  if available else "No laboratory technician is marked on duty now in the duty roster.")
        return {"answer": answer, "sources": [], "warnings": [], "validation_status": "structured"}
    if "reference range" in q or "reference ranges" in q:
        return {"answer": _catalogue_reference_answer(q), "sources": [], "warnings": [], "validation_status": "structured"}
    if not patient_id:
        return {"answer": "Select a patient record to look up laboratory history, results, or report availability.",
                "sources": [], "warnings": [], "validation_status": "structured"}
    records = get_patient_history(patient_id)
    if any(term in q for term in ("result", "report available", "released report")):
        released = [item for item in records if item.get("Status") == "Report Released"]
        verified = [item for item in records if item.get("Status") == "Verified"]
        if "report available" in q or "report status" in q:
            if released:
                answer = "Released laboratory report(s): " + ", ".join(
                    f"{item['Lab_Request_ID']} (version {item['Report_Version']}, released {item['Report_Released_At']})"
                    for item in released
                )
            elif verified:
                answer = "Results have been verified, but no laboratory report has been released yet."
            else:
                answer = "There is no released laboratory report for this patient in the current records."
        else:
            available = released + [item for item in verified if item not in released]
            if not available:
                answer = "There are no verified results for this patient in the current records. Unverified values are not shared through the assistant."
            else:
                lines = []
                for record in available:
                    lines.append(f"{record['Lab_Request_ID']} (status {record['Status']}, report v{record['Report_Version']}):")
                    for result in record["Results"]:
                        lines.append(f"{result['Parameter_Name']}: {result['Result_Value']} {result.get('Unit') or ''} | reference {result['Reference_Range']} | flag {result['Flag']}")
                answer = "Verified laboratory data only:\n" + "\n".join(lines) + "\nThese stored values are not a diagnosis or treatment recommendation."
    elif "pending" in q:
        pending = [item for item in records if item.get("Status") not in {"Report Released", "Cancelled"}]
        lines = [f"{item['Lab_Request_ID']}: {', '.join(item['Test_Names'])} — {item['Status']} (priority {item['Priority']})"
                 for item in pending]
        answer = "Pending laboratory tests:\n" + "\n".join(lines) if lines else "There are no pending laboratory tests for this patient."
    else:
        lines = [f"{item['Lab_Request_ID']}: {', '.join(item['Test_Names'])} — {item['Status']} (priority {item['Priority']})"
                 for item in records]
        answer = "Patient laboratory history:\n" + "\n".join(lines) if lines else "No laboratory requests are recorded for this patient."
    return {"answer": answer, "sources": [], "warnings": [], "validation_status": "structured"}


def get_report_pdf(request_id: str) -> bytes | None:
    request = get_request(request_id)
    if not request:
        return None
    if request.get("Status") != "Report Released":
        raise ValueError("A PDF report is available only after verification (when required) and report release.")
    try:
        import settings_store
        report_settings = settings_store.get_settings()
        hospital = report_settings["general"]
        lab_config = report_settings["laboratory"]
    except (ImportError, OSError, ValueError, KeyError):
        hospital = {"hospitalName": "MediCare Hospital"}
        lab_config = {"reportHeader": "LABORATORY REPORT", "reportFooter": ""}

    def report_datetime(value: Any) -> str:
        if not value:
            return "Not recorded"
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return str(value)
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        date_format = hospital.get("dateFormat", "DD/MM/YYYY")
        rendered_date = (parsed.strftime("%m/%d/%Y") if date_format == "MM/DD/YYYY"
                         else parsed.strftime("%Y-%m-%d") if date_format == "YYYY-MM-DD"
                         else parsed.strftime("%d/%m/%Y"))
        return f"{rendered_date} {parsed.strftime('%H:%M')}"
    patient = patient_store.get_patient(str(request["Patient_ID"])) or {}
    verifier = staff_store.get_staff(str(request.get("Verified_By") or "")) or {}
    doctor = staff_store.get_staff(str(request.get("Referring_Doctor_ID") or "")) or {}
    samples_by_test = {_id_key(sample.get("Test_ID")): sample for sample in request["Samples"] if sample.get("Sample_Status") == "Collected"}
    lines = [
        str(hospital.get("hospitalName") or "MediCare Hospital"),
        str(lab_config.get("reportHeader") or "LABORATORY REPORT"),
        str(hospital.get("address") or ""),
        " | ".join(value for value in (str(hospital.get("email") or ""), str(hospital.get("contactNumber") or "")) if value),
        f"Time zone: {hospital.get('timeZone', 'Asia/Kolkata')}",
        f"Request: {request['Lab_Request_ID']}    Report version: {request['Report_Version']}" + ("    AMENDED" if request.get("Is_Amended") else ""),
        f"Patient: {patient.get('Full_Name', 'Unknown')}    Patient ID: {request['Patient_ID']}",
        f"Referring doctor: {doctor.get('Full_Name', request['Referring_Doctor_ID'])} ({request['Referring_Doctor_ID']})",
        f"Requested: {report_datetime(request['Requested_At'])}    Priority: {request['Priority']}",
        f"Sample collection: {', '.join(sorted({report_datetime(s.get('Collection_Time')) for s in samples_by_test.values()})) or 'Not recorded'}",
        (f"Verified by: {verifier.get('Full_Name', request.get('Verified_By'))} ({request.get('Verified_By')}) at {report_datetime(request.get('Verified_At'))}"
         if request.get("Verified_By") else "Verification: Not required by current laboratory policy"),
        f"Released at: {report_datetime(request.get('Report_Released_At'))}",
        "DEMONSTRATION DATA: Seeded prices and reference ranges are examples; verify local laboratory-approved ranges.",
        "",
    ]
    test_map = {_id_key(test.get("Test_ID")): test for test in request["Tests"]}
    for test_id in request["Test_IDs"]:
        test = test_map.get(_id_key(test_id), {})
        sample = samples_by_test.get(_id_key(test_id), {})
        lines.extend([f"{test.get('Test_Name', test_id)} | Sample: {sample.get('Sample_Type', '—')} | Collected: {sample.get('Collection_Time', '—')}",
                      "Parameter | Result | Unit | Reference | Flag"])
        for result in request["Results"]:
            if _id_key(result.get("Test_ID")) != _id_key(test_id):
                continue
            lines.append(f"{result['Parameter_Name']} | {result['Result_Value']} | {result.get('Unit') or '—'} | {result['Reference_Range']} | {result['Flag']}")
            if result.get("Observation"):
                lines.append("Observation: " + result["Observation"])
        lines.append("")
    lines.append(str(lab_config.get("reportFooter") or "This report presents laboratory data only and does not provide a diagnosis or treatment recommendation."))
    return _render_pdf(lines, _prepare_report_logo(str(hospital.get("logoDataUrl") or "")))


def _prepare_report_logo(data_url: str) -> dict[str, Any] | None:
    """Convert a configured JPEG or non-interlaced RGB/grayscale PNG into a PDF image stream."""
    if not data_url.startswith("data:image/") or "," not in data_url:
        return None
    header, encoded = data_url.split(",", 1)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error):
        return None
    if len(raw) > 512 * 1024:
        return None
    if "image/jpeg" in header:
        offset = 2
        while offset + 9 < len(raw) and raw[offset] == 0xFF:
            marker = raw[offset + 1]
            offset += 2
            if marker in {0xD8, 0xD9}:
                continue
            if offset + 2 > len(raw):
                break
            segment_length = int.from_bytes(raw[offset:offset + 2], "big")
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF} and offset + 7 <= len(raw):
                height = int.from_bytes(raw[offset + 3:offset + 5], "big")
                width = int.from_bytes(raw[offset + 5:offset + 7], "big")
                components = raw[offset + 7]
                if 0 < width <= 4096 and 0 < height <= 4096 and components == 3:
                    return {"bytes": raw, "width": width, "height": height, "filter": "DCTDecode", "colors": 3, "color_space": "DeviceRGB"}
                return None
            if segment_length < 2:
                break
            offset += segment_length
        return None
    if "image/png" not in header or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    offset = 8
    image_data = bytearray()
    width = height = bit_depth = color_type = interlace = None
    while offset + 12 <= len(raw):
        length = int.from_bytes(raw[offset:offset + 4], "big")
        kind = raw[offset + 4:offset + 8]
        payload = raw[offset + 8:offset + 8 + length]
        if len(payload) != length:
            return None
        if kind == b"IHDR" and length == 13:
            width = int.from_bytes(payload[:4], "big")
            height = int.from_bytes(payload[4:8], "big")
            bit_depth, color_type, interlace = payload[8], payload[9], payload[12]
        elif kind == b"IDAT":
            image_data.extend(payload)
        elif kind == b"IEND":
            break
        offset += 12 + length
    if not width or not height or width > 4096 or height > 4096 or bit_depth != 8 or interlace != 0 or color_type not in {0, 2} or not image_data:
        return None
    colors = 3 if color_type == 2 else 1
    return {"bytes": bytes(image_data), "width": width, "height": height, "filter": "FlateDecode", "colors": colors,
            "color_space": "DeviceRGB" if colors == 3 else "DeviceGray"}


def _pdf_escape(text: str) -> bytes:
    safe = str(text).encode("latin-1", errors="replace").decode("latin-1")
    safe = safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return safe.encode("latin-1")


def _render_pdf(lines: list[str], logo: dict[str, Any] | None = None) -> bytes:
    wrapped = []
    for line in lines:
        value = str(line)
        wrapped.extend([value[i:i + 100] for i in range(0, max(len(value), 1), 100)])
    pages = [wrapped[i:i + 48] for i in range(0, len(wrapped), 48)] or [[]]
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_ids = [4 + 2 * index for index in range(len(pages))]
    kids = b" ".join(f"{page_id} 0 R".encode() for page_id in page_ids)
    objects.append(b"<< /Type /Pages /Kids [" + kids + f"] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    logo_id = 4 + 2 * len(pages) if logo else None
    if logo:
        scale = min(72 / logo["width"], 45 / logo["height"])
        image_width, image_height = logo["width"] * scale, logo["height"] * scale
        commands_for_logo = f"q {image_width:.2f} 0 0 {image_height:.2f} {535 - image_width:.2f} 742 cm /HospitalLogo Do Q".encode()
    else:
        commands_for_logo = None
    for index, page in enumerate(pages):
        page_id = 4 + 2 * index
        content_id = page_id + 1
        commands = ([commands_for_logo] if commands_for_logo else []) + [b"BT /F1 9 Tf 40 755 Td 12 TL"]
        for line in page:
            commands.append(b"(" + _pdf_escape(line) + b") Tj T*")
        commands.append(b"ET")
        content = b"\n".join(commands)
        xobject_resource = f" /XObject << /HospitalLogo {logo_id} 0 R >>" if logo_id else ""
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >>{xobject_resource} >> /Contents {content_id} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    if logo:
        if logo["filter"] == "FlateDecode":
            decode_parameters = f" /DecodeParms << /Predictor 15 /Colors {logo['colors']} /BitsPerComponent 8 /Columns {logo['width']} >>"
        else:
            decode_parameters = ""
        objects.append(
            f"<< /Type /XObject /Subtype /Image /Width {logo['width']} /Height {logo['height']} "
            f"/ColorSpace /{logo['color_space']} /BitsPerComponent 8 /Filter /{logo['filter']}{decode_parameters} "
            f"/Length {len(logo['bytes'])} >>\nstream\n".encode() + logo["bytes"] + b"\nendstream"
        )
    output = bytearray(b"%PDF-1.4\n% MediCare laboratory report\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(output)

