/**
 * Formatting, escaping, and provenance helpers.
 * Strictly distinguishes unavailable (null/undefined) from legitimate zero values.
 */

export function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function safeUrl(url) {
  if (!url) return null;
  try {
    const parsed = new URL(url, window.location.origin);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

export function currencySymbol(currency) {
  if (!currency) return "";
  const map = { INR: "₹", USD: "$", EUR: "€", GBP: "£", JPY: "¥" };
  return map[currency.toUpperCase()] || `${currency.toUpperCase()} `;
}

export function formatPrice(value, currency = null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "N/A";
  }
  const num = Number(value);
  const sym = currencySymbol(currency);
  const locale = currency === "INR" ? "en-IN" : "en-US";
  const formatted = num.toLocaleString(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${sym}${formatted}`;
}

export function formatCompactCurrency(value, currency = null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "N/A";
  }
  const num = Number(value);
  const sym = currencySymbol(currency);
  const abs = Math.abs(num);
  if (currency === "INR") {
    if (abs >= 1e9) return `${sym}${(num / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 0 })} Cr`;
    if (abs >= 1e7) return `${sym}${(num / 1e7).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Cr`;
    if (abs >= 1e5) return `${sym}${(num / 1e5).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} L`;
    return `${sym}${num.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
  }
  if (abs >= 1e12) return `${sym}${(num / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${sym}${(num / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sym}${(num / 1e6).toFixed(2)}M`;
  return `${sym}${num.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export function formatVolume(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "N/A";
  }
  const num = Number(value);
  if (num === 0) return "0";
  if (num >= 1e9) return `${(num / 1e9).toFixed(2)}B`;
  if (num >= 1e6) return `${(num / 1e6).toFixed(2)}M`;
  if (num >= 1e3) return `${(num / 1e3).toFixed(1)}K`;
  return num.toLocaleString("en-US");
}

export function formatMetric(metric, currency = null) {
  if (!metric || metric.value === null || metric.value === undefined || metric.available === false) {
    return { text: "N/A", isUnavailable: true };
  }
  const num = Number(metric.value);
  if (Number.isNaN(num)) return { text: "N/A", isUnavailable: true };
  switch (metric.unit) {
    case "currency_large":
      return { text: formatCompactCurrency(num, currency), isUnavailable: false };
    case "currency":
      return { text: formatPrice(num, currency), isUnavailable: false };
    case "percent":
      return { text: `${num.toFixed(2)}%`, isUnavailable: false };
    case "multiple":
      return { text: `${num.toFixed(2)}x`, isUnavailable: false };
    case "ratio":
      return { text: num.toFixed(2), isUnavailable: false };
    default:
      return { text: num.toLocaleString("en-US", { maximumFractionDigits: 2 }), isUnavailable: false };
  }
}

export function formatTimestamp(isoString, timeZone = "UTC") {
  if (!isoString) return "Timestamp unavailable";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "Timestamp unavailable";
  const tzLabels = {
    UTC: "UTC",
    "Asia/Kolkata": "IST",
    "America/New_York": "ET",
  };
  try {
    const formatted = new Intl.DateTimeFormat("en-GB", {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone,
    }).format(dt);
    return `${formatted} ${tzLabels[timeZone] || timeZone}`;
  } catch {
    return `${dt.toISOString().slice(0, 16).replace("T", " ")} UTC`;
  }
}

export function formatDateShort(isoString, timeZone = "UTC") {
  if (!isoString) return "N/A";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "N/A";
  try {
    return new Intl.DateTimeFormat("en-GB", {
      year: "numeric",
      month: "short",
      day: "2-digit",
      timeZone,
    }).format(dt);
  } catch {
    return isoString.slice(0, 10);
  }
}

export function renderDelta(change, changePercent, currency = null) {
  if (changePercent === null || changePercent === undefined || Number.isNaN(Number(changePercent))) {
    return `<span class="delta delta-flat">— N/A</span>`;
  }
  const pct = Number(changePercent);
  const absVal = change !== null && change !== undefined ? Number(change) : null;
  let cls = "delta-flat";
  let arrow = "•";
  let sign = "";
  if (pct > 0) {
    cls = "delta-up";
    arrow = "▲";
    sign = "+";
  } else if (pct < 0) {
    cls = "delta-down";
    arrow = "▼";
    sign = "";
  }
  const absPart =
    absVal !== null && !Number.isNaN(absVal)
      ? `${absVal > 0 ? "+" : ""}${formatPrice(absVal, currency)} `
      : "";
  return `<span class="delta ${cls}" aria-label="${pct > 0 ? "Up" : pct < 0 ? "Down" : "Flat"} ${Math.abs(pct).toFixed(2)} percent">${arrow} ${absPart}(${sign}${pct.toFixed(2)}%)</span>`;
}

export function renderStatusBadge(status, isStale = false) {
  const map = {
    live: { cls: "badge-live", label: "● LIVE" },
    delayed: { cls: "badge-delayed", label: "◷ DELAYED" },
    end_of_day: { cls: "badge-eod", label: "▤ EOD" },
    cached: { cls: "badge-cached", label: "↻ CACHED" },
    demo: { cls: "badge-demo", label: "◆ DEMO" },
    unavailable: { cls: "badge-unavailable", label: "✕ UNAVAILABLE" },
  };
  const cfg = map[status] || { cls: "badge-neutral", label: escapeHtml(status || "UNKNOWN") };
  const staleHtml = isStale ? ` <span class="badge badge-stale" title="Timestamp older than freshness window">⚠ STALE</span>` : "";
  return `<span class="badge ${cfg.cls}">${cfg.label}</span>${staleHtml}`;
}

export function getTimezone() {
  try {
    return localStorage.getItem("ml_timezone") || "UTC";
  } catch {
    return "UTC";
  }
}

export function setTimezone(tz) {
  try {
    localStorage.setItem("ml_timezone", tz);
  } catch {
    // ignore storage errors
  }
}
