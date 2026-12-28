/**
 * Reusable safe HTML renderers (sparklines, source footers, provider modal, skeletons).
 */

import { escapeHtml, formatTimestamp, getTimezone, renderStatusBadge, safeUrl } from "./format.js";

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
