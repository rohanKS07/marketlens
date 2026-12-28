/**
 * Reusable safe HTML renderers (sparklines, source footers, provider modal, skeletons).
 */

import { escapeHtml, formatCompactCurrency, formatPrice, formatTimestamp, getTimezone, renderStatusBadge, safeUrl } from "./format.js";

/* ---------- Local Watchlist (browser-only, zero server storage) ---------- */
export function getWatchlist() {
  try {
    const raw = JSON.parse(localStorage.getItem("ml_watchlist") || "[]");
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

export function isWatchlisted(symbol) {
  return getWatchlist().includes(String(symbol || "").toUpperCase());
}

export function toggleWatchlist(symbol) {
  const sym = String(symbol || "").toUpperCase();
  const list = getWatchlist();
  const idx = list.indexOf(sym);
  if (idx >= 0) list.splice(idx, 1);
  else list.push(sym);
  try {
    localStorage.setItem("ml_watchlist", JSON.stringify(list));
  } catch {
    // ignore storage errors
  }
  return idx < 0;
}

/* ---------- Groww-style Performance Low-High Range Bar ---------- */
export function renderRangeBar(label, low, high, current, currency = null) {
  if (low === null || high === null || low === undefined || high === undefined) {
    return `
      <div class="range-bar-card">
        <div class="range-bar-head"><span>${escapeHtml(label)}</span><span class="range-bar-na">N/A</span></div>
        <div class="range-track"></div>
      </div>
    `;
  }
  const lo = Number(low);
  const hi = Number(high);
  const cur = current !== null && current !== undefined ? Number(current) : lo;
  const pct = hi > lo ? Math.max(2, Math.min(98, ((cur - lo) / (hi - lo)) * 100)) : 50;
  return `
    <div class="range-bar-card">
      <div class="range-bar-head">
        <span><small>Low</small> <strong class="tabular">${escapeHtml(formatPrice(lo, currency))}</strong></span>
        <span class="range-bar-title">${escapeHtml(label)}</span>
        <span><small>High</small> <strong class="tabular">${escapeHtml(formatPrice(hi, currency))}</strong></span>
      </div>
      <div class="range-track" aria-label="${escapeHtml(label)}: low ${lo}, high ${hi}, current ${cur}">
        <div class="range-fill" style="width:${pct.toFixed(1)}%;"></div>
        <div class="range-needle" style="left:${pct.toFixed(1)}%;"></div>
      </div>
    </div>
  `;
}

/* ---------- Groww-style Revenue / Profit Bar Chart ---------- */
export function renderFinancialBars(statement, metricKind = "revenue", currency = null) {
  if (!statement || !statement.available || !statement.periods?.length) {
    return `<p style="color:var(--ink-muted);font-size:13px;margin:8px 0;">Chart unavailable for this statement.</p>`;
  }
  const targetRow =
    metricKind === "profit"
      ? statement.rows.find((r) => r.label === "Net Profit")
      : statement.rows.find((r) => r.label.includes("Revenue"));
  if (!targetRow) {
    return `<p style="color:var(--ink-muted);font-size:13px;margin:8px 0;">Series not available.</p>`;
  }
  // Display oldest -> newest left-to-right for intuitive reading
  const periods = [...statement.periods].reverse();
  const vals = [...targetRow.values].reverse();
  const absMax = Math.max(...vals.map((v) => (v !== null ? Math.abs(Number(v)) : 0)), 1);
  return `
    <div class="fin-bars-wrap" role="img" aria-label="${escapeHtml(targetRow.label)} bar chart">
      ${periods
        .map((p, i) => {
          const v = vals[i];
          const pct = v !== null ? Math.max(4, (Math.abs(Number(v)) / absMax) * 100) : 0;
          const neg = v !== null && Number(v) < 0;
          return `
            <div class="fin-bar-col">
              <div class="fin-bar-val tabular">${v !== null ? escapeHtml(formatCompactCurrency(v, currency)) : "N/A"}</div>
              <div class="fin-bar-track">
                <div class="fin-bar-rect ${neg ? "is-neg" : ""}" style="height:${pct.toFixed(1)}%;"></div>
              </div>
              <div class="fin-bar-lbl">${escapeHtml(p)}</div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

/* ---------- Screener-style Financial Statement Table ---------- */
export function renderStatementTable(statement) {
  if (!statement || !statement.available || !statement.rows?.length) {
    return `<p style="color:var(--ink-muted);margin:10px 0;">${escapeHtml(statement?.notes || "Statement unavailable from this data source.")}</p>`;
  }
  const cur = statement.currency;
  const headerCols = statement.periods.map((p) => `<th class="num">${escapeHtml(p)}</th>`).join("");
  const bodyRows = statement.rows
    .map((row) => {
      const cells = row.values
        .map((v) => {
          if (v === null || v === undefined) return `<td class="num is-na">N/A</td>`;
          const text =
            row.unit === "currency"
              ? formatPrice(v, cur)
              : formatCompactCurrency(v, cur);
          return `<td class="num">${escapeHtml(text)}</td>`;
        })
        .join("");
      return `<tr class="${row.is_highlight ? "is-highlight-row" : ""}"><td class="stmt-row-label">${escapeHtml(row.label)}</td>${cells}</tr>`;
    })
    .join("");
  return `
    <div class="table-wrap stmt-table-wrap">
      <table class="data-table stmt-table">
        <thead><tr><th>Line Item (${escapeHtml(cur || "—")})</th>${headerCols}</tr></thead>
        <tbody>${bodyRows}</tbody>
      </table>
    </div>
  `;
}

/* ---------- Groww-style Shareholding SVG Donut ---------- */
export function renderShareholdingDonut(sh) {
  if (!sh || !sh.available) {
    return `<p style="color:var(--ink-muted);margin:0;">${escapeHtml(sh?.notes || "Shareholding data unavailable.")}</p>`;
  }
  const slices = [
    { label: "Insiders / Promoters", val: sh.insiders_percent ?? 0, color: "#0a7a5c" },
    { label: "Institutions (FII / DII / MF)", val: sh.institutions_percent ?? 0, color: "#1d5fb8" },
    { label: "Public & Others", val: sh.public_other_percent ?? 0, color: "#94a3b8" },
  ].filter((s) => s.val > 0);
  const total = slices.reduce((acc, s) => acc + s.val, 0) || 1;
  const r = 46;
  const circ = 2 * Math.PI * r;
  let offset = 0;
  const circles = slices
    .map((s) => {
      const dash = (s.val / total) * circ;
      const el = `<circle cx="64" cy="64" r="${r}" fill="transparent" stroke="${s.color}" stroke-width="20" stroke-dasharray="${dash.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 64 64)"></circle>`;
      offset += dash;
      return el;
    })
    .join("");
  const legend = slices
    .map(
      (s) => `
      <div class="sh-legend-row">
        <span class="sh-dot" style="background:${s.color};"></span>
        <span>${escapeHtml(s.label)}</span>
        <strong class="tabular">${s.val.toFixed(2)}%</strong>
      </div>
    `
    )
    .join("");
  return `
    <div class="sh-grid">
      <svg width="128" height="128" viewBox="0 0 128 128" aria-label="Shareholding pattern donut chart">${circles}<text x="64" y="68" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">Ownership</text></svg>
      <div class="sh-legend">
        ${legend}
        ${sh.institutions_count ? `<div class="sh-note">${sh.institutions_count.toLocaleString("en-US")} reporting institution(s)</div>` : ""}
        <div class="sh-note">${escapeHtml(sh.notes || "")}</div>
      </div>
    </div>
  `;
}

export function renderSparkline(points, width = 88, height = 28) {
  if (!points || points.length < 2) {
    return `<svg width="${width}" height="${height}" aria-hidden="true"></svg>`;
  }
  const vals = points.map((p) => Number(p.close)).filter((v) => !Number.isNaN(v));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const isUp = vals[vals.length - 1] >= vals[0];
  const color = isUp ? "var(--gain)" : "var(--loss)";
  const coords = vals
    .map((v, i) => {
      const x = (i / (vals.length - 1)) * width;
      const y = height - 3 - ((v - min) / span) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" fill="none" aria-hidden="true">
    <polyline points="${coords}" stroke="${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"></polyline>
  </svg>`;
}

export function renderSourceFooter(meta) {
  if (!meta) return "";
  const tz = getTimezone();
  const srcUrl = safeUrl(meta.source_url);
  const srcHtml = srcUrl
    ? `<a href="${escapeHtml(srcUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(meta.source_name)}</a>`
    : `<strong>${escapeHtml(meta.source_name)}</strong>`;
  const cacheLabel = meta.cache_status === "hit" ? " • Cache hit" : meta.cache_status === "static_demo" ? " • Local synthetic fixture" : "";
  return `
    <div class="source-footer">
      <div>
        Source: ${srcHtml}${cacheLabel} • ${escapeHtml(meta.update_cadence || "")}
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <span>As of: ${escapeHtml(formatTimestamp(meta.as_of || meta.fetched_at, tz))}</span>
        ${renderStatusBadge(meta.data_status, meta.is_stale)}
      </div>
    </div>
  `;
}

export function renderSourcesModalContent(status) {
  if (!status) return `<p>Unable to load provider metadata.</p>`;
  const tz = getTimezone();
  const cache = status.cache_stats || {};
  const cards = (status.providers || [])
    .map((p) => {
      const docUrl = safeUrl(p.docs_url);
      const envList = p.required_env_vars && p.required_env_vars.length
        ? p.required_env_vars.map((e) => `<code>${escapeHtml(e)}</code>`).join(", ")
        : "None (local built-in)";
      return `
        <div class="provider-card ${p.active ? "is-active" : ""}">
          <div class="provider-card-head">
            <div>
              <strong>${escapeHtml(p.display_name)}</strong>
              ${p.active ? `<span class="badge badge-live" style="margin-left:6px;">ACTIVE</span>` : ""}
              ${p.is_demo ? `<span class="badge badge-demo" style="margin-left:6px;">SYNTHETIC</span>` : ""}
            </div>
            <div>${p.configured ? `<span class="badge badge-neutral">Configured</span>` : `<span class="badge badge-unavailable">Missing Key</span>`}</div>
          </div>
          <div class="provider-meta-grid">
            <div><strong>Coverage:</strong> ${escapeHtml(p.coverage)}</div>
            <div><strong>Cadence:</strong> ${escapeHtml(p.update_cadence)}</div>
            <div><strong>Rate limits:</strong> ${escapeHtml(p.rate_limits)}</div>
            <div><strong>Env vars:</strong> ${envList}</div>
            <div><strong>Capabilities:</strong>
              ${p.supports_history ? "History" : "—"} ·
              ${p.supports_fundamentals ? "Fundamentals" : "—"} ·
              ${p.supports_events ? "Events" : "—"} ·
              ${p.supports_benchmarks ? "Benchmarks" : "—"}
            </div>
            <div><strong>Docs:</strong> ${docUrl ? `<a href="${escapeHtml(docUrl)}" target="_blank" rel="noopener noreferrer">Official docs</a>` : "Local fixture"}</div>
          </div>
          <p style="margin:8px 0 0;font-size:12px;color:var(--ink-muted);"><strong>Licensing:</strong> ${escapeHtml(p.licensing_notes)}</p>
        </div>
      `;
    })
    .join("");

  return `
    <div style="font-size:13px;color:var(--ink-secondary);">
      <p style="margin:0 0 6px;"><strong>Selection reason:</strong> ${escapeHtml(status.selection_reason)}</p>
      <p style="margin:0 0 6px;"><strong>LLM Analysis:</strong> ${escapeHtml(status.llm_mode)} &nbsp;|&nbsp; <strong>Server time:</strong> ${escapeHtml(formatTimestamp(status.server_time_utc, tz))}</p>
      <p style="margin:0;"><strong>Server Cache:</strong> ${Number(cache.entries || 0)} active entries · ${Number(cache.hits || 0)} hits / ${Number(cache.misses || 0)} misses (${Number(cache.hit_rate_percent || 0)}% hit rate)</p>
    </div>
    ${cards}
    <p style="margin:0;font-size:11.8px;color:var(--ink-muted);">API keys are loaded exclusively on the server via environment variables and are never sent to the browser.</p>
  `;
}

export function renderDiscoverySkeleton() {
  return `
    <div class="pulse-grid" aria-busy="true" aria-label="Loading market pulse">
      ${[1, 2, 3, 4].map(() => `<div class="skeleton-card" style="height:74px;"></div>`).join("")}
    </div>
    <div class="skeleton-card" style="height:120px;margin-bottom:16px;"></div>
    <div class="skeleton-card" style="height:360px;"></div>
  `;
}

export function renderDetailSkeleton() {
  return `
    <div class="skeleton-card" style="height:110px;margin-bottom:16px;"></div>
    <div class="skeleton-card" style="height:380px;margin-bottom:16px;"></div>
    <div class="skeleton-card" style="height:280px;"></div>
  `;
}
