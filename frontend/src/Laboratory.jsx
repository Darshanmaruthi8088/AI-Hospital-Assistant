import { useCallback, useEffect, useMemo, useState } from "react";
import "./Laboratory.css";

const API = "http://127.0.0.1:8000";
const todayValue = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};
const nowTimeValue = () => {
  const now = new Date();
  return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
};

function apiError(payload, fallback) {
  if (Array.isArray(payload?.detail)) {
    return payload.detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
  }
  return payload?.detail || fallback;
}

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  if (options.responseType === "blob") {
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(apiError(payload, `Request failed (${response.status}).`));
    }
    return response.blob();
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(apiError(payload, `Request failed (${response.status}).`));
  return payload;
}

const jsonOptions = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const statusClass = (value) => String(value || "unknown").toLowerCase().replaceAll(" ", "-");
const formatDate = (value) => value
  ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(`${String(value).slice(0, 10)}T12:00:00`))
  : "—";
const formatMoney = (value) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(Number(value || 0));

function Modal({ title, subtitle, onClose, children, wide = false }) {
  return (
    <div className="lab-modal-backdrop" role="presentation">
      <section className={`lab-modal ${wide ? "lab-modal-wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="lab-modal-heading">
          <div>
            <span className="dashboard-tag">LABORATORY</span>
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <button type="button" className="lab-icon-button" aria-label="Close" onClick={onClose}>×</button>
        </div>
        {children}
      </section>
    </div>
  );
}

function LaboratoryRequestForm({ patients, doctors, catalogue, onClose, onCreated }) {
  const [form, setForm] = useState({ Patient_ID: "", Referring_Doctor_ID: "", Appointment_ID: "", Priority: "Routine", Requested_By: "Front Desk" });
  const [selectedTests, setSelectedTests] = useState([]);
  const [appointments, setAppointments] = useState([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!form.Patient_ID) return undefined;
    api(`/appointments?patient_id=${encodeURIComponent(form.Patient_ID)}`)
      .then(setAppointments)
      .catch(() => setAppointments([]));
  }, [form.Patient_ID]);

  const update = (key, value) => setForm((current) => ({
    ...current,
    [key]: value,
    ...(key === "Patient_ID" ? { Appointment_ID: "" } : {}),
  }));
  const toggleTest = (testId) => setSelectedTests((current) => current.includes(testId)
    ? current.filter((value) => value !== testId)
    : [...current, testId]);

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    if (!selectedTests.length) {
      setError("Choose at least one test.");
      return;
    }
    setSaving(true);
    try {
      const created = await api("/laboratory/requests", jsonOptions("POST", { ...form, Test_IDs: selectedTests }));
      await onCreated(created);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Create test request" subtitle="Patient and staff information is loaded from the existing hospital records." onClose={onClose} wide>
      <form className="lab-form" onSubmit={submit}>
        <div className="lab-form-grid">
          <label>Registered patient *
            <select required value={form.Patient_ID} onChange={(event) => update("Patient_ID", event.target.value)}>
              <option value="">Choose patient</option>
              {patients.map((patient) => <option key={patient.Patient_ID} value={patient.Patient_ID}>{patient.Full_Name} · {patient.Patient_ID}</option>)}
            </select>
          </label>
          <label>Referring doctor *
            <select required value={form.Referring_Doctor_ID} onChange={(event) => update("Referring_Doctor_ID", event.target.value)}>
              <option value="">Choose doctor</option>
              {doctors.map((doctor) => <option key={doctor.Staff_ID} value={doctor.Staff_ID}>{doctor.Full_Name} · {doctor.Staff_ID}</option>)}
            </select>
          </label>
          <label>Priority
            <select value={form.Priority} onChange={(event) => update("Priority", event.target.value)}>
              <option>Routine</option><option>Urgent</option><option>STAT</option>
            </select>
          </label>
          <label>Linked appointment <span className="lab-optional">optional</span>
            <select value={form.Appointment_ID} onChange={(event) => update("Appointment_ID", event.target.value)} disabled={!form.Patient_ID}>
              <option value="">No appointment linked</option>
              {appointments.map((appointment) => <option key={appointment.Appointment_ID} value={appointment.Appointment_ID}>{appointment.Appointment_ID} · {appointment.Appointment_Date} {appointment.Appointment_Time}</option>)}
            </select>
          </label>
          <label className="lab-form-wide">Requested by
            <input value={form.Requested_By} maxLength="200" onChange={(event) => update("Requested_By", event.target.value)} />
          </label>
        </div>

        <div className="lab-catalogue-select">
          <div className="lab-section-heading"><h3>Choose tests</h3><span>{selectedTests.length} selected</span></div>
          <div className="lab-test-choice-grid">
            {catalogue.map((test) => (
              <label className={`lab-test-choice ${selectedTests.includes(test.Test_ID) ? "selected" : ""}`} key={test.Test_ID}>
                <input type="checkbox" checked={selectedTests.includes(test.Test_ID)} onChange={() => toggleTest(test.Test_ID)} />
                <span className="lab-test-choice-copy"><strong>{test.Test_Name}</strong><small>{test.Category} · {test.Sample_Type}</small><small>{formatMoney(test.Price_INR)} · ~{test.Processing_Time_Hours}h</small></span>
              </label>
            ))}
          </div>
          <p className="lab-demo-note">Seeded prices and reference ranges are demonstration data. Confirm local laboratory-approved values before clinical use.</p>
        </div>
        {error && <div className="lab-error" role="alert">{error}</div>}
        {!patients.length && <div className="lab-warning">No registered patients are available. Register a patient before creating a request.</div>}
        {!doctors.length && <div className="lab-warning">No active doctor records are available.</div>}
        <div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={onClose} disabled={saving}>Close</button><button type="submit" className="add-patient-button" disabled={saving || !patients.length || !doctors.length}>{saving ? "Creating…" : "Create request"}</button></div>
      </form>
    </Modal>
  );
}

function CatalogueEditor({ initial, onClose, onSaved }) {
  const [form, setForm] = useState(() => initial ? {
    Test_ID: initial.Test_ID,
    Test_Name: initial.Test_Name,
    Category: initial.Category,
    Sample_Type: initial.Sample_Type,
    Price_INR: initial.Price_INR,
    Preparation_Instructions: initial.Preparation_Instructions || "",
    Processing_Time_Hours: initial.Processing_Time_Hours,
    Active: initial.Active,
    Parameters: (initial.Parameters || []).map((parameter) => ({ ...parameter })),
  } : {
    Test_ID: "", Test_Name: "", Category: "", Sample_Type: "", Price_INR: "",
    Preparation_Instructions: "", Processing_Time_Hours: "", Active: true,
    Parameters: [{ Parameter_Name: "", Data_Type: "Numeric", Unit: "", Reference_Low: "", Reference_High: "", Qualitative_Reference: "", Demo_Data: false }],
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  const updateParameter = (index, key, value) => setForm((current) => ({
    ...current,
    Parameters: current.Parameters.map((parameter, itemIndex) => itemIndex === index ? { ...parameter, [key]: value } : parameter),
  }));
  const addParameter = () => setForm((current) => ({ ...current, Parameters: [...current.Parameters, { Parameter_Name: "", Data_Type: "Numeric", Unit: "", Reference_Low: "", Reference_High: "", Qualitative_Reference: "", Demo_Data: false }] }));

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const common = {
        Test_Name: form.Test_Name,
        Category: form.Category,
        Sample_Type: form.Sample_Type,
        Price_INR: Number(form.Price_INR),
        Preparation_Instructions: form.Preparation_Instructions,
        Processing_Time_Hours: Number(form.Processing_Time_Hours),
      };
      if (!initial) {
        await api("/laboratory/catalogue", jsonOptions("POST", {
          ...common,
          Test_ID: form.Test_ID || undefined,
          Active: true,
          Parameters: form.Parameters.map((parameter) => ({
            ...parameter,
            Reference_Low: parameter.Data_Type === "Numeric" ? Number(parameter.Reference_Low) : null,
            Reference_High: parameter.Data_Type === "Numeric" ? Number(parameter.Reference_High) : null,
          })),
        }));
      } else {
        await api(`/laboratory/catalogue/${encodeURIComponent(initial.Test_ID)}`, jsonOptions("PUT", { ...common, Active: form.Active }));
        for (const parameter of form.Parameters) {
          const payload = {
            Parameter_Name: parameter.Parameter_Name,
            Data_Type: parameter.Data_Type,
            Unit: parameter.Unit,
            Reference_Low: parameter.Data_Type === "Numeric" ? Number(parameter.Reference_Low) : null,
            Reference_High: parameter.Data_Type === "Numeric" ? Number(parameter.Reference_High) : null,
            Qualitative_Reference: parameter.Qualitative_Reference,
            Demo_Data: parameter.Demo_Data,
          };
          if (parameter.Parameter_ID) {
            await api(`/laboratory/catalogue/${encodeURIComponent(initial.Test_ID)}/parameters/${encodeURIComponent(parameter.Parameter_ID)}`, jsonOptions("PUT", payload));
          } else {
            await api(`/laboratory/catalogue/${encodeURIComponent(initial.Test_ID)}/parameters`, jsonOptions("POST", payload));
          }
        }
      }
      await onSaved();
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={initial ? `Configure ${initial.Test_Name}` : "Add catalogue test"} subtitle="Seeded prices and ranges are marked as demonstration values; configure approved local ranges." onClose={onClose} wide>
      <form className="lab-form" onSubmit={submit}>
        <div className="lab-form-grid">
          <label>Test ID <span className="lab-optional">optional for new tests</span><input value={form.Test_ID || ""} disabled={Boolean(initial)} onChange={(event) => update("Test_ID", event.target.value)} placeholder="Auto-generated from name" /></label>
          <label>Test name *<input required value={form.Test_Name} onChange={(event) => update("Test_Name", event.target.value)} /></label>
          <label>Category *<input required value={form.Category} onChange={(event) => update("Category", event.target.value)} /></label>
          <label>Sample type *<input required value={form.Sample_Type} onChange={(event) => update("Sample_Type", event.target.value)} /></label>
          <label>Price (INR) *<input type="number" min="0" step="0.01" required value={form.Price_INR} onChange={(event) => update("Price_INR", event.target.value)} /></label>
          <label>Processing time (hours) *<input type="number" min="0.1" step="0.1" required value={form.Processing_Time_Hours} onChange={(event) => update("Processing_Time_Hours", event.target.value)} /></label>
          {initial && <label>Catalogue status<select value={form.Active ? "true" : "false"} onChange={(event) => update("Active", event.target.value === "true")}><option value="true">Active</option><option value="false">Inactive</option></select></label>}
          <label className="lab-form-wide">Preparation instructions<textarea rows="2" value={form.Preparation_Instructions} onChange={(event) => update("Preparation_Instructions", event.target.value)} /></label>
        </div>
        <div className="lab-section-heading"><div><h3>Test parameters and reference ranges</h3><p>Every configured parameter is required when a result panel is submitted.</p></div><button type="button" className="lab-refresh-button" onClick={addParameter}>＋ Add parameter</button></div>
        <div className="lab-config-param-list">
          {form.Parameters.map((parameter, index) => <div className="lab-config-param" key={parameter.Parameter_ID || `new-${index}`}>
            <label>Parameter name *<input required value={parameter.Parameter_Name} onChange={(event) => updateParameter(index, "Parameter_Name", event.target.value)} /></label>
            <label>Type<select value={parameter.Data_Type} onChange={(event) => updateParameter(index, "Data_Type", event.target.value)}><option>Numeric</option><option>Qualitative</option></select></label>
            <label>Unit<input value={parameter.Unit || ""} onChange={(event) => updateParameter(index, "Unit", event.target.value)} /></label>
            {parameter.Data_Type === "Numeric" ? <><label>Reference low *<input type="number" step="any" required value={parameter.Reference_Low ?? ""} onChange={(event) => updateParameter(index, "Reference_Low", event.target.value)} /></label><label>Reference high *<input type="number" step="any" required value={parameter.Reference_High ?? ""} onChange={(event) => updateParameter(index, "Reference_High", event.target.value)} /></label></> : <label className="lab-config-wide">Qualitative reference/options *<input required value={parameter.Qualitative_Reference || ""} onChange={(event) => updateParameter(index, "Qualitative_Reference", event.target.value)} placeholder="Example: Negative;Trace" /></label>}
            <small>{parameter.Parameter_ID ? `ID ${parameter.Parameter_ID}` : "New parameter"}{parameter.Demo_Data ? " · demonstration range" : ""}</small>
          </div>)}
        </div>
        {error && <div className="lab-error" role="alert">{error}</div>}
        <div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={onClose} disabled={saving}>Close</button><button className="add-patient-button" disabled={saving}>{saving ? "Saving…" : initial ? "Save configuration" : "Create test"}</button></div>
      </form>
    </Modal>
  );
}

function RequestDetails({ request, staff, technicians, refresh, close, notify }) {
  const doctors = staff.filter((person) => person.Role === "Doctor" && person.Employment_Status === "Active");
  const admins = staff.filter((person) => person.Role === "Administrator" && person.Employment_Status === "Active");
  const activeTechnicians = staff.filter((person) => person.Role === "Lab Technician" && person.Employment_Status === "Active");
  const availableTechnicians = technicians.filter((person) => person.On_Duty);
  const collectionActors = [...availableTechnicians.map((entry) => staff.find((person) => person.Staff_ID === entry.Staff_ID)).filter(Boolean), ...admins];
  const resultActors = [...availableTechnicians.map((entry) => staff.find((person) => person.Staff_ID === entry.Staff_ID)).filter(Boolean), ...admins];
  const eligibleVerifiers = [...doctors, ...activeTechnicians, ...admins].filter((person) => !(request.Results || []).some((result) => result.Entered_By === person.Staff_ID));
  const releaseActors = [...doctors, ...admins];
  const cancelActors = staff.filter((person) => person.Employment_Status === "Active" && ["Doctor", "Lab Technician", "Administrator", "Receptionist"].includes(person.Role));
  const requesterTests = request.Tests || [];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showResultForm, setShowResultForm] = useState(false);
  const [resultValues, setResultValues] = useState({});
  const [collectionActor, setCollectionActor] = useState(collectionActors[0]?.Staff_ID || "");
  const [technicianId, setTechnicianId] = useState(availableTechnicians[0]?.Staff_ID || "");
  const [processingTech, setProcessingTech] = useState(availableTechnicians[0]?.Staff_ID || "");
  const [verifierId, setVerifierId] = useState(eligibleVerifiers[0]?.Staff_ID || "");
  const [releaseActor, setReleaseActor] = useState(releaseActors[0]?.Staff_ID || "");
  const [cancelDialog, setCancelDialog] = useState(false);
  const [cancelActor, setCancelActor] = useState(cancelActors[0]?.Staff_ID || "");
  const [cancelReason, setCancelReason] = useState("");
  const [rejectTarget, setRejectTarget] = useState(null);
  const [rejectActor, setRejectActor] = useState(collectionActors[0]?.Staff_ID || "");
  const [rejectReason, setRejectReason] = useState("");
  const [correction, setCorrection] = useState(null);
  const [correctionValue, setCorrectionValue] = useState("");
  const [correctionObservation, setCorrectionObservation] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");

  const action = async (path, method, body, success) => {
    setBusy(true);
    setError("");
    try {
      await api(path, jsonOptions(method, body));
      await refresh(request.Lab_Request_ID);
      notify(success);
    } catch (actionError) {
      setError(actionError.message);
    } finally {
      setBusy(false);
    }
  };

  const collect = () => action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/collect`, "POST", {
    Collected_By: collectionActor,
    Assigned_Technician_ID: technicianId,
  }, "Sample collection recorded.");

  const startProcessing = () => action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/start`, "POST", { Technician_ID: processingTech }, "Testing moved to In Progress.");

  const submitResults = async (event) => {
    event.preventDefault();
    const allParameters = requesterTests.flatMap((test) => (test.Parameters || []).map((parameter) => ({ Test_ID: test.Test_ID, Parameter_ID: parameter.Parameter_ID, Result_Value: resultValues[`${test.Test_ID}:${parameter.Parameter_ID}`] || "", Observation: "" })));
    await action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/results`, "POST", { Entered_By: collectionActor || resultActors[0]?.Staff_ID || "", Results: allParameters }, "All required results were entered.");
    setShowResultForm(false);
  };

  const verify = () => {
    if (!window.confirm("Verify these laboratory results? This action will be recorded in the audit history.")) return;
    action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/verify`, "POST", { Verified_By: verifierId, Verification_Note: "Verified in MediCare laboratory workflow." }, "Results verified.");
  };

  const release = () => {
    if (!window.confirm("Release this verified report to the patient record?")) return;
    action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/release`, "POST", { Released_By: releaseActor }, "Laboratory report released.");
  };

  const cancel = async (event) => {
    event.preventDefault();
    await action(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/cancel`, "POST", { Cancelled_By: cancelActor, Reason: cancelReason }, "Test request cancelled.");
    setCancelDialog(false);
  };

  const rejectSample = async (event) => {
    event.preventDefault();
    await action(`/laboratory/samples/${encodeURIComponent(rejectTarget.Sample_ID)}/reject`, "POST", { Rejected_By: rejectActor, Reason: rejectReason }, "Sample rejected; recollection is required.");
    setRejectTarget(null);
  };

  const submitCorrection = async (event) => {
    event.preventDefault();
    if (request.Status === "Report Released" && !window.confirm("This report has been released. Create an amended version and send it for reverification?")) return;
    await action(`/laboratory/results/${encodeURIComponent(correction.Result_ID)}`, "PUT", {
      Corrected_By: collectionActor || resultActors[0]?.Staff_ID || "",
      Result_Value: correctionValue,
      Observation: correctionObservation,
      Correction_Reason: correctionReason,
    }, "Correction saved; the request requires reverification.");
    setCorrection(null);
  };

  const downloadReport = async () => {
    setBusy(true);
    setError("");
    try {
      const file = await api(`/laboratory/requests/${encodeURIComponent(request.Lab_Request_ID)}/report.pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${request.Lab_Request_ID}-lab-report.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(downloadError.message);
    } finally {
      setBusy(false);
    }
  };

  const resultKey = (testId, parameterId) => `${testId}:${parameterId}`;
  const patientResults = (request.Results || []).filter((result) => !result.Superseded);

  return (
    <Modal title={`Request ${request.Lab_Request_ID}`} subtitle={`${request.Patient_Name} · ${request.Patient_ID} · Requested ${formatDate(request.Requested_At)}`} onClose={close} wide>
      <div className="lab-detail-summary">
        <div><span>Status</span><strong className={`lab-status lab-status-${statusClass(request.Status)}`}>{request.Status}</strong></div>
        <div><span>Referring doctor</span><strong>{request.Doctor_Name}</strong></div>
        <div><span>Priority</span><strong>{request.Priority}</strong></div>
        <div><span>Report version</span><strong>{request.Report_Version}{request.Is_Amended ? " · Amended" : ""}</strong></div>
      </div>
      {error && <div className="lab-error" role="alert">{error}</div>}

      <div className="lab-detail-section">
        <div className="lab-section-heading"><h3>Requested tests</h3><span>{request.Tests?.length || 0}</span></div>
        <div className="lab-detail-test-list">
          {requesterTests.map((test) => <div className="lab-detail-test" key={test.Test_ID}><div><strong>{test.Test_Name}</strong><small>{test.Category} · {test.Sample_Type} · {formatMoney(test.Price_INR)}{test.Demo_Data ? " · Demo value" : ""}</small><small>Preparation: {test.Preparation_Instructions || "No specific instruction entered."}</small></div><span>~{test.Processing_Time_Hours}h</span></div>)}
        </div>
      </div>

      {request.Status === "Requested" || request.Status === "Sample Rejected" || request.Status === "Recollection Required" ? (
        <div className="lab-detail-section lab-workflow-box">
          <div className="lab-section-heading"><h3>{request.Status === "Requested" ? "Collect samples" : "Recollect sample"}</h3><span>Roster checked live</span></div>
          <div className="lab-action-grid">
            <label>Collected by
              <select value={collectionActor} onChange={(event) => setCollectionActor(event.target.value)}>
                {collectionActors.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}
              </select>
            </label>
            <label>Assigned technician
              <select value={technicianId} onChange={(event) => setTechnicianId(event.target.value)}>
                {availableTechnicians.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Staff_ID}</option>)}
              </select>
            </label>
            <button type="button" className="add-patient-button" onClick={collect} disabled={busy || !technicianId || !collectionActor}>{busy ? "Saving…" : "Record collection"}</button>
          </div>
          {!availableTechnicians.length && <div className="lab-warning">No Lab Technician is assigned to duty at the current time. Update the duty roster before collecting or processing samples.</div>}
        </div>
      ) : null}

      {request.Status === "Sample Collected" && (
        <div className="lab-detail-section lab-workflow-box"><div className="lab-section-heading"><h3>Begin processing</h3><span>Assigned duty required</span></div><div className="lab-action-grid"><label>Technician<select value={processingTech} onChange={(event) => setProcessingTech(event.target.value)}>{availableTechnicians.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Staff_ID}</option>)}</select></label><button type="button" className="add-patient-button" disabled={busy || !processingTech} onClick={startProcessing}>Start testing</button></div></div>
      )}

      {request.Status === "In Progress" && (
        <div className="lab-detail-section lab-workflow-box">
          <div className="lab-section-heading"><h3>Enter test results</h3><span>Every configured parameter is required</span></div>
          {!showResultForm ? <button type="button" className="add-patient-button" onClick={() => setShowResultForm(true)}>Open result entry</button> : (
            <form className="lab-results-entry" onSubmit={submitResults}>
              <label>Entered by<select value={collectionActor || resultActors[0]?.Staff_ID || ""} onChange={(event) => setCollectionActor(event.target.value)}>{resultActors.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label>
              {requesterTests.map((test) => <div className="lab-parameter-entry-group" key={test.Test_ID}><h4>{test.Test_Name}</h4>{(test.Parameters || []).map((parameter) => <div className="lab-parameter-entry" key={parameter.Parameter_ID}><label>{parameter.Parameter_Name}<small>{parameter.Data_Type === "Numeric" ? `Demonstration reference: ${parameter.Reference_Low}–${parameter.Reference_High} ${parameter.Unit || ""}` : `Options/reference: ${parameter.Qualitative_Reference}`}</small></label><input required value={resultValues[resultKey(test.Test_ID, parameter.Parameter_ID)] || ""} onChange={(event) => setResultValues((current) => ({ ...current, [resultKey(test.Test_ID, parameter.Parameter_ID)]: event.target.value }))} placeholder={parameter.Data_Type === "Numeric" ? `Result (${parameter.Unit || "value"})` : "Qualitative result"} /></div>)}</div>)}
              <p className="lab-demo-note">Numeric flags use the configured reference ranges. These seeded ranges are demonstration values and do not provide diagnoses.</p>
              <div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={() => setShowResultForm(false)}>Close</button><button className="add-patient-button" disabled={busy || !resultActors.length}>{busy ? "Saving…" : "Save results"}</button></div>
            </form>
          )}
        </div>
      )}

      {request.Status === "Results Entered" && (
        <div className="lab-detail-section lab-workflow-box"><div className="lab-section-heading"><h3>Verify results</h3><span>Requires a different staff member than the result entrant</span></div><div className="lab-action-grid"><label>Verifier<select value={verifierId} onChange={(event) => setVerifierId(event.target.value)}>{eligibleVerifiers.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label><button type="button" className="add-patient-button" disabled={busy || !verifierId} onClick={verify}>Verify report</button></div>{!eligibleVerifiers.length && <div className="lab-warning">Add a separate active doctor, administrator, or technician record to verify.</div>}</div>
      )}

      {request.Status === "Verified" && (
        <div className="lab-detail-section lab-workflow-box"><div className="lab-section-heading"><h3>Release report</h3><span>PDF becomes available after release</span></div><div className="lab-action-grid"><label>Released by<select value={releaseActor} onChange={(event) => setReleaseActor(event.target.value)}>{releaseActors.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label><button type="button" className="add-patient-button" disabled={busy || !releaseActor} onClick={release}>Release report</button></div></div>
      )}

      <div className="lab-detail-section">
        <div className="lab-section-heading"><h3>Samples</h3><span>{request.Samples?.length || 0}</span></div>
        <div className="lab-table-wrap"><table className="lab-table"><thead><tr><th>Sample ID</th><th>Test / type</th><th>Collected</th><th>Technician</th><th>Status</th><th>Actions</th></tr></thead><tbody>
          {(request.Samples || []).map((sample) => <tr key={sample.Sample_ID}><td>{sample.Sample_ID}{sample.Recollection_Of && <small className="lab-cell-note">Repeat of {sample.Recollection_Of}</small>}</td><td>{requesterTests.find((test) => test.Test_ID === sample.Test_ID)?.Test_Name || sample.Test_ID}<small className="lab-cell-note">{sample.Sample_Type}</small></td><td>{sample.Collection_Time || "—"}</td><td>{sample.Assigned_Technician_ID || "—"}</td><td><span className={`lab-status lab-status-${statusClass(sample.Sample_Status)}`}>{sample.Sample_Status}</span>{sample.Rejection_Reason && <small className="lab-cell-note">{sample.Rejection_Reason}</small>}</td><td>{sample.Sample_Status === "Collected" && !["Report Released", "Cancelled"].includes(request.Status) && <button type="button" className="lab-text-button" onClick={() => setRejectTarget(sample)}>Reject sample</button>}</td></tr>)}
        </tbody></table>{!request.Samples?.length && <div className="lab-empty-inline">No sample has been collected yet.</div>}</div>
      </div>

      <div className="lab-detail-section">
        <div className="lab-section-heading"><h3>Results</h3><span>{patientResults.length}</span></div>
        <div className="lab-table-wrap"><table className="lab-table"><thead><tr><th>Test / parameter</th><th>Result</th><th>Unit</th><th>Reference</th><th>Flag</th><th></th></tr></thead><tbody>
          {patientResults.map((result) => <tr key={result.Result_ID}><td>{requesterTests.find((test) => test.Test_ID === result.Test_ID)?.Test_Name}<small className="lab-cell-note">{result.Parameter_Name} · {result.Result_ID}</small></td><td>{result.Result_Value}</td><td>{result.Unit || "—"}</td><td>{result.Reference_Range}</td><td><span className={`lab-flag lab-flag-${statusClass(result.Flag)}`}>{result.Flag}</span></td><td>{!["Cancelled"].includes(request.Status) && <button type="button" className="lab-text-button" onClick={() => { setCorrection(result); setCorrectionValue(result.Result_Value); setCorrectionObservation(result.Observation || ""); setCorrectionReason(""); }}>Correct</button>}</td></tr>)}
        </tbody></table>{!patientResults.length && <div className="lab-empty-inline">Results will appear here after entry.</div>}</div>
        {request.Status === "Report Released" && <button type="button" className="lab-download-button" onClick={downloadReport} disabled={busy}>↓ Download released PDF report</button>}
      </div>

      <div className="lab-detail-section">
        <div className="lab-section-heading"><h3>Audit history</h3><span>Traceable actions</span></div>
        <div className="lab-audit-list">{(request.Audit_History || []).map((entry) => <div className="lab-audit-entry" key={entry.Audit_ID}><span className="lab-audit-dot" /><div><strong>{entry.Action}</strong><small>{entry.Timestamp} · {entry.Actor_ID} · {entry.Entity_Type} {entry.Entity_ID}</small>{entry.Details_JSON && <small>{entry.Details_JSON}</small>}</div></div>)}{!request.Audit_History?.length && <p className="lab-empty-inline">No actions recorded.</p>}</div>
      </div>

      {request.Status !== "Cancelled" && request.Status !== "Report Released" && <div className="lab-cancel-row"><button type="button" className="lab-danger-button" onClick={() => setCancelDialog(true)}>Cancel request</button></div>}

      {cancelDialog && <Modal title="Cancel test request" subtitle="A cancellation reason is required and will be audited." onClose={() => setCancelDialog(false)}><form className="lab-form" onSubmit={cancel}><label>Cancelled by<select required value={cancelActor} onChange={(event) => setCancelActor(event.target.value)}>{cancelActors.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label><label>Reason<textarea required value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} rows="3" /></label><div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={() => setCancelDialog(false)}>Keep request</button><button className="lab-danger-button" disabled={busy}>Confirm cancellation</button></div></form></Modal>}

      {rejectTarget && <Modal title={`Reject ${rejectTarget.Sample_ID}`} subtitle="Enter a reason so the sample can be recollected." onClose={() => setRejectTarget(null)}><form className="lab-form" onSubmit={rejectSample}><label>Recorded by<select required value={rejectActor} onChange={(event) => setRejectActor(event.target.value)}>{collectionActors.map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label><label>Rejection reason<textarea required value={rejectReason} onChange={(event) => setRejectReason(event.target.value)} rows="3" /></label><div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={() => setRejectTarget(null)}>Back</button><button className="lab-danger-button" disabled={busy}>Reject sample</button></div></form></Modal>}

      {correction && <Modal title={`Correct ${correction.Parameter_Name}`} subtitle="The prior result will be retained in the audit trail. Released reports require reverification." onClose={() => setCorrection(null)}><form className="lab-form" onSubmit={submitCorrection}><label>Corrected result *<input required value={correctionValue} onChange={(event) => setCorrectionValue(event.target.value)} /></label><label>Observation<textarea value={correctionObservation} onChange={(event) => setCorrectionObservation(event.target.value)} rows="2" /></label><label>Correction reason *<textarea required value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} rows="3" /></label><label>Corrected by<select value={collectionActor || resultActors[0]?.Staff_ID || ""} onChange={(event) => setCollectionActor(event.target.value)}>{[...resultActors, ...admins].filter((person, index, values) => values.findIndex((other) => other.Staff_ID === person.Staff_ID) === index).map((person) => <option key={person.Staff_ID} value={person.Staff_ID}>{person.Full_Name} · {person.Role}</option>)}</select></label><div className="lab-modal-actions"><button type="button" className="staff-secondary-button" onClick={() => setCorrection(null)}>Back</button><button className="add-patient-button" disabled={busy}>Save correction</button></div></form></Modal>}
    </Modal>
  );
}

export default function Laboratory() {
  const [summary, setSummary] = useState({ total_requests: 0, pending_requests: 0, samples_collected: 0, tests_in_progress: 0, completed_tests: 0, reports_awaiting_verification: 0 });
  const [catalogue, setCatalogue] = useState([]);
  const [patients, setPatients] = useState([]);
  const [staff, setStaff] = useState([]);
  const [requests, setRequests] = useState([]);
  const [technicians, setTechnicians] = useState([]);
  const [selectedRequest, setSelectedRequest] = useState(null);
  const [filters, setFilters] = useState({ q: "", status: "", test_id: "", priority: "", date_from: "", date_to: "", doctor_id: "", technician_id: "", patient_id: "" });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [requestFormOpen, setRequestFormOpen] = useState(false);
  const [editingCatalogueTest, setEditingCatalogueTest] = useState(null);
  const [catalogueEditorOpen, setCatalogueEditorOpen] = useState(false);
  const [lastUpdated, setLastUpdated] = useState("");

  const doctors = useMemo(() => staff.filter((person) => person.Role === "Doctor" && person.Employment_Status === "Active"), [staff]);

  const queryString = useMemo(() => {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params.toString();
  }, [filters]);

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [nextSummary, nextCatalogue, nextPatients, nextStaff, nextRequests, nextTechs] = await Promise.all([
        api("/laboratory/summary"),
        api("/laboratory/catalogue"),
        api("/patients"),
        api("/staff"),
        api(`/laboratory/requests${queryString ? `?${queryString}` : ""}`),
        api(`/laboratory/technicians/availability?on_date=${todayValue()}&at_time=${nowTimeValue()}`),
      ]);
      setSummary(nextSummary);
      setCatalogue(nextCatalogue);
      setPatients(nextPatients);
      setStaff(nextStaff);
      setRequests(nextRequests);
      setTechnicians(nextTechs);
      setLastUpdated(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setLoading(false);
    }
  }, [queryString]);

  useEffect(() => {
    const timer = window.setTimeout(loadInitial, filters.q ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [loadInitial, filters.q]);

  const refreshRequest = async (requestId) => {
    const [updatedRequest, updatedSummary, updatedRequests, updatedTechs] = await Promise.all([
      api(`/laboratory/requests/${encodeURIComponent(requestId)}`),
      api("/laboratory/summary"),
      api(`/laboratory/requests${queryString ? `?${queryString}` : ""}`),
      api(`/laboratory/technicians/availability?on_date=${todayValue()}&at_time=${nowTimeValue()}`),
    ]);
    setSelectedRequest(updatedRequest);
    setSummary(updatedSummary);
    setRequests(updatedRequests);
    setTechnicians(updatedTechs);
  };

  const setFilter = (key, value) => setFilters((current) => ({ ...current, [key]: value }));

  const notify = (message) => {
    setSuccess(message);
    window.setTimeout(() => setSuccess(""), 4500);
  };

  const onCreated = async (created) => {
    setRequestFormOpen(false);
    await loadInitial();
    setSelectedRequest(created);
    notify(`Request ${created.Lab_Request_ID} created.`);
  };

  const clearFilters = () => setFilters({ q: "", status: "", test_id: "", priority: "", date_from: "", date_to: "", doctor_id: "", technician_id: "", patient_id: "" });

  const refreshCatalogue = async () => {
    await loadInitial();
    setCatalogueEditorOpen(false);
    setEditingCatalogueTest(null);
    notify("Laboratory catalogue updated.");
  };

  const statCards = [
    ["Total requests", summary.total_requests, "All laboratory orders", "total"],
    ["Pending requests", summary.pending_requests, "Awaiting sample collection", "pending"],
    ["Samples collected", summary.samples_collected, "Ready for processing", "samples"],
    ["Tests in progress", summary.tests_in_progress, "In the laboratory", "progress"],
    ["Completed tests", summary.completed_tests, "Reports released", "completed"],
    ["Awaiting verification", summary.reports_awaiting_verification, "Results entered", "verification"],
  ];

  return (
    <section className="lab-page">
      <div className="lab-page-heading"><div><span className="dashboard-tag">LAB OPERATIONS</span><h2>Laboratory Management</h2><p>Manage test orders, specimen collection, results, verification and released reports.</p></div><button type="button" className="add-patient-button" onClick={() => setRequestFormOpen(true)}>＋ New test request</button></div>

      <div className="lab-demo-note">Demonstration workflow: selected staff IDs and role checks guide the lab steps, but this application does not authenticate users or enforce production access control. Seeded prices and reference ranges are examples only.</div>

      <div className="lab-stat-grid">{statCards.map(([label, value, foot, tone]) => <div className={`lab-stat-card lab-stat-${tone}`} key={label}><span>{label}</span><strong>{value}</strong><small>{foot}</small></div>)}</div>

      <div className="lab-toolbar"><div><strong>Test requests</strong><small>{lastUpdated ? `Updated ${lastUpdated}` : "Live from the Excel record store"}</small></div><button type="button" className="lab-refresh-button" onClick={loadInitial} disabled={loading}>{loading ? "Loading…" : "↻ Refresh"}</button></div>

      <div className="lab-filter-grid">
        <label className="lab-filter-search">Search<input placeholder="Request, patient, doctor or technician" value={filters.q} onChange={(event) => setFilter("q", event.target.value)} /></label>
        <label>Status<select value={filters.status} onChange={(event) => setFilter("status", event.target.value)}><option value="">All statuses</option>{["Requested", "Sample Collected", "In Progress", "Results Entered", "Verified", "Report Released", "Cancelled", "Sample Rejected", "Recollection Required"].map((status) => <option key={status}>{status}</option>)}</select></label>
        <label>Test<select value={filters.test_id} onChange={(event) => setFilter("test_id", event.target.value)}><option value="">All tests</option>{catalogue.map((test) => <option key={test.Test_ID} value={test.Test_ID}>{test.Test_Name}</option>)}</select></label>
        <label>Priority<select value={filters.priority} onChange={(event) => setFilter("priority", event.target.value)}><option value="">All priorities</option><option>Routine</option><option>Urgent</option><option>STAT</option></select></label>
        <label>Doctor<select value={filters.doctor_id} onChange={(event) => setFilter("doctor_id", event.target.value)}><option value="">All doctors</option>{doctors.map((doctor) => <option key={doctor.Staff_ID} value={doctor.Staff_ID}>{doctor.Full_Name}</option>)}</select></label>
        <label>Technician<select value={filters.technician_id} onChange={(event) => setFilter("technician_id", event.target.value)}><option value="">All technicians</option>{staff.filter((person) => person.Role === "Lab Technician").map((tech) => <option key={tech.Staff_ID} value={tech.Staff_ID}>{tech.Full_Name}</option>)}</select></label>
        <label>Patient<select value={filters.patient_id} onChange={(event) => setFilter("patient_id", event.target.value)}><option value="">All patients</option>{patients.map((patient) => <option key={patient.Patient_ID} value={patient.Patient_ID}>{patient.Full_Name} · {patient.Patient_ID}</option>)}</select></label>
        <label>From<input type="date" value={filters.date_from} onChange={(event) => setFilter("date_from", event.target.value)} /></label>
        <label>To<input type="date" value={filters.date_to} onChange={(event) => setFilter("date_to", event.target.value)} /></label>
        <button type="button" className="lab-clear-button" onClick={clearFilters}>Clear filters</button>
      </div>

      {error && <div className="lab-error" role="alert">{error}</div>}
      {success && <div className="lab-success" role="status">{success}</div>}
      <div className="lab-table-wrap lab-request-table-wrap">
        <table className="lab-table"><thead><tr><th>Request</th><th>Patient</th><th>Tests</th><th>Doctor</th><th>Priority</th><th>Requested</th><th>Status</th><th>Technician</th><th></th></tr></thead><tbody>
          {requests.map((request) => <tr key={request.Lab_Request_ID} onClick={() => setSelectedRequest(request)} className="lab-click-row"><td><strong>{request.Lab_Request_ID}</strong>{request.Appointment_ID && <small className="lab-cell-note">{request.Appointment_ID}</small>}</td><td>{request.Patient_Name}<small className="lab-cell-note">{request.Patient_ID}</small></td><td>{request.Test_Names?.join(", ")}</td><td>{request.Doctor_Name}<small className="lab-cell-note">{request.Referring_Doctor_ID}</small></td><td><span className={`lab-priority lab-priority-${statusClass(request.Priority)}`}>{request.Priority}</span></td><td>{formatDate(request.Requested_At)}</td><td><span className={`lab-status lab-status-${statusClass(request.Status)}`}>{request.Status}</span></td><td>{[...new Set((request.Samples || []).map((sample) => sample.Assigned_Technician_ID).filter(Boolean))].join(", ") || "—"}</td><td><button type="button" className="lab-text-button" onClick={(event) => { event.stopPropagation(); setSelectedRequest(request); }}>Open</button></td></tr>)}
        </tbody></table>
        {loading && <div className="lab-empty-state">Loading laboratory records…</div>}
        {!loading && !requests.length && <div className="lab-empty-state">No test requests match the selected filters.</div>}
      </div>

      <div className="lab-catalogue-section">
        <div className="lab-section-heading"><div><h3>Test catalogue</h3><p>Configure active tests, parameters, reference ranges, preparation notes, prices and processing times.</p></div><div className="lab-catalogue-actions"><span>{catalogue.filter((test) => test.Active).length} active</span><button type="button" className="lab-refresh-button" onClick={() => { setEditingCatalogueTest(null); setCatalogueEditorOpen(true); }}>＋ Add test</button></div></div>
        <div className="lab-catalogue-grid">{catalogue.map((test) => <article className={`lab-catalogue-card ${!test.Active ? "inactive" : ""}`} key={test.Test_ID}><div className="lab-catalogue-card-head"><span>{test.Category}</span><strong>{formatMoney(test.Price_INR)}</strong></div><h4>{test.Test_Name}</h4><p>{test.Sample_Type} · ~{test.Processing_Time_Hours} hours</p><small>{test.Preparation_Instructions || "No preparation notes configured."}</small><div className="lab-catalogue-card-foot"><span>{test.Active ? "Active" : "Inactive"}</span><span>{test.Demo_Data ? "Demonstration data" : "Configured"}</span><button type="button" className="lab-text-button" onClick={() => { setEditingCatalogueTest(test); setCatalogueEditorOpen(true); }}>Configure</button></div></article>)}</div>
        <p className="lab-demo-note">The seeded catalogue includes CBC, Blood Glucose, HbA1c, Lipid Profile, Liver Function, Kidney Function, Thyroid Profile, Urine Analysis, Vitamin D and Blood Group tests. Seeded prices and reference ranges are demonstration data only.</p>
      </div>

      {requestFormOpen && <LaboratoryRequestForm patients={patients} doctors={doctors} catalogue={catalogue.filter((test) => test.Active)} onClose={() => setRequestFormOpen(false)} onCreated={onCreated} />}
      {catalogueEditorOpen && <CatalogueEditor initial={editingCatalogueTest} onClose={() => { setCatalogueEditorOpen(false); setEditingCatalogueTest(null); }} onSaved={refreshCatalogue} />}
      {selectedRequest && <RequestDetails request={selectedRequest} staff={staff} technicians={technicians} refresh={refreshRequest} close={() => setSelectedRequest(null)} notify={notify} />}
    </section>
  );
}

export function PatientLaboratoryHistory({ patientId }) {
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    api(`/patients/${encodeURIComponent(patientId)}/laboratory-history`)
      .then((data) => { if (current) setRecords(data); })
      .catch((requestError) => { if (current) setError(requestError.message); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [patientId]);

  return (
    <section className="lab-patient-history">
      <div className="lab-section-heading"><div><h3>Laboratory history</h3><p>Requests and released reports linked to this patient.</p></div><span>{records.length}</span></div>
      {loading ? <div className="lab-empty-inline">Loading laboratory history…</div>
        : error ? <div className="lab-error">{error}</div>
          : records.length ? <div className="lab-table-wrap"><table className="lab-table"><thead><tr><th>Request</th><th>Tests</th><th>Date</th><th>Status</th><th>Report</th></tr></thead><tbody>{records.map((record) => <tr key={record.Lab_Request_ID}><td>{record.Lab_Request_ID}</td><td>{record.Test_Names?.join(", ")}</td><td>{formatDate(record.Requested_At)}</td><td><span className={`lab-status lab-status-${statusClass(record.Status)}`}>{record.Status}</span></td><td>{record.Status === "Report Released" ? <a className="lab-text-link" href={`${API}/laboratory/requests/${encodeURIComponent(record.Lab_Request_ID)}/report.pdf`} target="_blank" rel="noreferrer">Open report</a> : "Not released"}</td></tr>)}</tbody></table></div>
            : <div className="lab-empty-inline">No laboratory requests are recorded for this patient.</div>}
    </section>
  );
}
