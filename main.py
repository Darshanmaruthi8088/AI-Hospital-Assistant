from datetime import date, datetime, time, timedelta
from urllib.error import URLError
from typing import Literal
import re

from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile, File, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

import patient_store
import staff_store
import appointment_store
import lab_store
import rag_engine
import settings_store
from rag_engine import answer_patient_question, answer_question

app = FastAPI(
    title="AI Hospital Information Assistant",
    description=(
        "Hospital information API with Excel-backed patient, staff, appointment and laboratory workflows. "
        "Laboratory role checks are demonstration workflow validation, not authentication or security enforcement."
    ),
    version="1.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QuestionRequest(BaseModel):
    question: str = Field(..., min_length=1)
    patient_id: str | None = Field(default=None, min_length=1)


class SettingsGeneralRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospitalName: str = Field(..., min_length=1, max_length=120)
    logoDataUrl: str = Field(default="", max_length=700000)
    address: str = Field(default="", max_length=500)
    email: str = Field(default="", max_length=254)
    contactNumber: str = Field(default="", max_length=40)
    timeZone: Literal["Asia/Kolkata", "UTC", "Asia/Dubai", "Europe/London", "America/New_York", "America/Los_Angeles", "Asia/Singapore"]
    language: str = Field(default="English", min_length=1, max_length=40)
    dateFormat: Literal["DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"]


class SettingsAppearanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark", "system"]
    accentColor: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    fontSize: Literal["small", "medium", "large"]


class SettingsAppointmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slotDurationMinutes: Literal[15, 20, 30, 45, 60]
    tokenReset: Literal["daily", "never"]
    tokenScope: Literal["doctor", "hospital"]
    tokenStartNumber: int = Field(..., ge=1, le=9999)
    bookingLimitDays: int = Field(..., ge=1, le=365)
    cancellationCutoffHours: int = Field(..., ge=0, le=168)


class SettingsLaboratoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reportHeader: str = Field(..., max_length=300)
    reportFooter: str = Field(..., max_length=2000)
    requireVerification: bool


class SettingsAIRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ollamaModel: str = Field(..., min_length=1, max_length=120)
    retrievalChunkCount: int = Field(..., ge=1, le=10)
    distanceThreshold: float = Field(..., ge=0, le=2)


class SettingsNotificationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointmentReminders: bool
    pendingLabTests: bool
    labReportAvailability: bool
    staffDutyAlerts: bool
    attendanceAlerts: bool


class SettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    general: SettingsGeneralRequest
    appearance: SettingsAppearanceRequest
    appointments: SettingsAppointmentRequest
    laboratory: SettingsLaboratoryRequest
    ai: SettingsAIRequest
    notifications: SettingsNotificationsRequest


class SettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: SettingsPayload


class NotificationsReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notification_ids: list[str] = Field(..., min_length=1, max_length=100)


class PatientCreateRequest(BaseModel):
    Full_Name: str = Field(..., min_length=1, max_length=32767)
    Date_of_Birth: date | None = None
    Age: int | None = Field(default=None, ge=0, le=150)
    Gender: Literal["Female", "Male", "Other", "Prefer not to say"] | None = None
    Contact_Number: str | None = Field(default=None, max_length=32767)
    Address: str | None = Field(default=None, max_length=32767)
    Emergency_Contact_Name: str | None = Field(default=None, max_length=32767)
    Emergency_Contact_Number: str | None = Field(default=None, max_length=32767)
    Department: str | None = Field(default=None, max_length=32767)
    Doctor_Assigned: str | None = Field(default=None, max_length=32767)
    Registration_Date: date | None = None
    Visit_Type: Literal["OPD", "IPD", "Emergency", "Follow-up"] | None = None
    Record_Status: Literal["Active", "Discharged", "Inactive"] | None = None
    Notes: str | None = Field(default=None, max_length=32767)

    class Config:
        extra = "forbid"


class APIRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StaffFields(APIRequestModel):
    Full_Name: str | None = Field(default=None, max_length=32767)
    Role: str | None = Field(default=None, max_length=32767)
    Department: str | None = Field(default=None, max_length=32767)
    Contact_Number: str | None = Field(default=None, max_length=32767)
    Email: str | None = Field(default=None, max_length=32767)
    Employment_Status: str | None = Field(default=None, max_length=32767)
    Joining_Date: date | None = None
    Notes: str | None = Field(default=None, max_length=32767)


class StaffCreateRequest(StaffFields):
    Full_Name: str = Field(..., min_length=1, max_length=32767)


class StaffUpdateRequest(StaffFields):
    pass


class ShiftFields(APIRequestModel):
    Shift_Name: str | None = Field(default=None, max_length=32767)
    Start_Time: time | None = None
    End_Time: time | None = None
    Crosses_Midnight: str | None = Field(default=None, max_length=32767)
    Description: str | None = Field(default=None, max_length=32767)
    Shift_Status: str | None = Field(default=None, max_length=32767)


class ShiftCreateRequest(ShiftFields):
    Shift_Name: str = Field(..., min_length=1, max_length=32767)
    Start_Time: time
    End_Time: time
    Crosses_Midnight: str = Field(..., min_length=1, max_length=32767)


class ShiftUpdateRequest(ShiftFields):
    pass


class DutyAssignmentFields(APIRequestModel):
    Staff_ID: str | None = Field(default=None, max_length=32767)
    Duty_Date: date | None = None
    Shift_ID: str | None = Field(default=None, max_length=32767)
    Assigned_By: str | None = Field(default=None, max_length=32767)
    Assignment_Status: str | None = Field(default=None, max_length=32767)
    Notes: str | None = Field(default=None, max_length=32767)


class DutyAssignmentCreateRequest(DutyAssignmentFields):
    Staff_ID: str = Field(..., min_length=1, max_length=32767)
    Duty_Date: date
    Shift_ID: str = Field(..., min_length=1, max_length=32767)


class DutyAssignmentCancelRequest(APIRequestModel):
    Cancelled_By: str = Field(..., min_length=1, max_length=32767)
    Cancellation_Reason: str = Field(..., min_length=1, max_length=32767)


class AttendanceFields(APIRequestModel):
    Assignment_ID: str | None = Field(default=None, max_length=32767)
    Staff_ID: str | None = Field(default=None, max_length=32767)
    Duty_Date: date | None = None
    Check_In_DateTime: datetime | None = None
    Check_Out_DateTime: datetime | None = None
    Attendance_Status: str | None = Field(default=None, max_length=32767)
    Recorded_By: str | None = Field(default=None, max_length=32767)
    Correction_Reason: str | None = Field(default=None, max_length=32767)
    Notes: str | None = Field(default=None, max_length=32767)


class AttendanceCreateRequest(AttendanceFields):
    Assignment_ID: str = Field(..., min_length=1, max_length=32767)
    Attendance_Status: str = Field(..., min_length=1, max_length=32767)
    Recorded_By: str = Field(..., min_length=1, max_length=32767)


class AttendanceCorrectionRequest(AttendanceFields):
    Recorded_By: str = Field(..., min_length=1, max_length=32767)
    Correction_Reason: str = Field(..., min_length=1, max_length=32767)


class AppointmentBookingRequest(APIRequestModel):
    Patient_ID: str = Field(..., min_length=1, max_length=100)
    Doctor_ID: str = Field(..., min_length=1, max_length=100)
    Department: str = Field(..., min_length=1, max_length=200)
    Appointment_Date: date
    Appointment_Time: time
    Reason_For_Visit: str = Field(..., min_length=1, max_length=1000)


class AppointmentRescheduleRequest(AppointmentBookingRequest):
    Rescheduled_By: str = Field(..., min_length=1, max_length=200)
    Reschedule_Reason: str = Field(..., min_length=1, max_length=1000)


class AppointmentCancelRequest(APIRequestModel):
    Cancelled_By: str = Field(..., min_length=1, max_length=200)
    Cancellation_Reason: str = Field(..., min_length=1, max_length=1000)


class AppointmentStatusRequest(APIRequestModel):
    Status: Literal["Checked In", "In Consultation", "Completed", "No Show"]
    Updated_By: str = Field(..., min_length=1, max_length=200)


class LabParameterRequest(APIRequestModel):
    Parameter_ID: str | None = Field(default=None, max_length=100)
    Parameter_Name: str = Field(..., min_length=1, max_length=200)
    Data_Type: Literal["Numeric", "Qualitative"] = "Numeric"
    Unit: str | None = Field(default=None, max_length=100)
    Reference_Low: float | None = None
    Reference_High: float | None = None
    Qualitative_Reference: str | None = Field(default=None, max_length=500)
    Demo_Data: bool = False


class LabParameterUpdateRequest(APIRequestModel):
    Parameter_Name: str | None = Field(default=None, min_length=1, max_length=200)
    Data_Type: Literal["Numeric", "Qualitative"] | None = None
    Unit: str | None = Field(default=None, max_length=100)
    Reference_Low: float | None = None
    Reference_High: float | None = None
    Qualitative_Reference: str | None = Field(default=None, max_length=500)
    Demo_Data: bool | None = None


class LabCatalogueCreateRequest(APIRequestModel):
    Test_ID: str | None = Field(default=None, max_length=60)
    Test_Name: str = Field(..., min_length=1, max_length=200)
    Category: str = Field(..., min_length=1, max_length=100)
    Sample_Type: str = Field(..., min_length=1, max_length=120)
    Price_INR: float = Field(..., ge=0)
    Preparation_Instructions: str = Field(default="", max_length=2000)
    Processing_Time_Hours: float = Field(..., gt=0)
    Active: bool = True
    Demo_Data: bool = False
    Parameters: list[LabParameterRequest] = Field(..., min_length=1)


class LabCatalogueUpdateRequest(APIRequestModel):
    Test_Name: str | None = Field(default=None, min_length=1, max_length=200)
    Category: str | None = Field(default=None, min_length=1, max_length=100)
    Sample_Type: str | None = Field(default=None, min_length=1, max_length=120)
    Price_INR: float | None = Field(default=None, ge=0)
    Preparation_Instructions: str | None = Field(default=None, max_length=2000)
    Processing_Time_Hours: float | None = Field(default=None, gt=0)
    Active: bool | None = None


class LabRequestCreateRequest(APIRequestModel):
    Patient_ID: str = Field(..., min_length=1, max_length=100)
    Referring_Doctor_ID: str = Field(..., min_length=1, max_length=100)
    Test_IDs: list[str] = Field(..., min_length=1)
    Priority: Literal["Routine", "Urgent", "STAT"] = "Routine"
    Appointment_ID: str | None = Field(default=None, max_length=100)
    Requested_By: str = Field(default="Front Desk", min_length=1, max_length=200)


class LabSampleCollectionRequest(APIRequestModel):
    Collected_By: str = Field(..., min_length=1, max_length=100)
    Assigned_Technician_ID: str = Field(..., min_length=1, max_length=100)
    Test_IDs: list[str] | None = None
    Collection_Time: datetime | None = None


class LabProcessingRequest(APIRequestModel):
    Technician_ID: str = Field(..., min_length=1, max_length=100)


class LabResultEntry(APIRequestModel):
    Test_ID: str = Field(..., min_length=1, max_length=100)
    Parameter_ID: str = Field(..., min_length=1, max_length=100)
    Result_Value: str = Field(..., min_length=1, max_length=500)
    Observation: str | None = Field(default=None, max_length=2000)


class LabResultsEntryRequest(APIRequestModel):
    Entered_By: str = Field(..., min_length=1, max_length=100)
    Results: list[LabResultEntry] = Field(..., min_length=1)


class LabResultCorrectionRequest(APIRequestModel):
    Corrected_By: str = Field(..., min_length=1, max_length=100)
    Result_Value: str = Field(..., min_length=1, max_length=500)
    Observation: str | None = Field(default=None, max_length=2000)
    Correction_Reason: str = Field(..., min_length=1, max_length=2000)


class LabVerificationRequest(APIRequestModel):
    Verified_By: str = Field(..., min_length=1, max_length=100)
    Verification_Note: str = Field(default="", max_length=2000)


class LabReportReleaseRequest(APIRequestModel):
    Released_By: str = Field(..., min_length=1, max_length=100)


class LabSampleRejectRequest(APIRequestModel):
    Rejected_By: str = Field(..., min_length=1, max_length=100)
    Reason: str = Field(..., min_length=1, max_length=2000)


class LabRequestCancelRequest(APIRequestModel):
    Cancelled_By: str = Field(..., min_length=1, max_length=100)
    Reason: str = Field(..., min_length=1, max_length=2000)


@app.on_event("startup")
def initialize_appointment_records():
    settings_store.initialize_settings()
    appointment_store.initialize_store()
    lab_store.initialize_store()


@app.get("/")
def home():
    return {
        "message": "AI Hospital Information Assistant API is running!",
        "status": "success",
    }


@app.get("/health")
def health_check():
    return {"status": "healthy"}


def _data_file_info(path):
    exists = path.is_file()
    return {"name": path.name, "available": exists, "size_bytes": path.stat().st_size if exists else 0}


def _data_directory_info(path, label: str):
    files = [item for item in path.rglob("*") if item.is_file()] if path.exists() else []
    return {"name": label, "available": path.exists(), "size_bytes": sum(item.stat().st_size for item in files),
            "file_count": len(files)}


def _appointment_modules_available() -> bool:
    return callable(getattr(appointment_store, "book_appointment", None))


def _laboratory_module_available() -> bool:
    return callable(getattr(lab_store, "list_catalogue", None))


@app.get("/settings")
def read_settings():
    try:
        return {
            "settings": settings_store.get_settings(),
            "capabilities": {
                "appointments": _appointment_modules_available(),
                "laboratory": _laboratory_module_available(),
                "authentication": False,
                "roleBasedAccess": False,
                "backupOperations": False,
                "recordExports": False,
            },
        }
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Settings storage is unavailable or invalid.") from error


@app.put("/settings")
def update_settings(request: SettingsUpdateRequest):
    try:
        settings = settings_store.save_settings(request.settings.model_dump())
        return {"settings": settings, "message": "Settings saved."}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Settings could not be saved.") from error


@app.post("/settings/restore-defaults")
def restore_settings_defaults():
    try:
        return {"settings": settings_store.restore_defaults(), "message": "Default settings restored."}
    except OSError as error:
        raise HTTPException(status_code=503, detail="Default settings could not be restored.") from error


@app.get("/settings/status")
def settings_system_status():
    configuration = settings_store.get_settings()
    try:
        models = rag_engine.ollama_models()
        ollama_connected = True
        ollama_error = None
    except Exception as error:
        models, ollama_connected, ollama_error = [], False, str(error)
    try:
        knowledge = rag_engine.knowledge_base_status()
    except Exception as error:
        knowledge = {"collection_name": "hospital_documents", "document_count": 0,
                     "chunk_count": 0, "available": False, "error": str(error)}
    files = [
        _data_file_info(patient_store.EXCEL_FILE),
        _data_file_info(staff_store.EXCEL_FILE),
        _data_file_info(appointment_store.EXCEL_FILE),
        _data_file_info(lab_store.EXCEL_FILE),
        _data_file_info(settings_store.SETTINGS_FILE),
        _data_directory_info(rag_engine.DB_PATH, "ChromaDB vector store"),
        _data_directory_info(rag_engine.DB_PATH.parent / "raw", "Knowledge source documents"),
    ]
    total_bytes = sum(item["size_bytes"] for item in files)
    return {
        "application": {"name": "MediCare AI Hospital Assistant", "version": app.version,
                        "developer": "MediCare project team", "stack": ["React", "Vite", "JavaScript", "CSS", "FastAPI", "Pydantic", "openpyxl", "ChromaDB", "Ollama"]},
        "backend": {"connected": True, "status": "healthy"},
        "ai": {"connected": ollama_connected, "model": configuration["ai"]["ollamaModel"],
               "model_available": configuration["ai"]["ollamaModel"] in models, "available_models": models,
               "error": ollama_error, "embedding_model": rag_engine.EMBEDDING_MODEL_NAME,
               "retrieval_chunk_count": configuration["ai"]["retrievalChunkCount"],
               "distance_threshold": configuration["ai"]["distanceThreshold"]},
        "knowledge_base": {**knowledge, "rebuild": rag_engine.get_rebuild_status()},
        "storage": {"files": files, "total_bytes": total_bytes,
                    "chroma_directory": str(rag_engine.DB_PATH), "backups_available": False,
                    "export_available": False},
        "security": {"available": False, "authentication": False, "role_based_access": False,
                      "message": "Authentication, user accounts, and server-enforced roles are not implemented. Administrative data exports and backups are disabled."},
    }


@app.post("/settings/ai/ollama/test")
def test_ollama_connection():
    try:
        models = rag_engine.ollama_models(timeout=5)
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Could not connect to the local Ollama service: {error}") from error
    configured = settings_store.get_settings()["ai"]["ollamaModel"]
    return {"connected": True, "configured_model": configured,
            "model_available": configured in models, "available_models": models}


@app.get("/settings/ai/knowledge/documents")
def list_knowledge_documents():
    return {"documents": rag_engine.list_knowledge_documents(), "rebuild": rag_engine.get_rebuild_status()}


@app.post("/settings/ai/knowledge/documents", status_code=201)
async def upload_knowledge_document(file: UploadFile = File(...)):
    if rag_engine.get_rebuild_status().get("state") in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="Wait for the current embedding rebuild to finish before changing source documents.")
    filename = Path(file.filename or "").name
    if not filename or Path(filename).suffix.lower() not in {".txt", ".md"}:
        raise HTTPException(status_code=400, detail="Upload a plain text .txt or Markdown .md knowledge document.")
    payload = await file.read(5 * 1024 * 1024 + 1)
    if not payload or len(payload) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Knowledge documents must be between 1 byte and 5 MB.")
    try:
        content = payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=400, detail="Knowledge documents must use UTF-8 text encoding.") from error
    target = rag_engine.DB_PATH.parent / "raw" / filename
    if target.exists():
        raise HTTPException(status_code=409, detail="A knowledge document with that filename already exists.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"filename": filename, "size_bytes": len(payload), "message": "Document uploaded. Rebuild embeddings to make it available to the assistant."}


@app.delete("/settings/ai/knowledge/documents/{filename}")
def delete_knowledge_document(filename: str):
    if rag_engine.get_rebuild_status().get("state") in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="Wait for the current embedding rebuild to finish before changing source documents.")
    safe_name = Path(filename).name
    if safe_name != filename or Path(filename).suffix.lower() not in {".txt", ".md"}:
        raise HTTPException(status_code=400, detail="Invalid knowledge document name.")
    target = rag_engine.DB_PATH.parent / "raw" / safe_name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    target.unlink()
    return {"filename": safe_name, "message": "Document deleted. Rebuild embeddings to remove its indexed content."}


@app.post("/settings/ai/knowledge/rebuild")
def rebuild_knowledge_embeddings(background_tasks: BackgroundTasks):
    if not rag_engine.queue_knowledge_base_rebuild():
        return rag_engine.get_rebuild_status()
    background_tasks.add_task(rag_engine.rebuild_knowledge_base)
    return rag_engine.get_rebuild_status()


def _build_notifications() -> list[dict]:
    configuration = settings_store.get_settings()["notifications"]
    current = settings_store.hospital_now()
    today = current.date()
    notifications = []

    def add(kind: str, record_id: str, title: str, message: str, moment: datetime):
        notification_id = f"{kind}:{record_id}:{moment.date().isoformat()}"
        notifications.append({"id": notification_id, "kind": kind, "record_id": record_id,
                              "title": title, "message": message,
                              "created_at": moment.isoformat(timespec="minutes")})

    if configuration["appointmentReminders"]:
        for item in appointment_store.list_appointments(date_from=today, date_to=today + timedelta(days=1)):
            if item.get("Status") != "Scheduled":
                continue
            moment = datetime.combine(date.fromisoformat(str(item["Appointment_Date"])[:10]),
                                     time.fromisoformat(str(item["Appointment_Time"])))
            if current <= moment <= current + timedelta(hours=24):
                add("appointment", item["Appointment_ID"], "Upcoming appointment",
                    f"Appointment {item['Appointment_ID']} is scheduled for {moment.strftime('%d %b, %H:%M')}.", moment)

    if configuration["pendingLabTests"] or configuration["labReportAvailability"]:
        for item in lab_store.list_requests():
            if configuration["pendingLabTests"] and item.get("Status") in {"Requested", "Sample Collected", "In Progress", "Results Entered", "Sample Rejected", "Recollection Required"}:
                add("lab-pending", item["Lab_Request_ID"], "Pending laboratory work",
                    f"Request {item['Lab_Request_ID']} is {item['Status']}.", current)
            if configuration["labReportAvailability"] and item.get("Status") == "Report Released":
                released = datetime.fromisoformat(str(item.get("Report_Released_At") or current.isoformat()).replace("Z", "+00:00")).replace(tzinfo=None)
                add("lab-report", item["Lab_Request_ID"], "Laboratory report available",
                    f"Report {item['Lab_Request_ID']} has been released.", released)

    attendance = staff_store.list_attendance()
    attendance_assignments = {str(item.get("Assignment_ID")) for item in attendance if item.get("Attendance_Status") not in {"Absent", "On Leave"}}
    shifts = {str(item.get("Shift_ID")): item for item in staff_store.list_shifts()}
    if configuration["staffDutyAlerts"] or configuration["attendanceAlerts"]:
        for assignment in staff_store.list_duty_assignments():
            if assignment.get("Assignment_Status") != "Assigned" or str(assignment.get("Duty_Date"))[:10] != today.isoformat():
                continue
            shift = shifts.get(str(assignment.get("Shift_ID")))
            if not shift:
                continue
            try:
                start, end = staff_store._assignment_interval(assignment, shift)
            except (KeyError, TypeError, ValueError):
                continue
            if configuration["staffDutyAlerts"] and start <= current <= end:
                add("staff-duty", assignment["Assignment_ID"], "Staff duty in progress",
                    f"Duty assignment {assignment['Assignment_ID']} is active until {end.strftime('%H:%M')}.", start)
            if configuration["attendanceAlerts"] and start <= current and str(assignment.get("Assignment_ID")) not in attendance_assignments:
                add("attendance", assignment["Assignment_ID"], "Attendance not recorded",
                    f"No attendance record is recorded for duty assignment {assignment['Assignment_ID']}.", start)

    read_ids = settings_store.get_notification_state()
    notifications = sorted(notifications, key=lambda item: item["created_at"], reverse=True)[:100]
    for item in notifications:
        item["read"] = item["id"] in read_ids
    return notifications


@app.get("/notifications")
def list_in_app_notifications(unread_only: bool = False):
    notifications = _build_notifications()
    if unread_only:
        notifications = [item for item in notifications if not item["read"]]
    return {"notifications": notifications, "unread_count": sum(not item["read"] for item in notifications)}


@app.post("/notifications/read")
def mark_in_app_notifications_read(request: NotificationsReadRequest):
    settings_store.mark_notifications_read(request.notification_ids)
    return {"updated": len(request.notification_ids)}


@app.get("/patients")
def list_patients():
    try:
        return patient_store.list_patients()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable or invalid.",
        ) from error


@app.get("/patients/search")
def search_patient_records(q: str):
    if not q.strip():
        raise HTTPException(
            status_code=400,
            detail="Search query cannot be empty.",
        )
    try:
        return patient_store.search_patients(q)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable or invalid.",
        ) from error


@app.post("/patients", status_code=201)
def create_patient(request: PatientCreateRequest):
    try:
        patient_data = request.dict(exclude_unset=True)
        created = patient_store.register_patient(patient_data)
        settings_store.record_audit_event("patient", created.get("Patient_ID", "unknown"), "created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable.",
        ) from error


@app.put("/patients/{patient_id}")
def update_patient(patient_id: str, request: PatientCreateRequest):
    try:
        patient_data = request.dict(exclude_unset=True)
        updated_patient = patient_store.update_patient(
            patient_id,
            patient_data,
        )
        if updated_patient is None:
            raise HTTPException(
                status_code=404,
                detail="Patient not found.",
            )
        settings_store.record_audit_event("patient", patient_id, "updated")
        return updated_patient
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable.",
        ) from error


@app.post("/patients/import")
async def import_patient_records(file: UploadFile = File(...)):
    try:
        if not file.filename or not file.filename.lower().endswith(".xlsx"):
            raise HTTPException(
                status_code=400,
                detail="Please upload a valid .xlsx Excel file.",
            )

        file_content = await file.read()
        if len(file_content) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="File size must not exceed 10 MB.",
            )

        return patient_store.import_patients(file_content)
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable.",
        ) from error
    finally:
        await file.close()


@app.get("/patients/{patient_id}")
def get_patient(patient_id: str):
    try:
        patient = patient_store.get_patient(patient_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Patient record storage is unavailable or invalid.",
        ) from error

    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return patient


@app.get("/patients/{patient_id}/laboratory-history")
def get_patient_laboratory_history(patient_id: str):
    try:
        return lab_store.get_patient_history(patient_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or patient storage is unavailable.") from error


@app.get("/staff")
def list_staff_records():
    try:
        return staff_store.list_staff()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Staff record storage is unavailable or invalid.",
        ) from error


@app.get("/staff/search")
def search_staff_records(q: str):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Search query cannot be empty.")
    try:
        return staff_store.search_staff(q)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Staff record storage is unavailable or invalid.",
        ) from error


@app.get("/staff/{staff_id}")
def get_staff_record(staff_id: str):
    try:
        staff = staff_store.get_staff(staff_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Staff record storage is unavailable or invalid.",
        ) from error
    if staff is None:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    return staff


@app.post("/staff", status_code=201)
def create_staff_record(request: StaffCreateRequest):
    try:
        created = staff_store.register_staff(request.model_dump(exclude_unset=True))
        settings_store.record_audit_event("staff", created.get("Staff_ID", "unknown"), "created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Staff record storage is unavailable.",
        ) from error


@app.put("/staff/{staff_id}")
def update_staff_record(staff_id: str, request: StaffUpdateRequest):
    try:
        updated_staff = staff_store.update_staff(
            staff_id,
            request.model_dump(exclude_unset=True),
        )
        if updated_staff is None:
            raise HTTPException(status_code=404, detail="Staff member not found.")
        settings_store.record_audit_event("staff", staff_id, "updated")
        return updated_staff
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Staff record storage is unavailable.",
        ) from error


@app.get("/shifts")
def list_shift_records():
    try:
        return staff_store.list_shifts()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Shift storage is unavailable or invalid.",
        ) from error


@app.get("/shifts/{shift_id}")
def get_shift_record(shift_id: str):
    try:
        shift = staff_store.get_shift(shift_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Shift storage is unavailable or invalid.",
        ) from error
    if shift is None:
        raise HTTPException(status_code=404, detail="Shift not found.")
    return shift


@app.post("/shifts", status_code=201)
def create_shift_record(request: ShiftCreateRequest):
    try:
        created = staff_store.create_shift(request.model_dump(exclude_unset=True))
        settings_store.record_audit_event("shift", created.get("Shift_ID", "unknown"), "created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Shift storage is unavailable.",
        ) from error


@app.put("/shifts/{shift_id}")
def update_shift_record(shift_id: str, request: ShiftUpdateRequest):
    try:
        updated_shift = staff_store.update_shift(
            shift_id,
            request.model_dump(exclude_unset=True),
        )
        if updated_shift is None:
            raise HTTPException(status_code=404, detail="Shift not found.")
        settings_store.record_audit_event("shift", shift_id, "updated")
        return updated_shift
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Shift storage is unavailable.",
        ) from error


@app.get("/duty-assignments")
def list_duty_assignment_records():
    try:
        return staff_store.list_duty_assignments()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Duty assignment storage is unavailable or invalid.",
        ) from error


@app.get("/duty-assignments/{assignment_id}")
def get_duty_assignment_record(assignment_id: str):
    try:
        assignment = staff_store.get_duty_assignment(assignment_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Duty assignment storage is unavailable or invalid.",
        ) from error
    if assignment is None:
        raise HTTPException(status_code=404, detail="Duty assignment not found.")
    return assignment


@app.post("/duty-assignments", status_code=201)
def create_duty_assignment_record(request: DutyAssignmentCreateRequest):
    try:
        created = staff_store.create_duty_assignment(
            request.model_dump(exclude_unset=True)
        )
        settings_store.record_audit_event("duty_assignment", created.get("Assignment_ID", "unknown"), "created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Duty assignment storage is unavailable.",
        ) from error


@app.post("/duty-assignments/{assignment_id}/cancel")
def cancel_duty_assignment_record(
    assignment_id: str,
    request: DutyAssignmentCancelRequest,
):
    try:
        assignment = staff_store.cancel_duty_assignment(
            assignment_id,
            request.Cancelled_By,
            request.Cancellation_Reason,
        )
        if assignment is None:
            raise HTTPException(status_code=404, detail="Duty assignment not found.")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Duty assignment storage is unavailable.",
        ) from error

    try:
        assignment["Affected_Appointments_Flagged"] = appointment_store.flag_assignment_cancellation(
            assignment_id,
            request.Cancellation_Reason,
        )
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "The duty assignment was cancelled, but affected appointments "
                "could not be flagged for rescheduling."
            ),
        ) from error
    settings_store.record_audit_event("duty_assignment", assignment_id, "cancelled")
    return assignment


@app.get("/attendance")
def list_attendance_records():
    try:
        return staff_store.list_attendance()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Attendance storage is unavailable or invalid.",
        ) from error


@app.get("/attendance/{attendance_id}")
def get_attendance_record(attendance_id: str):
    try:
        attendance = staff_store.get_attendance(attendance_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Attendance storage is unavailable or invalid.",
        ) from error
    if attendance is None:
        raise HTTPException(status_code=404, detail="Attendance record not found.")
    return attendance


@app.post("/attendance", status_code=201)
def create_attendance_record(request: AttendanceCreateRequest):
    try:
        created = staff_store.record_attendance(request.model_dump(exclude_unset=True))
        settings_store.record_audit_event("attendance", created.get("Attendance_ID", "unknown"), "created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Attendance storage is unavailable.",
        ) from error


@app.put("/attendance/{attendance_id}")
def update_attendance_record(
    attendance_id: str,
    request: AttendanceCorrectionRequest,
):
    correction = request.model_dump(exclude_unset=True)
    recorded_by = correction.pop("Recorded_By")
    correction_reason = correction.pop("Correction_Reason")
    try:
        updated_attendance = staff_store.correct_attendance(
            attendance_id,
            correction,
            recorded_by=recorded_by,
            correction_reason=correction_reason,
        )
        if updated_attendance is None:
            raise HTTPException(status_code=404, detail="Attendance record not found.")
        settings_store.record_audit_event("attendance", attendance_id, "corrected")
        return updated_attendance
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Attendance storage is unavailable.",
        ) from error


@app.get("/appointments/availability")
def get_appointment_availability(
    doctor_id: str,
    appointment_date: date,
    patient_id: str | None = None,
    exclude_appointment_id: str | None = None,
):
    try:
        return appointment_store.get_available_slots(
            doctor_id,
            appointment_date,
            patient_id=patient_id,
            exclude_appointment_id=exclude_appointment_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment or roster storage is unavailable.",
        ) from error


@app.get("/appointments/summary")
def get_appointment_summary():
    try:
        return appointment_store.get_appointment_summary()
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment storage is unavailable or invalid.",
        ) from error


@app.get("/appointments/search")
def search_appointment_records(q: str):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Search query cannot be empty.")
    try:
        return appointment_store.search_appointments(q)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment or patient/staff storage is unavailable or invalid.",
        ) from error


@app.get("/appointments")
def list_appointment_records(
    date_from: date | None = None,
    date_to: date | None = None,
    doctor_id: str | None = None,
    department: str | None = None,
    patient_id: str | None = None,
    status: str | None = None,
    q: str | None = None,
):
    try:
        return appointment_store.list_appointments(
            date_from=date_from,
            date_to=date_to,
            doctor_id=doctor_id,
            department=department,
            patient_id=patient_id,
            status=status,
            query=q,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment or patient/staff storage is unavailable.",
        ) from error


@app.post("/appointments", status_code=201)
def create_appointment_record(request: AppointmentBookingRequest):
    try:
        return appointment_store.book_appointment(request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment, patient, staff, or roster storage is unavailable.",
        ) from error


@app.get("/appointments/{appointment_id}")
def get_appointment_record(appointment_id: str):
    try:
        appointment = appointment_store.get_appointment(appointment_id)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment or patient/staff storage is unavailable or invalid.",
        ) from error
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    return appointment


@app.put("/appointments/{appointment_id}/reschedule")
def reschedule_appointment_record(
    appointment_id: str,
    request: AppointmentRescheduleRequest,
):
    try:
        appointment = appointment_store.reschedule_appointment(
            appointment_id,
            request.model_dump(),
        )
        if appointment is None:
            raise HTTPException(status_code=404, detail="Appointment not found.")
        return appointment
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail="Appointment, patient, staff, or roster storage is unavailable.",
        ) from error


@app.post("/appointments/{appointment_id}/cancel")
def cancel_appointment_record(
    appointment_id: str,
    request: AppointmentCancelRequest,
):
    try:
        appointment = appointment_store.cancel_appointment(
            appointment_id,
            cancelled_by=request.Cancelled_By,
            cancellation_reason=request.Cancellation_Reason,
        )
        if appointment is None:
            raise HTTPException(status_code=404, detail="Appointment not found.")
        return appointment
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Appointment storage is unavailable.") from error


@app.patch("/appointments/{appointment_id}/status")
def update_appointment_record_status(
    appointment_id: str,
    request: AppointmentStatusRequest,
):
    try:
        appointment = appointment_store.update_appointment_status(
            appointment_id,
            status=request.Status,
            updated_by=request.Updated_By,
        )
        if appointment is None:
            raise HTTPException(status_code=404, detail="Appointment not found.")
        return appointment
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Appointment storage is unavailable.") from error


@app.get("/laboratory/summary")
def get_laboratory_summary():
    try:
        return lab_store.get_summary()
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Laboratory or patient/staff storage is unavailable.") from error


@app.get("/laboratory/catalogue")
def get_laboratory_catalogue(active_only: bool = False):
    try:
        return lab_store.list_catalogue(active_only=active_only)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Laboratory catalogue storage is unavailable or invalid.") from error


@app.post("/laboratory/catalogue", status_code=201)
def create_laboratory_catalogue_test(request: LabCatalogueCreateRequest):
    try:
        payload = request.model_dump()
        payload["Parameters"] = [item.model_dump() for item in request.Parameters]
        created = lab_store.create_catalogue_test(payload)
        settings_store.record_audit_event("laboratory_catalogue", created.get("Test_ID", "unknown"), "test_created")
        return created
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory catalogue storage is unavailable.") from error


@app.put("/laboratory/catalogue/{test_id}")
def update_laboratory_catalogue_test(test_id: str, request: LabCatalogueUpdateRequest):
    try:
        result = lab_store.update_catalogue_test(test_id, request.model_dump(exclude_unset=True, exclude_none=True))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory catalogue storage is unavailable.") from error
    if result is None:
        raise HTTPException(status_code=404, detail="Laboratory test was not found.")
    settings_store.record_audit_event("laboratory_catalogue", test_id, "test_updated")
    return result


@app.post("/laboratory/catalogue/{test_id}/parameters", status_code=201)
def add_laboratory_test_parameter(test_id: str, request: LabParameterRequest):
    try:
        result = lab_store.add_catalogue_parameter(test_id, request.model_dump(exclude_none=True))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory catalogue storage is unavailable.") from error
    if result is None:
        raise HTTPException(status_code=404, detail="Laboratory test was not found.")
    settings_store.record_audit_event("laboratory_catalogue", test_id, "parameter_added")
    return result


@app.put("/laboratory/catalogue/{test_id}/parameters/{parameter_id}")
def update_laboratory_test_parameter(test_id: str, parameter_id: str, request: LabParameterUpdateRequest):
    try:
        result = lab_store.update_catalogue_parameter(
            test_id, parameter_id,
            request.model_dump(exclude_unset=True, exclude_none=True),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory catalogue storage is unavailable.") from error
    if result is None:
        raise HTTPException(status_code=404, detail="Laboratory test or parameter was not found.")
    settings_store.record_audit_event("laboratory_catalogue", f"{test_id}/{parameter_id}", "parameter_updated")
    return result


@app.get("/laboratory/technicians/availability")
def get_laboratory_technician_availability(on_date: date | None = None, at_time: time | None = None):
    try:
        return lab_store.list_technician_availability(on_date, at_time)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Staff duty roster is unavailable.") from error


@app.get("/laboratory/requests")
def list_laboratory_requests(
    patient_id: str | None = None,
    doctor_id: str | None = None,
    technician_id: str | None = None,
    test_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    priority: Literal["Routine", "Urgent", "STAT"] | None = None,
    status: Literal[
        "Requested", "Sample Collected", "In Progress", "Results Entered", "Verified",
        "Report Released", "Cancelled", "Sample Rejected", "Recollection Required",
    ] | None = None,
    q: str | None = None,
):
    try:
        return lab_store.list_requests(
            patient_id=patient_id, doctor_id=doctor_id, technician_id=technician_id,
            test_id=test_id, date_from=date_from, date_to=date_to, priority=priority,
            status=status, query=q,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory, patient, or staff storage is unavailable.") from error


@app.post("/laboratory/requests", status_code=201)
def create_laboratory_request(request: LabRequestCreateRequest):
    try:
        return lab_store.create_request(request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory, patient, staff, or appointment storage is unavailable.") from error


@app.get("/laboratory/requests/{request_id}")
def get_laboratory_request(request_id: str):
    try:
        record = lab_store.get_request(request_id)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Laboratory, patient, or staff storage is unavailable or invalid.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/collect")
def collect_laboratory_samples(request_id: str, request: LabSampleCollectionRequest):
    try:
        record = lab_store.collect_samples(
            request_id, collected_by=request.Collected_By,
            assigned_technician_id=request.Assigned_Technician_ID,
            test_ids=request.Test_IDs, collection_time=request.Collection_Time,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff duty storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/start")
def start_laboratory_processing(request_id: str, request: LabProcessingRequest):
    try:
        record = lab_store.start_processing(request_id, technician_id=request.Technician_ID)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff duty storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/results")
def enter_laboratory_results(request_id: str, request: LabResultsEntryRequest):
    try:
        record = lab_store.enter_results(
            request_id, entered_by=request.Entered_By,
            results=[item.model_dump() for item in request.Results],
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff duty storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.put("/laboratory/results/{result_id}")
def correct_laboratory_result(result_id: str, request: LabResultCorrectionRequest):
    try:
        record = lab_store.correct_result(
            result_id, corrected_by=request.Corrected_By,
            result_value=request.Result_Value, observation=request.Observation,
            correction_reason=request.Correction_Reason,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory result was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/verify")
def verify_laboratory_results(request_id: str, request: LabVerificationRequest):
    try:
        record = lab_store.verify_results(
            request_id, verified_by=request.Verified_By,
            verification_note=request.Verification_Note,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/release")
def release_laboratory_report(request_id: str, request: LabReportReleaseRequest):
    try:
        record = lab_store.release_report(request_id, released_by=request.Released_By)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/requests/{request_id}/cancel")
def cancel_laboratory_request(request_id: str, request: LabRequestCancelRequest):
    try:
        record = lab_store.cancel_request(
            request_id, cancelled_by=request.Cancelled_By, reason=request.Reason,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    return record


@app.post("/laboratory/samples/{sample_id}/reject")
def reject_laboratory_sample(sample_id: str, request: LabSampleRejectRequest):
    try:
        record = lab_store.reject_sample(
            sample_id, rejected_by=request.Rejected_By, reason=request.Reason,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Laboratory or staff storage is unavailable.") from error
    if record is None:
        raise HTTPException(status_code=404, detail="Laboratory sample was not found.")
    return record


@app.get("/laboratory/requests/{request_id}/report.pdf")
def download_laboratory_report(request_id: str):
    try:
        content = lab_store.get_report_pdf(request_id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (OSError, KeyError) as error:
        raise HTTPException(status_code=503, detail="Laboratory, patient, or staff storage is unavailable.") from error
    if content is None:
        raise HTTPException(status_code=404, detail="Laboratory request was not found.")
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", request_id)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_id}-lab-report.pdf"'},
    )


@app.post("/ask")
def ask(request: QuestionRequest):
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Question must not be blank.")

    patient_id = None
    if request.patient_id is not None:
        patient_id = request.patient_id.strip()
        if not patient_id:
            raise HTTPException(status_code=422, detail="Patient ID must not be blank.")
        try:
            patient = patient_store.get_patient(patient_id)
        except (OSError, ValueError) as error:
            raise HTTPException(
                status_code=503,
                detail="Patient record storage is unavailable or invalid.",
            ) from error
        if patient is None:
            raise HTTPException(status_code=404, detail="Patient not found.")

    lab_result = None
    if not appointment_store.is_appointment_question(question) and not lab_store.is_laboratory_knowledge_question(question):
        try:
            lab_result = lab_store.answer_structured_question(question, patient_id=patient_id)
        except (OSError, ValueError) as error:
            raise HTTPException(
                status_code=503,
                detail="Laboratory, patient, staff, or duty roster records could not be read.",
            ) from error

    if appointment_store.is_appointment_question(question):
        try:
            result = appointment_store.answer_appointment_question(
                question,
                patient_id=patient_id,
            )
        except (OSError, ValueError) as error:
            raise HTTPException(
                status_code=503,
                detail="Appointment, patient, staff, or roster data could not be read.",
            ) from error
    elif lab_result is not None:
        result = lab_result
    elif lab_store.is_laboratory_knowledge_question(question):
        try:
            result = answer_question(question)
        except URLError as error:
            raise HTTPException(status_code=503, detail="Could not connect to the local Ollama service.") from error
        except Exception as error:
            raise HTTPException(status_code=500, detail="The hospital knowledge assistant could not process the question.") from error
    elif patient_id is not None:
        try:
            result = answer_patient_question(question, patient)
        except Exception as error:
            raise HTTPException(
                status_code=500,
                detail="The patient assistant could not process the question.",
            ) from error
    else:
        try:
            result = answer_question(question)
        except URLError as error:
            raise HTTPException(
                status_code=503,
                detail="Could not connect to the local Ollama service.",
            ) from error
        except Exception as error:
            raise HTTPException(
                status_code=500,
                detail="The assistant could not process the question.",
            ) from error

    return {
        "question": question,
        "answer": result["answer"],
        "sources": result["sources"],
        "warnings": result.get("warnings", []),
        "validation_status": result.get("validation_status", "not_applicable"),
    }
