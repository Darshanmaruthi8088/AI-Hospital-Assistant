import { useCallback, useEffect, useMemo, useState } from "react";
import "./Settings.css";

const API = "http://127.0.0.1:8000";
const DEFAULT_SETTINGS = {
  general: { hospitalName: "MediCare Hospital", logoDataUrl: "", address: "", email: "", contactNumber: "", timeZone: "Asia/Kolkata", language: "English", dateFormat: "DD/MM/YYYY" },
  appearance: { theme: "system", accentColor: "#147d79", fontSize: "medium" },
  appointments: { slotDurationMinutes: 30, tokenReset: "daily", tokenScope: "doctor", tokenStartNumber: 1, bookingLimitDays: 90, cancellationCutoffHours: 2 },
  laboratory: { reportHeader: "LABORATORY REPORT", reportFooter: "This report presents laboratory data only and does not provide a diagnosis or treatment recommendation.", requireVerification: true },
  ai: { ollamaModel: "llama3.2:3b", retrievalChunkCount: 3, distanceThreshold: 0.65 },
  notifications: { appointmentReminders: true, pendingLabTests: true, labReportAvailability: true, staffDutyAlerts: true, attendanceAlerts: true },
};

const SECTIONS = [
  ["general", "General", "Hospital identity and locale"],
  ["appearance", "Appearance", "Theme and readability"],
  ["appointments", "Appointments", "Booking rules and tokens"],
  ["laboratory", "Laboratory", "Catalogue and report settings"],
  ["ai", "AI Assistant", "Local model and knowledge base"],
  ["notifications", "Notifications", "In-app alerts"],
  ["data", "Data & Backup", "Storage and data protection"],
  ["security", "Security", "Accounts and permissions"],
  ["about", "About Software", "Application and service status"],
];

async function request(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail) ? payload.detail.map((item) => item.msg || JSON.stringify(item)).join("; ") : payload?.detail;
    throw new Error(detail || `Request failed (${response.status}).`);
  }
  return payload;
}

const jsonOptions = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const formatBytes = (value) => value < 1024 ? `${value} B` : value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / (1024 * 1024)).toFixed(1)} MB`;

function Field({ label, children, hint }) {
  return <label className="settings-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

function Toggle({ checked, onChange, label, detail }) {
  return (
    <label className="settings-toggle">
      <span><strong>{label}</strong>{detail && <small>{detail}</small>}</span>
      <input type="checkbox" checked={Boolean(checked)} onChange={(event) => onChange(event.target.checked)} />
      <i aria-hidden="true" />
    </label>
  );
}

function StatusPill({ ok, children }) {
  return <span className={`settings-status ${ok ? "is-ok" : "is-off"}`}><i />{children}</span>;
}

export function NotificationBell() {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const payload = await request("/notifications");
      setItems(payload.notifications || []);
      setError("");
    } catch (err) { setError(err.message); }
  }, []);
  useEffect(() => {
    const initialLoad = window.setTimeout(() => { void load(); }, 0);
    const timer = window.setInterval(load, 60000);
    return () => { window.clearTimeout(initialLoad); window.clearInterval(timer); };
  }, [load]);
  const unread = items.filter((item) => !item.read).length;
  const markRead = async () => {
    const ids = items.filter((item) => !item.read).map((item) => item.id);
    if (ids.length) {
      try { await request("/notifications/read", jsonOptions("POST", { notification_ids: ids })); await load(); }
      catch (err) { setError(err.message); }
    }
  };
  return (
    <div className="settings-notification-wrap">
      <button type="button" className="settings-notification-button" aria-label={`${unread} unread notifications`} onClick={() => setOpen((value) => !value)}>
        <span aria-hidden="true">🔔</span>{unread > 0 && <b>{unread > 99 ? "99+" : unread}</b>}
      </button>
      {open && <div className="settings-notification-popover">
        <div className="settings-notification-heading"><div><strong>Notifications</strong><small>{unread} unread</small></div><button type="button" onClick={markRead} disabled={!unread}>Mark all read</button></div>
        {error && <p className="settings-inline-error">{error}</p>}
        {!items.length ? <p className="settings-empty-note">No new in-app alerts.</p> : <ul>{items.slice(0, 8).map((item) => <li className={item.read ? "is-read" : ""} key={item.id}><strong>{item.title}</strong><span>{item.message}</span><small>{item.created_at?.replace("T", " ")}</small></li>)}</ul>}
      </div>}
    </div>
  );
}

export default function Settings({ onSettingsChange }) {
  const [section, setSection] = useState("general");
  const [draft, setDraft] = useState(DEFAULT_SETTINGS);
  const [capabilities, setCapabilities] = useState({ appointments: false, laboratory: false });
  const [catalogue, setCatalogue] = useState([]);
  const [catalogueDraft, setCatalogueDraft] = useState({});
  const [showNewTestForm, setShowNewTestForm] = useState(false);
  const [newTest, setNewTest] = useState({ Test_Name: "", Category: "", Sample_Type: "", Price_INR: "", Preparation_Instructions: "", Processing_Time_Hours: "4", Parameter_Name: "", Data_Type: "Numeric", Unit: "", Reference_Low: "", Reference_High: "", Qualitative_Reference: "" });
  const [catalogueBusy, setCatalogueBusy] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [rebuild, setRebuild] = useState({ state: "idle", progress: 0 });
  const [status, setStatus] = useState(null);
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const loadSettings = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [settingsResult, statusResult, catalogueResult, documentResult, notificationResult] = await Promise.allSettled([
        request("/settings"), request("/settings/status"), request("/laboratory/catalogue"),
        request("/settings/ai/knowledge/documents"), request("/notifications"),
      ]);
      if (settingsResult.status === "rejected") throw settingsResult.reason;
      setDraft(settingsResult.value.settings || DEFAULT_SETTINGS);
      setCapabilities(settingsResult.value.capabilities || {});
      if (statusResult.status === "fulfilled") setStatus(statusResult.value);
      if (catalogueResult.status === "fulfilled") {
        setCatalogue(catalogueResult.value || []);
        const initial = {};
        for (const test of catalogueResult.value || []) {
          initial[test.Test_ID] = { Price_INR: test.Price_INR, Processing_Time_Hours: test.Processing_Time_Hours,
            Active: test.Active,
            Parameters: (test.Parameters || []).map((parameter) => ({ ...parameter })) };
        }
        setCatalogueDraft(initial);
      }
      if (documentResult.status === "fulfilled") { setDocuments(documentResult.value.documents || []); setRebuild(documentResult.value.rebuild || { state: "idle", progress: 0 }); }
      if (notificationResult.status === "fulfilled") setNotifications(notificationResult.value.notifications || []);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => { void loadSettings(); }, 0);
    return () => window.clearTimeout(initialLoad);
  }, [loadSettings]);

  useEffect(() => {
    if (!["queued", "running"].includes(rebuild.state)) return undefined;
    const timer = window.setInterval(async () => {
      try {
        const [docResult, statusResult] = await Promise.all([request("/settings/ai/knowledge/documents"), request("/settings/status")]);
        setDocuments(docResult.documents || []); setRebuild(docResult.rebuild || { state: "idle", progress: 0 }); setStatus(statusResult);
      } catch (err) { setError(err.message); }
    }, 1400);
    return () => window.clearInterval(timer);
  }, [rebuild.state]);

  const availableModels = useMemo(() => {
    const values = status?.ai?.available_models || [];
    if (draft.ai.ollamaModel && !values.includes(draft.ai.ollamaModel)) return [draft.ai.ollamaModel, ...values];
    return values;
  }, [status, draft.ai.ollamaModel]);

  const update = (group, key, value) => setDraft((current) => ({ ...current, [group]: { ...current[group], [key]: value } }));
  const updateCatalogue = (testId, key, value) => setCatalogueDraft((current) => ({ ...current, [testId]: { ...current[testId], [key]: value } }));
  const updateParameter = (testId, parameterId, key, value) => setCatalogueDraft((current) => ({
    ...current, [testId]: { ...current[testId], Parameters: current[testId].Parameters.map((parameter) => parameter.Parameter_ID === parameterId ? { ...parameter, [key]: value } : parameter) },
  }));

  const save = async () => {
    setSaving(true); setError(""); setMessage("");
    try {
      const response = await request("/settings", jsonOptions("PUT", { settings: draft }));
      setDraft(response.settings);
      if (section === "laboratory" && capabilities.laboratory) {
        setCatalogueBusy(true);
        for (const test of catalogue) {
          const value = catalogueDraft[test.Test_ID];
          if (!value) continue;
          await request(`/laboratory/catalogue/${encodeURIComponent(test.Test_ID)}`, jsonOptions("PUT", {
            Price_INR: Number(value.Price_INR), Processing_Time_Hours: Number(value.Processing_Time_Hours), Active: value.Active,
          }));
          for (const parameter of value.Parameters || []) {
            const payload = parameter.Data_Type === "Numeric"
              ? { Reference_Low: parameter.Reference_Low === "" ? null : Number(parameter.Reference_Low), Reference_High: parameter.Reference_High === "" ? null : Number(parameter.Reference_High), Unit: parameter.Unit || "" }
              : { Qualitative_Reference: parameter.Qualitative_Reference || "" };
            await request(`/laboratory/catalogue/${encodeURIComponent(test.Test_ID)}/parameters/${encodeURIComponent(parameter.Parameter_ID)}`, jsonOptions("PUT", payload));
          }
        }
        const refreshed = await request("/laboratory/catalogue"); setCatalogue(refreshed);
        const next = {}; for (const test of refreshed) next[test.Test_ID] = { Price_INR: test.Price_INR, Processing_Time_Hours: test.Processing_Time_Hours, Active: test.Active, Parameters: (test.Parameters || []).map((parameter) => ({ ...parameter })) };
        setCatalogueDraft(next);
      }
      onSettingsChange?.(response.settings);
      setMessage("Settings saved and applied.");
      const latestStatus = await request("/settings/status"); setStatus(latestStatus);
    } catch (err) { setError(err.message); }
    finally { setSaving(false); setCatalogueBusy(false); }
  };

  const restoreDefaults = async () => {
    if (!window.confirm("Restore all settings to their defaults? This will not change existing appointment dates or times.")) return;
    setSaving(true); setError(""); setMessage("");
    try {
      const response = await request("/settings/restore-defaults", { method: "POST" });
      setDraft(response.settings); onSettingsChange?.(response.settings); setMessage("Default settings restored.");
    } catch (err) { setError(err.message); }
    finally { setSaving(false); }
  };

  const testConnection = async () => {
    setTesting(true); setError(""); setMessage("");
    try {
      const response = await request("/settings/ai/ollama/test", { method: "POST" });
      setStatus((current) => ({ ...current, ai: { ...current?.ai, ...response } }));
      setMessage(response.model_available ? "Ollama is connected and the configured model is available." : "Ollama is connected, but that model is not installed locally.");
    } catch (err) { setError(err.message); }
    finally { setTesting(false); }
  };

  const uploadDocument = async (event) => {
    const file = event.target.files?.[0]; event.target.value = "";
    if (!file) return;
    setUploading(true); setError(""); setMessage("");
    try {
      const body = new FormData(); body.append("file", file);
      const result = await request("/settings/ai/knowledge/documents", { method: "POST", body });
      setMessage(`${result.filename} uploaded. Rebuild embeddings to activate it.`);
      const refreshed = await request("/settings/ai/knowledge/documents"); setDocuments(refreshed.documents || []);
    } catch (err) { setError(err.message); }
    finally { setUploading(false); }
  };

  const deleteDocument = async (filename) => {
    if (!window.confirm(`Delete ${filename} from the hospital knowledge source files? Rebuild embeddings afterwards to remove its indexed chunks.`)) return;
    try {
      const result = await request(`/settings/ai/knowledge/documents/${encodeURIComponent(filename)}`, { method: "DELETE" });
      setMessage(result.message); const refreshed = await request("/settings/ai/knowledge/documents"); setDocuments(refreshed.documents || []);
    } catch (err) { setError(err.message); }
  };

  const startRebuild = async () => {
    setError(""); setMessage("");
    try { const result = await request("/settings/ai/knowledge/rebuild", { method: "POST" }); setRebuild(result); }
    catch (err) { setError(err.message); }
  };

  const createCatalogueTest = async (event) => {
    event.preventDefault(); setCatalogueBusy(true); setError(""); setMessage("");
    const parameter = newTest.Data_Type === "Numeric"
      ? { Parameter_Name: newTest.Parameter_Name, Data_Type: "Numeric", Unit: newTest.Unit, Reference_Low: Number(newTest.Reference_Low), Reference_High: Number(newTest.Reference_High) }
      : { Parameter_Name: newTest.Parameter_Name, Data_Type: "Qualitative", Qualitative_Reference: newTest.Qualitative_Reference || "" };
    try {
      await request("/laboratory/catalogue", jsonOptions("POST", {
        Test_Name: newTest.Test_Name, Category: newTest.Category, Sample_Type: newTest.Sample_Type,
        Price_INR: Number(newTest.Price_INR), Preparation_Instructions: newTest.Preparation_Instructions,
        Processing_Time_Hours: Number(newTest.Processing_Time_Hours), Active: true, Parameters: [parameter],
      }));
      const refreshed = await request("/laboratory/catalogue"); setCatalogue(refreshed);
      const next = {}; for (const test of refreshed) next[test.Test_ID] = { Price_INR: test.Price_INR, Processing_Time_Hours: test.Processing_Time_Hours, Active: test.Active, Parameters: (test.Parameters || []).map((item) => ({ ...item })) };
      setCatalogueDraft(next); setNewTest({ Test_Name: "", Category: "", Sample_Type: "", Price_INR: "", Preparation_Instructions: "", Processing_Time_Hours: "4", Parameter_Name: "", Data_Type: "Numeric", Unit: "", Reference_Low: "", Reference_High: "", Qualitative_Reference: "" });
      setShowNewTestForm(false); setMessage("Laboratory test added to the catalogue.");
    } catch (err) { setError(err.message); }
    finally { setCatalogueBusy(false); }
  };

  const uploadLogo = (event) => {
    const file = event.target.files?.[0]; event.target.value = "";
    if (!file) return;
    if (!["image/png", "image/jpeg"].includes(file.type) || file.size > 512 * 1024) { setError("Choose a PNG or JPEG image smaller than 512 KB."); return; }
    const reader = new FileReader(); reader.onload = () => update("general", "logoDataUrl", String(reader.result || "")); reader.onerror = () => setError("The logo image could not be read."); reader.readAsDataURL(file);
  };

  const selected = SECTIONS.find(([id]) => id === section);
  return (
    <section className="settings-page">
      <div className="settings-page-heading">
        <div><span className="dashboard-tag">PREFERENCES</span><h2>Settings</h2><p>Configure hospital operations, appearance and local AI services.</p></div>
        <div className="settings-heading-actions"><button className="settings-secondary-button" type="button" onClick={restoreDefaults} disabled={saving}>Restore Defaults</button><button className="settings-primary-button" type="button" onClick={save} disabled={loading || saving}>{saving ? "Saving…" : "Save Changes"}</button></div>
      </div>
      {(error || message) && <div className={`settings-alert ${error ? "is-error" : "is-success"}`} role="status">{error || message}</div>}
      {loading ? <div className="settings-loading"><span className="settings-spinner" /> Loading settings and system status…</div> : <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings categories">{SECTIONS.map(([id, label, hint]) => {
          const disabled = (id === "appointments" && !capabilities.appointments) || (id === "laboratory" && !capabilities.laboratory);
          return <button type="button" key={id} className={section === id ? "active" : ""} onClick={() => { setSection(id); setError(""); setMessage(""); }}><strong>{label}</strong><small>{hint}</small>{disabled && <em>Unavailable</em>}</button>;
        })}</nav>
        <div className="settings-content">
          <div className="settings-section-heading"><div><h3>{selected?.[1]}</h3><p>{selected?.[2]}</p></div><span className="settings-unsaved-mark">Local configuration</span></div>

          {section === "general" && <div className="settings-form-grid">
            <Field label="Hospital name"><input value={draft.general.hospitalName} onChange={(event) => update("general", "hospitalName", event.target.value)} maxLength={120} /></Field>
            <Field label="Hospital logo" hint="PNG or JPEG up to 512 KB. Stored locally and shown in generated laboratory reports."><div className="settings-logo-field">{draft.general.logoDataUrl && <img src={draft.general.logoDataUrl} alt="Hospital logo preview" />}<input type="file" accept="image/png,image/jpeg" onChange={uploadLogo} /><button type="button" className="settings-text-button" onClick={() => update("general", "logoDataUrl", "")} disabled={!draft.general.logoDataUrl}>Remove logo</button></div></Field>
            <Field label="Address"><textarea rows="3" value={draft.general.address} onChange={(event) => update("general", "address", event.target.value)} maxLength={500} /></Field>
            <Field label="Hospital email"><input type="email" value={draft.general.email} onChange={(event) => update("general", "email", event.target.value)} /></Field>
            <Field label="Contact number"><input type="tel" value={draft.general.contactNumber} onChange={(event) => update("general", "contactNumber", event.target.value)} /></Field>
            <Field label="Time zone"><select value={draft.general.timeZone} onChange={(event) => update("general", "timeZone", event.target.value)}>{["Asia/Kolkata", "UTC", "Asia/Dubai", "Europe/London", "America/New_York", "America/Los_Angeles", "Asia/Singapore"].map((zone) => <option key={zone}>{zone}</option>)}</select></Field>
            <Field label="Language"><select value={draft.general.language} onChange={(event) => update("general", "language", event.target.value)}><option>English</option><option>Hindi</option><option>Kannada</option><option>Tamil</option><option>Telugu</option><option>Malayalam</option></select></Field>
            <Field label="Date format"><select value={draft.general.dateFormat} onChange={(event) => update("general", "dateFormat", event.target.value)}><option>DD/MM/YYYY</option><option>MM/DD/YYYY</option><option>YYYY-MM-DD</option></select></Field>
            <div className="settings-note settings-span-all">Hospital name and contact information appear in the application shell and newly generated laboratory reports.</div>
          </div>}

          {section === "appearance" && <div className="settings-form-grid">
            <Field label="Theme"><select value={draft.appearance.theme} onChange={(event) => update("appearance", "theme", event.target.value)}><option value="light">Light</option><option value="dark">Dark</option><option value="system">Follow device settings</option></select></Field>
            <Field label="Accent colour"><div className="settings-color-field"><input type="color" value={draft.appearance.accentColor} onChange={(event) => update("appearance", "accentColor", event.target.value)} /><input value={draft.appearance.accentColor} onChange={(event) => update("appearance", "accentColor", event.target.value)} pattern="#[0-9A-Fa-f]{6}" /></div></Field>
            <Field label="Font size"><select value={draft.appearance.fontSize} onChange={(event) => update("appearance", "fontSize", event.target.value)}><option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option></select></Field>
            <div className="settings-preview-card" style={{ "--preview-accent": draft.appearance.accentColor }}><span>PREVIEW</span><strong>MediCare Hospital</strong><p>Appointment Management</p><button type="button">Primary action</button></div>
          </div>}

          {section === "appointments" && (capabilities.appointments ? <div className="settings-form-grid">
            <Field label="Default slot duration" hint="Only applies to new bookings. Existing appointment dates and start times are unchanged."><select value={draft.appointments.slotDurationMinutes} onChange={(event) => update("appointments", "slotDurationMinutes", Number(event.target.value))}>{[15, 20, 30, 45, 60].map((value) => <option key={value} value={value}>{value} minutes</option>)}</select></Field>
            <Field label="Token reset"><select value={draft.appointments.tokenReset} onChange={(event) => update("appointments", "tokenReset", event.target.value)}><option value="daily">Reset each day</option><option value="never">Continue across days</option></select></Field>
            <Field label="Token sequence scope"><select value={draft.appointments.tokenScope} onChange={(event) => update("appointments", "tokenScope", event.target.value)}><option value="doctor">Separate sequence per doctor</option><option value="hospital">Shared hospital sequence</option></select></Field>
            <Field label="First token number"><input type="number" min="1" max="9999" value={draft.appointments.tokenStartNumber} onChange={(event) => update("appointments", "tokenStartNumber", Number(event.target.value))} /></Field>
            <Field label="Booking horizon"><div className="settings-suffix-input"><input type="number" min="1" max="365" value={draft.appointments.bookingLimitDays} onChange={(event) => update("appointments", "bookingLimitDays", Number(event.target.value))} /><span>days</span></div></Field>
            <Field label="Cancellation cutoff"><div className="settings-suffix-input"><input type="number" min="0" max="168" value={draft.appointments.cancellationCutoffHours} onChange={(event) => update("appointments", "cancellationCutoffHours", Number(event.target.value))} /><span>hours before visit</span></div></Field>
            <div className="settings-note settings-span-all">Slot availability continues to follow the doctor's assigned duty hours. Previous appointment dates and start times are not rewritten when these defaults change.</div>
          </div> : <UnavailableModule label="Appointment module is not available." />)}

          {section === "laboratory" && (capabilities.laboratory ? <div className="settings-lab-content">
            <div className="settings-form-grid">
              <Field label="Report header"><input value={draft.laboratory.reportHeader} onChange={(event) => update("laboratory", "reportHeader", event.target.value)} maxLength={300} /></Field>
              <Field label="Report footer"><textarea rows="3" value={draft.laboratory.reportFooter} onChange={(event) => update("laboratory", "reportFooter", event.target.value)} maxLength={2000} /></Field>
            </div>
            <Toggle checked={draft.laboratory.requireVerification} onChange={(value) => update("laboratory", "requireVerification", value)} label="Require reviewer verification before report release" detail="When disabled, a report can be released after results have been entered. This changes future release checks." />
            <div className="settings-catalogue-heading"><div><h4>Test catalogue and reference ranges</h4><p>Edits apply to the existing Excel catalogue; previously entered results retain their captured ranges.</p></div><div className="settings-catalogue-actions"><span>{catalogue.length} tests</span><button type="button" className="settings-secondary-button" onClick={() => setShowNewTestForm((value) => !value)}>{showNewTestForm ? "Close form" : "Add test"}</button></div></div>
            {showNewTestForm && <form className="settings-new-test-form" onSubmit={createCatalogueTest}><h5>Add a catalogue test</h5><div className="settings-form-grid"><Field label="Test name"><input required value={newTest.Test_Name} onChange={(event) => setNewTest((current) => ({ ...current, Test_Name: event.target.value }))} /></Field><Field label="Category"><input required value={newTest.Category} onChange={(event) => setNewTest((current) => ({ ...current, Category: event.target.value }))} /></Field><Field label="Sample type"><input required value={newTest.Sample_Type} onChange={(event) => setNewTest((current) => ({ ...current, Sample_Type: event.target.value }))} /></Field><Field label="Price (INR)"><input required type="number" min="0" step="0.01" value={newTest.Price_INR} onChange={(event) => setNewTest((current) => ({ ...current, Price_INR: event.target.value }))} /></Field><Field label="Processing time (hours)"><input required type="number" min="0.1" step="0.1" value={newTest.Processing_Time_Hours} onChange={(event) => setNewTest((current) => ({ ...current, Processing_Time_Hours: event.target.value }))} /></Field><Field label="Preparation instructions"><input value={newTest.Preparation_Instructions} onChange={(event) => setNewTest((current) => ({ ...current, Preparation_Instructions: event.target.value }))} /></Field><Field label="First parameter name"><input required value={newTest.Parameter_Name} onChange={(event) => setNewTest((current) => ({ ...current, Parameter_Name: event.target.value }))} /></Field><Field label="Parameter type"><select value={newTest.Data_Type} onChange={(event) => setNewTest((current) => ({ ...current, Data_Type: event.target.value }))}><option>Numeric</option><option>Qualitative</option></select></Field>{newTest.Data_Type === "Numeric" ? <><Field label="Unit"><input value={newTest.Unit} onChange={(event) => setNewTest((current) => ({ ...current, Unit: event.target.value }))} /></Field><Field label="Reference low"><input required type="number" step="any" value={newTest.Reference_Low} onChange={(event) => setNewTest((current) => ({ ...current, Reference_Low: event.target.value }))} /></Field><Field label="Reference high"><input required type="number" step="any" value={newTest.Reference_High} onChange={(event) => setNewTest((current) => ({ ...current, Reference_High: event.target.value }))} /></Field></> : <Field label="Approved qualitative values"><input required value={newTest.Qualitative_Reference} placeholder="Negative;Trace" onChange={(event) => setNewTest((current) => ({ ...current, Qualitative_Reference: event.target.value }))} /></Field>}</div><div className="settings-new-test-actions"><button type="button" className="settings-secondary-button" onClick={() => setShowNewTestForm(false)}>Cancel</button><button className="settings-primary-button" disabled={catalogueBusy}>{catalogueBusy ? "Adding…" : "Create test"}</button></div></form>}
            {catalogueBusy && <p className="settings-note">Saving catalogue changes…</p>}
            <div className="settings-catalogue-list">{catalogue.map((test) => {
              const value = catalogueDraft[test.Test_ID] || { Parameters: [] };
              return <details className="settings-test-card" key={test.Test_ID}><summary><span><strong>{test.Test_Name}</strong><small>{test.Category} · {test.Test_ID}</small></span><span>{test.Active ? "Active" : "Inactive"}</span></summary>
                <div className="settings-test-edit"><Field label="Price (INR)"><input type="number" min="0" step="0.01" value={value.Price_INR ?? ""} onChange={(event) => updateCatalogue(test.Test_ID, "Price_INR", event.target.value)} /></Field><Field label="Processing time (hours)"><input type="number" min="0.1" step="0.1" value={value.Processing_Time_Hours ?? ""} onChange={(event) => updateCatalogue(test.Test_ID, "Processing_Time_Hours", event.target.value)} /></Field><Field label="Catalogue status"><select value={String(value.Active !== false)} onChange={(event) => updateCatalogue(test.Test_ID, "Active", event.target.value === "true")}><option value="true">Active</option><option value="false">Inactive</option></select></Field></div>
                <div className="settings-parameters">{(value.Parameters || []).map((parameter) => <div className="settings-parameter-row" key={parameter.Parameter_ID}><strong>{parameter.Parameter_Name}</strong>{parameter.Data_Type === "Numeric" ? <><label>Low<input type="number" step="any" value={parameter.Reference_Low ?? ""} onChange={(event) => updateParameter(test.Test_ID, parameter.Parameter_ID, "Reference_Low", event.target.value)} /></label><label>High<input type="number" step="any" value={parameter.Reference_High ?? ""} onChange={(event) => updateParameter(test.Test_ID, parameter.Parameter_ID, "Reference_High", event.target.value)} /></label><label>Unit<input value={parameter.Unit || ""} onChange={(event) => updateParameter(test.Test_ID, parameter.Parameter_ID, "Unit", event.target.value)} /></label></> : <label className="settings-qualitative-range">Allowed values<input value={parameter.Qualitative_Reference || ""} onChange={(event) => updateParameter(test.Test_ID, parameter.Parameter_ID, "Qualitative_Reference", event.target.value)} /></label>}</div>)}</div>
              </details>;
            })}</div>
            <p className="settings-note">Catalogue changes update the existing test records. Seeded reference ranges are demonstrations; configure values approved by your laboratory.</p>
          </div> : <UnavailableModule label="Laboratory module is not available." />)}

          {section === "ai" && <div className="settings-ai-content">
            <div className="settings-ai-status-grid"><div><span>Ollama connection</span><StatusPill ok={Boolean(status?.ai?.connected)}>{status?.ai?.connected ? "Connected" : "Unavailable"}</StatusPill></div><div><span>Configured model</span><StatusPill ok={Boolean(status?.ai?.model_available)}>{draft.ai.ollamaModel}{status?.ai?.model_available ? " · installed" : " · not installed"}</StatusPill></div><div><span>Embedding model</span><strong>{status?.ai?.embedding_model || "sentence-transformers/all-MiniLM-L6-v2"}</strong></div><div><span>ChromaDB collection</span><strong>{status?.knowledge_base?.collection_name || "hospital_documents"}</strong></div><div><span>Knowledge documents</span><strong>{status?.knowledge_base?.document_count ?? documents.length}</strong></div><div><span>Indexed chunks</span><strong>{status?.knowledge_base?.chunk_count ?? "—"}</strong></div></div>
            <div className="settings-form-grid">
              <Field label="Local Ollama model"><select value={draft.ai.ollamaModel} onChange={(event) => update("ai", "ollamaModel", event.target.value)}>{!availableModels.length && <option value={draft.ai.ollamaModel}>{draft.ai.ollamaModel}</option>}{availableModels.map((model) => <option key={model}>{model}</option>)}</select><small>Only models returned by the local Ollama service are listed, along with the currently configured name.</small></Field>
              <Field label="Retrieval chunks per question" hint="Allowed: 1–10 matching chunks."><input type="number" min="1" max="10" value={draft.ai.retrievalChunkCount} onChange={(event) => update("ai", "retrievalChunkCount", Number(event.target.value))} /></Field>
              <Field label="Maximum retrieval distance" hint="Allowed: 0–2. Smaller values are more restrictive."><input type="number" min="0" max="2" step="0.01" value={draft.ai.distanceThreshold} onChange={(event) => update("ai", "distanceThreshold", Number(event.target.value))} /></Field>
              <div className="settings-action-field"><button type="button" className="settings-secondary-button" onClick={testConnection} disabled={testing}>{testing ? "Testing…" : "Test Ollama connection"}</button>{status?.ai?.error && <small>{status.ai.error}</small>}</div>
            </div>
            <div className="settings-documents-heading"><div><h4>Hospital knowledge documents</h4><p>Upload UTF-8 text or Markdown documents up to 5 MB. New or deleted files require an embedding rebuild.</p></div><label className="settings-secondary-button settings-upload-button">{uploading ? "Uploading…" : "Upload document"}<input type="file" accept=".txt,.md,text/plain,text/markdown" onChange={uploadDocument} disabled={uploading} /></label></div>
            <div className="settings-document-list">{documents.map((document) => <div key={document.filename}><span><strong>{document.filename}</strong><small>{formatBytes(document.size_bytes)}</small></span><button type="button" className="settings-danger-button" onClick={() => deleteDocument(document.filename)}>Delete</button></div>)}{!documents.length && <p className="settings-empty-note">No supported source documents found.</p>}</div>
            <div className="settings-rebuild"><div><strong>Rebuild document embeddings</strong><small>{rebuild.message || "Re-index all supported source documents in the local ChromaDB collection."}</small>{rebuild.error && <p className="settings-inline-error">{rebuild.error}</p>}</div><button type="button" className="settings-primary-button" disabled={["queued", "running"].includes(rebuild.state)} onClick={startRebuild}>{["queued", "running"].includes(rebuild.state) ? `${rebuild.progress || 1}%` : "Rebuild embeddings"}</button></div>
            {["queued", "running"].includes(rebuild.state) && <div className="settings-progress"><span style={{ width: `${Math.max(rebuild.progress || 1, 2)}%` }} /></div>}
            <p className="settings-note">Citation checks and existing patient-data handling remain in the current RAG routes. Appointment and lab questions continue using structured records where applicable.</p>
          </div>}

          {section === "notifications" && <div className="settings-notification-settings"><p className="settings-note">Alerts are generated from local appointment, laboratory, duty and attendance records. The notification bell refreshes automatically once a minute.</p>
            <Toggle checked={draft.notifications.appointmentReminders} onChange={(value) => update("notifications", "appointmentReminders", value)} label="Appointment reminders" detail="Scheduled appointments within the next 24 hours." />
            <Toggle checked={draft.notifications.pendingLabTests} onChange={(value) => update("notifications", "pendingLabTests", value)} label="Pending laboratory work" detail="Open requests awaiting collection, processing or results." />
            <Toggle checked={draft.notifications.labReportAvailability} onChange={(value) => update("notifications", "labReportAvailability", value)} label="Laboratory report availability" detail="Reports that have been released." />
            <Toggle checked={draft.notifications.staffDutyAlerts} onChange={(value) => update("notifications", "staffDutyAlerts", value)} label="Staff duty alerts" detail="Active duty assignments for today." />
            <Toggle checked={draft.notifications.attendanceAlerts} onChange={(value) => update("notifications", "attendanceAlerts", value)} label="Attendance alerts" detail="Active assignments without an attendance record." />
            <div className="settings-notification-preview"><h4>Current in-app alerts</h4>{notifications.length ? notifications.slice(0, 8).map((item) => <div key={item.id}><strong>{item.title}</strong><span>{item.message}</span></div>) : <p className="settings-empty-note">No alerts match the enabled rules right now.</p>}</div>
          </div>}

          {section === "data" && <div className="settings-data-content"><div className="settings-data-summary"><span>Tracked workbook storage</span><strong>{formatBytes(status?.storage?.total_bytes || 0)}</strong><small>Excel records and JSON configuration on this machine</small></div><div className="settings-storage-list">{(status?.storage?.files || []).map((file) => <div key={file.name}><span><strong>{file.name}</strong><small>{file.available ? formatBytes(file.size_bytes) : "Not initialized"}</small></span><StatusPill ok={file.available}>{file.available ? "Available" : "Missing"}</StatusPill></div>)}<div><span><strong>ChromaDB vector store</strong><small>{status?.storage?.chroma_directory || "data/chroma_db"}</small></span><StatusPill ok={Boolean(status?.knowledge_base?.available)}>{status?.knowledge_base?.available ? "Available" : "Unavailable"}</StatusPill></div></div><div className="settings-unavailable-card"><span>Administrative access required</span><h4>Exports, backups and restore are unavailable</h4><p>Authentication and server-enforced administrator roles are not implemented. Record exports, backup creation, backup listing and restore operations are disabled so patient data is not exposed through unprotected endpoints.</p><div className="settings-disabled-actions"><button type="button" disabled>Export records</button><button type="button" disabled>Create backup</button><button type="button" disabled>Restore backup</button></div></div></div>}

          {section === "security" && <div className="settings-security-content"><div className="settings-security-banner"><span>Unavailable</span><h4>User accounts and role enforcement are not implemented</h4><p>This application has no sign-in, password store, or authenticated identity. Backend requests are currently not authorized by role, so the role names below are a planning reference only and do not grant permissions.</p></div><div className="settings-role-grid">{["Administrator", "Receptionist", "Doctor", "Lab Technician", "Lab Reviewer", "HR Manager"].map((role) => <div key={role}><strong>{role}</strong><span>Unavailable</span></div>)}</div><div className="settings-note">Passwords are not stored in settings.json. Existing laboratory role fields are workflow labels, not authentication controls. Sensitive data exports and backup actions remain disabled.</div></div>}

          {section === "about" && <div className="settings-about-content"><div className="settings-about-title"><div className="settings-about-logo">M</div><div><span>APPLICATION</span><h4>{status?.application?.name || "MediCare AI Hospital Assistant"}</h4><small>Version {status?.application?.version || "1.0.0"}</small></div></div><div className="settings-about-grid"><div><span>Technology stack</span><p>{(status?.application?.stack || ["React", "Vite", "JavaScript", "CSS", "FastAPI", "Pydantic", "openpyxl", "ChromaDB", "Ollama"]).join(" · ")}</p></div><div><span>Developer</span><p>{status?.application?.developer || "MediCare project team"}</p></div><div><span>Backend API</span><StatusPill ok={Boolean(status?.backend?.connected)}>{status?.backend?.status || "Unavailable"}</StatusPill></div><div><span>Local AI service</span><StatusPill ok={Boolean(status?.ai?.connected)}>{status?.ai?.connected ? "Ollama connected" : "Ollama unavailable"}</StatusPill></div><div><span>Knowledge base</span><StatusPill ok={Boolean(status?.knowledge_base?.available)}>{status?.knowledge_base?.available ? `${status.knowledge_base.document_count} documents · ${status.knowledge_base.chunk_count} chunks` : "Unavailable"}</StatusPill></div><div><span>Embedding model</span><p>{status?.ai?.embedding_model || "sentence-transformers/all-MiniLM-L6-v2"}</p></div></div></div>}
        </div>
      </div>}
    </section>
  );
}

function UnavailableModule({ label }) { return <div className="settings-unavailable-card"><span>Module unavailable</span><h4>{label}</h4><p>Settings for this section remain disabled until the corresponding backend module is available.</p></div>; }
