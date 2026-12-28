/**
 * Safe API client for MarketLens backend routes.
 */

export class ApiError extends Error {
  constructor(message, { status = 0, code = "network_error", retryAfter = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

async function fetchJson(url, { signal } = {}) {
  let response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError("Network error while contacting the MarketLens server. Check that it is running.", {
      code: "network_error",
    });
  }

  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    const message =
      (body && typeof body.message === "string" && body.message) ||
      `Request failed with HTTP ${response.status}.`;
    const code = (body && typeof body.error_code === "string" && body.error_code) || `http_${response.status}`;
    const retryAfter = (body && body.retry_after_seconds) || null;
    throw new ApiError(message, { status: response.status, code, retryAfter });
  }

  return body;
}

function buildQuery(params) {
  const sp = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== null && v !== undefined && String(v).trim() !== "") {
      sp.set(k, String(v).trim());
    }
  });
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export const api = {
  getStatus: (opts) => fetchJson("/api/status", opts),
  getMarketPulse: (opts) => fetchJson("/api/market-pulse", opts),
  getFacets: (opts) => fetchJson("/api/discovery/facets", opts),
  searchStocks: (params, opts) => fetchJson(`/api/stocks/search${buildQuery(params)}`, opts),
  getStockDetail: (symbol, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}${buildQuery({ exchange })}`, opts),
  getHistory: (symbol, range, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/history${buildQuery({ range, exchange })}`, opts),
  getAnalysis: (symbol, range, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/analysis${buildQuery({ range, exchange })}`, opts),
  getFinancials: (symbol, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/financials${buildQuery({ exchange })}`, opts),
  getTechnicals: (symbol, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/technicals${buildQuery({ exchange })}`, opts),
  getPeers: (symbol, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/peers${buildQuery({ exchange })}`, opts),
  getOutlook: (symbol, exchange, opts) =>
    fetchJson(`/api/stocks/${encodeURIComponent(symbol)}/outlook${buildQuery({ exchange })}`, opts),
  exportCsvUrl: (symbol, exchange) =>
    `/api/stocks/${encodeURIComponent(symbol)}/export.csv${buildQuery({ exchange })}`,
};
