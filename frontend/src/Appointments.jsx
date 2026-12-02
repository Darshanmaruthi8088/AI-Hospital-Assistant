import { useEffect, useMemo, useState } from "react";
import "./Appointments.css";

const API_BASE = "http://127.0.0.1:8000";
const TODAY = localDateValue(new Date());

function localDateValue(value) {
  const date = value instanceof Date ? value : new Date(value);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function parseLocalDate(value) {
  const [year, month, day] = String(value).split("-").map(Number);
  return new Date(year, month - 1, day, 12);
}

function getDateRange(anchor, mode) {
  const selected = parseLocalDate(anchor);
  if (mode === "Daily") return { start: anchor, end: anchor };
  const mondayOffset = (selected.getDay() + 6) % 7;
  selected.setDate(selected.getDate() - mondayOffset);
  const end = new Date(selected);
  end.setDate(end.getDate() + 6);
  return { start: localDateValue(selected), end: localDateValue(end) };
}

function formatDate(value, options = { dateStyle: "medium" }) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, options).format(parseLocalDate(value));
}

function formatTime(value) {
  if (!value) return "—";
  const [hour = "0", minute = "0"] = String(value).split(":");
  const date = new Date();
  date.setHours(Number(hour), Number(minute), 0, 0);
  return new Intl.DateTimeFormat(undefined, { timeStyle: "short" }).format(date);
}

function responseError(payload, fallback) {
  if (Array.isArray(payload?.detail)) {
    return payload.detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
  }
  return payload?.detail || fallback;
}

async function apiRequest(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(responseError(payload, `Request failed (${response.status}).`));
  }
  return payload;
}

const statusClass = (status) =>
  String(status || "unknown").toLowerCase().replaceAll(" ", "-");

function AppointmentForm({
  title,
  patients,
  doctors,
  initialValues,
  actorLabel,
  submitLabel,
  saving,
  error,
  slots,
  slotsLoading,
  slotsError,
  values,
  onChange,
  onSubmit,
  onClose,
  reschedule = false,
}) {
  const departments = [...new Set(doctors.map((doctor) => doctor.Department).filter(Boolean))]
    .sort((first, second) => first.localeCompare(second));
  const matchingDoctors = doctors.filter(
    (doctor) => !values.Department || doctor.Department === values.Department
  );

  return (
    <div className="appointment-modal-backdrop" role="presentation">
      <section
        className="appointment-modal appointment-form-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="appointment-form-title"
      >
        <div className="appointment-modal-heading">
          <div>
            <span className="dashboard-tag">APPOINTMENT DESK</span>
            <h2 id="appointment-form-title">{title}</h2>
            {initialValues?.Appointment_ID && (
              <p>{initialValues.Appointment_ID} · Token {initialValues.Token_Number}</p>
            )}
          </div>
          <button type="button" className="appointment-close-button" onClick={onClose} disabled={saving} aria-label="Close form">
            ×
          </button>
        </div>

        <form className="appointment-form" onSubmit={onSubmit}>
          <div className="appointment-form-grid">
            <label>
              Registered patient *
              <select
                required
                value={values.Patient_ID}
                onChange={(event) => onChange("Patient_ID", event.target.value)}
                disabled={reschedule}
              >
                <option value="">Select a patient</option>
                {patients.map((patient) => (
                  <option key={patient.Patient_ID} value={patient.Patient_ID}>
                    {patient.Full_Name} · {patient.Patient_ID}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Department *
              <select
                required
                value={values.Department}
                onChange={(event) => onChange("Department", event.target.value)}
              >
                <option value="">Select a department</option>
                {departments.map((department) => (
                  <option key={department} value={department}>{department}</option>
                ))}
              </select>
            </label>

            <label>
              Doctor *
              <select
                required
                value={values.Doctor_ID}
                onChange={(event) => onChange("Doctor_ID", event.target.value)}
                disabled={!values.Department}
              >
                <option value="">Select a doctor</option>
                {matchingDoctors.map((doctor) => (
                  <option key={doctor.Staff_ID} value={doctor.Staff_ID}>
                    {doctor.Full_Name} · {doctor.Staff_ID}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Appointment date *
              <input
                type="date"
                min={TODAY}
                required
                value={values.Appointment_Date}
                onChange={(event) => onChange("Appointment_Date", event.target.value)}
              />
            </label>

            <label>
              Available 30-minute time slot *
              <select
                required
                value={values.Appointment_Time}
                onChange={(event) => onChange("Appointment_Time", event.target.value)}
                disabled={slotsLoading || !slots.length}
              >
                <option value="">
                  {slotsLoading ? "Checking availability…" : slots.length ? "Select an open slot" : "No open slots"}
                </option>
                {slots.map((slot) => (
                  <option key={`${slot.time}-${slot.duty_assignment_id}`} value={slot.time}>
                    {formatTime(slot.time)} – {formatTime(slot.end_time)}
                    {slot.ends_next_day ? " (next day)" : ""}
                  </option>
                ))}
              </select>
              {slotsError && <small className="appointment-field-error">{slotsError}</small>}
              {!slotsLoading && !slotsError && values.Doctor_ID && values.Appointment_Date && slots.length === 0 && (
                <small className="appointment-field-help">No unoccupied slot fits this doctor’s assigned active shifts.</small>
              )}
            </label>

            <label className="appointment-form-wide">
              Reason for visit *
              <textarea
                required
                maxLength={1000}
                rows="3"
                value={values.Reason_For_Visit}
                onChange={(event) => onChange("Reason_For_Visit", event.target.value)}
                placeholder="Briefly describe the reason for the visit"
              />
            </label>

            {reschedule && (
              <>
                <label>
                  {actorLabel} *
                  <input required value={values.Rescheduled_By} onChange={(event) => onChange("Rescheduled_By", event.target.value)} />
                </label>
                <label>
                  Reschedule reason *
                  <input required maxLength={1000} value={values.Reschedule_Reason} onChange={(event) => onChange("Reschedule_Reason", event.target.value)} />
                </label>
              </>
            )}
          </div>

          {error && <div className="registration-error" role="alert">{error}</div>}
          <p className="appointment-form-note">
            Slots are read from active duty assignments and are reserved only when this form is saved.
          </p>
          <div className="appointment-modal-actions">
            <button type="button" className="staff-secondary-button" onClick={onClose} disabled={saving}>Close</button>
            <button type="submit" className="add-patient-button" disabled={saving || slotsLoading || !slots.length}>
              {saving ? "Saving…" : submitLabel}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default function Appointments() {
  const [appointments, setAppointments] = useState([]);
  const [patients, setPatients] = useState([]);
  const [staff, setStaff] = useState([]);
  const [summary, setSummary] = useState({});
  const [loading, setLoading] = useState(true);
  const [optionsLoading, setOptionsLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [viewMode, setViewMode] = useState("Daily");
  const [viewDate, setViewDate] = useState(TODAY);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [doctorFilter, setDoctorFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [patientFilter, setPatientFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("All");
  const [search, setSearch] = useState("");
  const [operatorName, setOperatorName] = useState("Appointment Desk");
  const [bookingOpen, setBookingOpen] = useState(false);
  const [bookingValues, setBookingValues] = useState({
    Patient_ID: "",
    Department: "",
    Doctor_ID: "",
    Appointment_Date: TODAY,
    Appointment_Time: "",
    Reason_For_Visit: "",
  });
  const [bookingSlots, setBookingSlots] = useState([]);
  const [bookingSlotsLoading, setBookingSlotsLoading] = useState(false);
  const [bookingSlotsError, setBookingSlotsError] = useState("");
  const [savingBooking, setSavingBooking] = useState(false);
  const [bookingError, setBookingError] = useState("");
  const [rescheduleTarget, setRescheduleTarget] = useState(null);
  const [rescheduleValues, setRescheduleValues] = useState(null);
  const [rescheduleSlots, setRescheduleSlots] = useState([]);
  const [rescheduleSlotsLoading, setRescheduleSlotsLoading] = useState(false);
  const [rescheduleSlotsError, setRescheduleSlotsError] = useState("");
  const [savingReschedule, setSavingReschedule] = useState(false);
  const [rescheduleError, setRescheduleError] = useState("");
  const [cancelTarget, setCancelTarget] = useState(null);
  const [cancelActor, setCancelActor] = useState("Appointment Desk");
  const [cancelReason, setCancelReason] = useState("");
  const [cancelError, setCancelError] = useState("");
  const [savingCancel, setSavingCancel] = useState(false);
  const [updatingId, setUpdatingId] = useState("");

  const allDoctors = useMemo(
    () => staff.filter((record) => String(record.Role || "").toLowerCase() === "doctor"),
    [staff]
  );
  const activeDoctors = useMemo(
    () => allDoctors.filter((record) => record.Employment_Status === "Active"),
    [allDoctors]
  );
  const departments = useMemo(
    () => [...new Set(allDoctors.map((doctor) => doctor.Department).filter(Boolean))]
      .sort((first, second) => first.localeCompare(second)),
    [allDoctors]
  );
  const period = useMemo(() => getDateRange(viewDate, viewMode), [viewDate, viewMode]);
  const queryString = useMemo(() => {
    const params = new URLSearchParams();
    params.set("date_from", dateFrom || period.start);
    params.set("date_to", dateTo || period.end);
    if (doctorFilter) params.set("doctor_id", doctorFilter);
    if (departmentFilter) params.set("department", departmentFilter);
    if (patientFilter) params.set("patient_id", patientFilter);
    if (statusFilter !== "All") params.set("status", statusFilter);
    if (search.trim()) params.set("q", search.trim());
    return params.toString();
  }, [dateFrom, dateTo, period, doctorFilter, departmentFilter, patientFilter, statusFilter, search]);

  useEffect(() => {
    const controller = new AbortController();
    const loadOptions = async () => {
      setOptionsLoading(true);
      try {
        const [patientRecords, staffRecords, appointmentSummary] = await Promise.all([
          apiRequest("/patients", { signal: controller.signal }),
          apiRequest("/staff", { signal: controller.signal }),
          apiRequest("/appointments/summary", { signal: controller.signal }),
        ]);
        if (controller.signal.aborted) return;
        setPatients(Array.isArray(patientRecords) ? patientRecords : []);
        setStaff(Array.isArray(staffRecords) ? staffRecords : []);
        setSummary(appointmentSummary || {});
      } catch (requestError) {
        if (requestError.name !== "AbortError") setActionError(requestError.message || "Unable to load booking options.");
      } finally {
        if (!controller.signal.aborted) setOptionsLoading(false);
      }
    };
    loadOptions();
    return () => controller.abort();
  }, [refreshKey]);

  useEffect(() => {
    const controller = new AbortController();
    const loadAppointments = async () => {
      setLoading(true);
      setError("");
      try {
        const records = await apiRequest(`/appointments?${queryString}`, { signal: controller.signal });
        if (!controller.signal.aborted) setAppointments(Array.isArray(records) ? records : []);
      } catch (requestError) {
        if (requestError.name !== "AbortError") setError(requestError.message || "Unable to load appointments.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    loadAppointments();
    return () => controller.abort();
  }, [queryString, refreshKey]);

  useEffect(() => {
    if (!bookingOpen || !bookingValues.Patient_ID || !bookingValues.Doctor_ID || !bookingValues.Appointment_Date) {
      return undefined;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({
      doctor_id: bookingValues.Doctor_ID,
      appointment_date: bookingValues.Appointment_Date,
      patient_id: bookingValues.Patient_ID,
    });
    const loadAvailability = async () => {
      setBookingSlotsLoading(true);
      setBookingSlotsError("");
      try {
        const result = await apiRequest(`/appointments/availability?${params}`, { signal: controller.signal });
        if (!controller.signal.aborted) setBookingSlots(result.slots || []);
      } catch (requestError) {
        if (requestError.name !== "AbortError") {
          setBookingSlots([]);
          setBookingSlotsError(requestError.message || "Unable to check availability.");
        }
      } finally {
        if (!controller.signal.aborted) setBookingSlotsLoading(false);
      }
    };
    loadAvailability();
    return () => controller.abort();
  }, [bookingOpen, bookingValues.Patient_ID, bookingValues.Doctor_ID, bookingValues.Appointment_Date]);

  useEffect(() => {
    if (!rescheduleTarget || !rescheduleValues?.Doctor_ID || !rescheduleValues?.Appointment_Date) {
      return undefined;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({
      doctor_id: rescheduleValues.Doctor_ID,
      appointment_date: rescheduleValues.Appointment_Date,
      patient_id: rescheduleTarget.Patient_ID,
      exclude_appointment_id: rescheduleTarget.Appointment_ID,
    });
    const loadAvailability = async () => {
      setRescheduleSlotsLoading(true);
      setRescheduleSlotsError("");
      try {
        const result = await apiRequest(`/appointments/availability?${params}`, { signal: controller.signal });
        if (!controller.signal.aborted) setRescheduleSlots(result.slots || []);
      } catch (requestError) {
        if (requestError.name !== "AbortError") {
          setRescheduleSlots([]);
          setRescheduleSlotsError(requestError.message || "Unable to check availability.");
        }
      } finally {
        if (!controller.signal.aborted) setRescheduleSlotsLoading(false);
      }
    };
    loadAvailability();
    return () => controller.abort();
  }, [rescheduleTarget, rescheduleValues?.Doctor_ID, rescheduleValues?.Appointment_Date]);

  const visibleDateRange = `${formatDate(dateFrom || period.start)} – ${formatDate(dateTo || period.end)}`;
  const todayQueue = appointments
    .filter((record) => record.Appointment_Date === viewDate && !["Cancelled", "Completed", "No Show"].includes(record.Status))
    .sort((first, second) => Number(first.Token_Number) - Number(second.Token_Number));

  const setBookingField = (field, value) => {
    if (["Patient_ID", "Doctor_ID", "Appointment_Date", "Department"].includes(field)) {
      setBookingSlots([]);
      setBookingSlotsError("");
    }
    setBookingValues((current) => ({
      ...current,
      [field]: value,
      ...(field === "Department" ? { Doctor_ID: "" } : {}),
      ...(field === "Doctor_ID" || field === "Appointment_Date" || field === "Patient_ID" ? { Appointment_Time: "" } : {}),
    }));
  };

  const openBooking = () => {
    setActionError("");
    setBookingError("");
    setBookingSlots([]);
    setBookingValues({
      Patient_ID: "",
      Department: "",
      Doctor_ID: "",
      Appointment_Date: TODAY,
      Appointment_Time: "",
      Reason_For_Visit: "",
    });
    setBookingOpen(true);
  };

  const refresh = () => {
    setSuccessMessage("");
    setActionError("");
    setRefreshKey((current) => current + 1);
  };

  const handleBook = async (event) => {
    event.preventDefault();
    setSavingBooking(true);
    setBookingError("");
    try {
      const result = await apiRequest("/appointments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bookingValues),
      });
      setBookingOpen(false);
      setSuccessMessage(`Appointment ${result.Appointment_ID} booked · token ${result.Token_Number}.`);
      setViewDate(result.Appointment_Date);
      setDateFrom("");
      setDateTo("");
      setRefreshKey((current) => current + 1);
    } catch (requestError) {
      setBookingError(requestError.message || "Appointment booking failed.");
    } finally {
      setSavingBooking(false);
    }
  };

  const openReschedule = (record) => {
    setRescheduleTarget(record);
    setRescheduleValues({
      Patient_ID: record.Patient_ID,
      Doctor_ID: record.Doctor_ID,
      Department: record.Department,
      Appointment_Date: record.Appointment_Date,
      Appointment_Time: "",
      Reason_For_Visit: record.Reason_For_Visit,
      Rescheduled_By: operatorName,
      Reschedule_Reason: "",
    });
    setRescheduleSlots([]);
    setRescheduleError("");
  };

  const setRescheduleField = (field, value) => {
    if (["Doctor_ID", "Appointment_Date", "Department"].includes(field)) {
      setRescheduleSlots([]);
      setRescheduleSlotsError("");
    }
    setRescheduleValues((current) => ({
      ...current,
      [field]: value,
      ...(field === "Department" ? { Doctor_ID: "" } : {}),
      ...(field === "Doctor_ID" || field === "Appointment_Date" ? { Appointment_Time: "" } : {}),
    }));
  };

  const handleReschedule = async (event) => {
    event.preventDefault();
    if (!window.confirm(`Reschedule ${rescheduleTarget?.Appointment_ID} to ${rescheduleValues?.Appointment_Date} at ${formatTime(rescheduleValues?.Appointment_Time)}?`)) return;
    setSavingReschedule(true);
    setRescheduleError("");
    try {
      const result = await apiRequest(`/appointments/${encodeURIComponent(rescheduleTarget.Appointment_ID)}/reschedule`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(rescheduleValues),
      });
      setRescheduleTarget(null);
      setSuccessMessage(`${result.Appointment_ID} rescheduled · new token ${result.Token_Number}.`);
      setViewDate(result.Appointment_Date);
      setDateFrom("");
      setDateTo("");
      setRefreshKey((current) => current + 1);
    } catch (requestError) {
      setRescheduleError(requestError.message || "Unable to reschedule appointment.");
    } finally {
      setSavingReschedule(false);
    }
  };

  const openCancel = (record) => {
    setCancelTarget(record);
    setCancelActor(operatorName);
    setCancelReason("");
    setCancelError("");
  };

  const handleCancel = async (event) => {
    event.preventDefault();
    if (!window.confirm(`Cancel appointment ${cancelTarget?.Appointment_ID}? This action will be recorded in its history.`)) return;
    setSavingCancel(true);
    setCancelError("");
    try {
      const result = await apiRequest(`/appointments/${encodeURIComponent(cancelTarget.Appointment_ID)}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ Cancelled_By: cancelActor, Cancellation_Reason: cancelReason }),
      });
      setCancelTarget(null);
      setSuccessMessage(`${result.Appointment_ID} was cancelled.`);
      setRefreshKey((current) => current + 1);
    } catch (requestError) {
      setCancelError(requestError.message || "Unable to cancel appointment.");
    } finally {
      setSavingCancel(false);
    }
  };

  const handleStatus = async (record, nextStatus) => {
    const confirmations = {
      "Checked In": `Check in ${record.Patient_Name} for ${record.Appointment_ID}?`,
      "In Consultation": `Start consultation for ${record.Appointment_ID}?`,
      Completed: `Mark consultation ${record.Appointment_ID} as completed?`,
      "No Show": `Mark ${record.Appointment_ID} as No Show?`,
    };
    if (!window.confirm(confirmations[nextStatus])) return;
    setUpdatingId(record.Appointment_ID);
    setActionError("");
    try {
      await apiRequest(`/appointments/${encodeURIComponent(record.Appointment_ID)}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ Status: nextStatus, Updated_By: operatorName }),
      });
      setSuccessMessage(`${record.Appointment_ID} updated to ${nextStatus}.`);
      setRefreshKey((current) => current + 1);
    } catch (requestError) {
      setActionError(requestError.message || "Unable to update appointment status.");
    } finally {
      setUpdatingId("");
    }
  };

  const moveView = (direction) => {
    const next = parseLocalDate(viewDate);
    next.setDate(next.getDate() + direction * (viewMode === "Weekly" ? 7 : 1));
    setViewDate(localDateValue(next));
  };

  return (
    <section className="dashboard-page appointment-page">
      <div className="dashboard-heading">
        <span className="dashboard-tag">HOSPITAL MANAGEMENT</span>
        <h1>Appointment Management</h1>
        <p>Book visits within assigned doctor shifts, manage the patient queue, and keep a history of changes.</p>
      </div>

      <div className="appointment-stat-grid">
        {[
          ["Total appointments", summary.total ?? 0, "all appointments"],
          ["Scheduled", summary.scheduled ?? 0, "awaiting visit"],
          ["Checked in", summary.checked_in ?? 0, "in today’s queue"],
          ["Completed", summary.completed ?? 0, "consultations finished"],
          ["Cancelled", summary.cancelled ?? 0, "cancellation history retained"],
        ].map(([label, count, caption]) => (
          <article className="appointment-stat-card" key={label}>
            <span>{label}</span>
            <strong>{count}</strong>
            <small>{caption}</small>
          </article>
        ))}
      </div>

      <div className="appointment-toolbar">
        <div className="appointment-period-switch" role="group" aria-label="Appointment view">
          {["Daily", "Weekly"].map((mode) => (
            <button key={mode} type="button" className={viewMode === mode ? "active" : ""} onClick={() => setViewMode(mode)} aria-pressed={viewMode === mode}>
              {mode}
            </button>
          ))}
        </div>
        <div className="appointment-period-nav">
          <button type="button" className="staff-secondary-button" onClick={() => moveView(-1)}>Previous</button>
          <button type="button" className="staff-secondary-button" onClick={() => { setViewDate(TODAY); setDateFrom(""); setDateTo(""); }}>Today</button>
          <button type="button" className="staff-secondary-button" onClick={() => moveView(1)}>Next</button>
          <strong>{visibleDateRange}</strong>
        </div>
        <label className="appointment-operator">
          Handled by
          <input value={operatorName} maxLength={200} onChange={(event) => setOperatorName(event.target.value)} />
        </label>
        <div className="appointment-toolbar-actions">
          <button type="button" className="staff-secondary-button" onClick={refresh} disabled={loading || optionsLoading}>
            {loading || optionsLoading ? "Refreshing…" : "Refresh"}
          </button>
          <button type="button" className="add-patient-button" onClick={openBooking} disabled={optionsLoading}>
            + Book Appointment
          </button>
        </div>
      </div>

      <div className="appointment-filter-panel">
        <label>
          From date
          <input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
        </label>
        <label>
          To date
          <input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
        </label>
        <label>
          Doctor
          <select value={doctorFilter} onChange={(event) => setDoctorFilter(event.target.value)}>
            <option value="">All doctors</option>
            {allDoctors.map((doctor) => <option key={doctor.Staff_ID} value={doctor.Staff_ID}>{doctor.Full_Name}</option>)}
          </select>
        </label>
        <label>
          Department
          <select value={departmentFilter} onChange={(event) => setDepartmentFilter(event.target.value)}>
            <option value="">All departments</option>
            {departments.map((department) => <option key={department} value={department}>{department}</option>)}
          </select>
        </label>
        <label>
          Patient
          <select value={patientFilter} onChange={(event) => setPatientFilter(event.target.value)}>
            <option value="">All patients</option>
            {patients.map((patient) => <option key={patient.Patient_ID} value={patient.Patient_ID}>{patient.Full_Name} · {patient.Patient_ID}</option>)}
          </select>
        </label>
        <label>
          Status
          <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
            <option>All</option>
            {["Scheduled", "Checked In", "In Consultation", "Completed", "Cancelled", "No Show"].map((status) => <option key={status}>{status}</option>)}
          </select>
        </label>
        <label className="appointment-search-field">
          Search
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="ID, patient, doctor or reason…" />
        </label>
        <button type="button" className="staff-secondary-button appointment-clear-filters" onClick={() => {
          setDateFrom(""); setDateTo(""); setDoctorFilter(""); setDepartmentFilter(""); setPatientFilter(""); setStatusFilter("All"); setSearch("");
        }}>Clear filters</button>
      </div>

      {successMessage && <div className="appointment-feedback is-success" role="status">{successMessage}</div>}
      {actionError && <div className="registration-error" role="alert">{actionError}</div>}
      {optionsLoading && <p className="staff-loading">Loading registered patients and doctors…</p>}
      {!optionsLoading && activeDoctors.length === 0 && (
        <div className="appointment-info-note">No Active doctors are available in the staff workbook. Add an Active staff record with the Doctor role before booking.</div>
      )}
      {error && <div className="registration-error" role="alert"><strong>Appointments:</strong> {error}</div>}

      <div className="appointment-queue-panel">
        <div className="appointment-section-heading">
          <div>
            <span className="dashboard-tag">{viewDate === TODAY ? "TODAY’S QUEUE" : "SELECTED DAY QUEUE"}</span>
            <h2>Patient Queue</h2>
          </div>
          <span className="appointment-queue-count">{todayQueue.length} active visit{todayQueue.length === 1 ? "" : "s"} · token order</span>
        </div>
        {loading ? (
          <p className="staff-loading">Loading queue…</p>
        ) : todayQueue.length ? (
          <div className="appointment-queue-list">
            {todayQueue.map((record) => (
              <article className="appointment-queue-item" key={record.Appointment_ID}>
                <div className="appointment-token">{record.Token_Number}</div>
                <div className="appointment-queue-main">
                  <strong>{record.Patient_Name}</strong>
                  <span>{formatTime(record.Appointment_Time)} · {record.Doctor_Name}</span>
                </div>
                <span className={`staff-status-badge appointment-status status-${statusClass(record.Status)}`}>{record.Status}</span>
                {record.Reschedule_Required && <span className="appointment-reschedule-badge">Reschedule required</span>}
                {record.Status === "Scheduled" && (
                  <button type="button" className="appointment-small-action" disabled={updatingId === record.Appointment_ID} onClick={() => handleStatus(record, "Checked In")}>Check in</button>
                )}
                {record.Status === "Checked In" && (
                  <button type="button" className="appointment-small-action" disabled={updatingId === record.Appointment_ID} onClick={() => handleStatus(record, "In Consultation")}>Start consultation</button>
                )}
                {record.Status === "In Consultation" && (
                  <button type="button" className="appointment-small-action" disabled={updatingId === record.Appointment_ID} onClick={() => handleStatus(record, "Completed")}>Complete</button>
                )}
              </article>
            ))}
          </div>
        ) : (
          <p className="appointment-empty-queue">No active appointments are scheduled for {formatDate(viewDate)}.</p>
        )}
      </div>

      <div className="appointment-table-heading">
        <div>
          <h2>Appointments</h2>
          <p>{appointments.length} record{appointments.length === 1 ? "" : "s"} in this view</p>
        </div>
      </div>
      {loading ? (
        <div className="appointment-loading"><span className="appointment-spinner" />Loading appointments…</div>
      ) : !error && (
        <div className="patient-table-container appointment-table-wrap">
          <table className="patient-table appointment-table">
            <thead>
              <tr>
                <th>Date &amp; time</th><th>Token / ID</th><th>Patient</th><th>Doctor / department</th><th>Reason</th><th>Status</th><th>Actions &amp; history</th>
              </tr>
            </thead>
            <tbody>
              {appointments.map((record) => (
                <tr key={record.Appointment_ID}>
                  <td>{formatDate(record.Appointment_Date)}<small>{formatTime(record.Appointment_Time)} · 30 min</small></td>
                  <td><strong>#{record.Token_Number}</strong><small>{record.Appointment_ID}</small></td>
                  <td>{record.Patient_Name}<small>{record.Patient_ID}</small></td>
                  <td>{record.Doctor_Name}<small>{record.Department} · {record.Doctor_ID}</small></td>
                  <td className="appointment-reason-cell">{record.Reason_For_Visit}</td>
                  <td>
                    <span className={`staff-status-badge appointment-status status-${statusClass(record.Status)}`}>{record.Status}</span>
                    {record.Reschedule_Required && <small className="appointment-reschedule-note">Duty changed: reschedule</small>}
                  </td>
                  <td className="appointment-actions-cell">
                    {record.Status === "Scheduled" && <>
                      <button type="button" className="appointment-action-link" onClick={() => openReschedule(record)}>Reschedule</button>
                      <button type="button" className="appointment-action-link is-danger" onClick={() => openCancel(record)}>Cancel</button>
                      {record.Can_Mark_No_Show && (
                        <button type="button" className="appointment-action-link" onClick={() => handleStatus(record, "No Show")}>No show</button>
                      )}
                    </>}
                    {record.Status === "Checked In" && <button type="button" className="appointment-action-link" onClick={() => handleStatus(record, "In Consultation")}>Start</button>}
                    {record.Status === "In Consultation" && <button type="button" className="appointment-action-link" onClick={() => handleStatus(record, "Completed")}>Complete</button>}
                    <details className="appointment-history-details">
                      <summary>History ({record.History?.length || 0})</summary>
                      <ol>
                        {(record.History || []).map((item, index) => (
                          <li key={`${item.at}-${index}`}>
                            <strong>{item.action}</strong> · {item.actor} · {item.at}
                            {item.reason && <span>{item.reason}</span>}
                          </li>
                        ))}
                      </ol>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!appointments.length && <div className="patient-empty-state">No appointments match the current dates and filters.</div>}
        </div>
      )}

      {bookingOpen && <AppointmentForm
        title="Book Appointment"
        patients={patients}
        doctors={activeDoctors}
        values={bookingValues}
        onChange={setBookingField}
        onSubmit={handleBook}
        onClose={() => setBookingOpen(false)}
        slots={bookingSlots}
        slotsLoading={bookingSlotsLoading}
        slotsError={bookingSlotsError}
        saving={savingBooking}
        error={bookingError}
        submitLabel="Confirm Booking"
        actorLabel=""
      />}

      {rescheduleTarget && rescheduleValues && <AppointmentForm
        title="Reschedule Appointment"
        patients={patients}
        doctors={activeDoctors}
        initialValues={rescheduleTarget}
        values={rescheduleValues}
        onChange={setRescheduleField}
        onSubmit={handleReschedule}
        onClose={() => setRescheduleTarget(null)}
        slots={rescheduleSlots}
        slotsLoading={rescheduleSlotsLoading}
        slotsError={rescheduleSlotsError}
        saving={savingReschedule}
        error={rescheduleError}
        submitLabel="Save Reschedule"
        actorLabel="Rescheduled by"
        reschedule
      />}

      {cancelTarget && <div className="appointment-modal-backdrop" role="presentation">
        <section className="appointment-modal appointment-cancel-modal" role="dialog" aria-modal="true" aria-labelledby="cancel-appointment-title">
          <div className="appointment-modal-heading">
            <div><span className="dashboard-tag">CANCELLATION HISTORY</span><h2 id="cancel-appointment-title">Cancel Appointment</h2><p>{cancelTarget.Appointment_ID} · {cancelTarget.Patient_Name} · {formatDate(cancelTarget.Appointment_Date)} at {formatTime(cancelTarget.Appointment_Time)}</p></div>
            <button type="button" className="appointment-close-button" onClick={() => setCancelTarget(null)} disabled={savingCancel} aria-label="Close cancellation form">×</button>
          </div>
          <form className="appointment-form" onSubmit={handleCancel}>
            <label>Cancelled by *<input required maxLength={200} value={cancelActor} onChange={(event) => setCancelActor(event.target.value)} /></label>
            <label>Cancellation reason *<textarea required maxLength={1000} rows="3" value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} /></label>
            {cancelError && <div className="registration-error" role="alert">{cancelError}</div>}
            <div className="appointment-modal-actions">
              <button type="button" className="staff-secondary-button" onClick={() => setCancelTarget(null)} disabled={savingCancel}>Keep Appointment</button>
              <button type="submit" className="appointment-danger-button" disabled={savingCancel}>{savingCancel ? "Cancelling…" : "Confirm Cancellation"}</button>
            </div>
          </form>
        </section>
      </div>}
    </section>
  );
}
