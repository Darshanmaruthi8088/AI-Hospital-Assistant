let current = { timeZone: "Asia/Kolkata", language: "English", dateFormat: "DD/MM/YYYY" };

const LOCALES = { English: "en-IN", Hindi: "hi-IN", Kannada: "kn-IN", Tamil: "ta-IN", Telugu: "te-IN", Malayalam: "ml-IN" };

export function setDisplayPreferences(general = {}) {
  current = { ...current, ...general };
  const locale = LOCALES[current.language] || "en-IN";
  document.documentElement.lang = locale;
  document.documentElement.dataset.dateFormat = current.dateFormat;
}

export function formatConfiguredDate(value) {
  if (!value) return "—";
  const match = String(value).slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return value;
  const [, year, month, day] = match;
  if (current.dateFormat === "MM/DD/YYYY") return `${month}/${day}/${year}`;
  if (current.dateFormat === "YYYY-MM-DD") return `${year}-${month}-${day}`;
  return `${day}/${month}/${year}`;
}

export function formatConfiguredDateTime(value, options = { dateStyle: "medium", timeStyle: "short" }) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const locale = LOCALES[current.language] || "en-IN";
  try {
    return new Intl.DateTimeFormat(locale, { ...options, timeZone: current.timeZone }).format(parsed);
  } catch {
    return new Intl.DateTimeFormat("en-IN", options).format(parsed);
  }
}

export function formatConfiguredTime(value) {
  if (!value) return "—";
  const [hour = "0", minute = "0"] = String(value).split(":");
  const date = new Date();
  date.setHours(Number(hour), Number(minute), 0, 0);
  return new Intl.DateTimeFormat(LOCALES[current.language] || "en-IN", { timeStyle: "short" }).format(date);
}
