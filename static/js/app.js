/**
 * MarketLens SPA Controller.
 * Connects discovery, search, stock detail, interactive canvas chart,
 * evidence-based price-movement analysis, and provider transparency modal.
 */

import { api } from "./api.js";
import { MarketChart } from "./chart.js";
import {
  escapeHtml,
  formatCompactCurrency,
  formatMetric,
  formatPrice,
  formatTimestamp,
  formatVolume,
  getTimezone,
  renderDelta,
  renderStatusBadge,
  safeUrl,
  setTimezone,
} from "./format.js";
import {
  getWatchlist,
  isWatchlisted,
  renderDetailSkeleton,
  renderDiscoverySkeleton,
  renderFinancialBars,
  renderRangeBar,
  renderShareholdingDonut,
  renderSourceFooter,
  renderSourcesModalContent,
  renderSparkline,
  renderStatementTable,
  toggleWatchlist,
} from "./ui.js";

const state = {
  status: null,
  facets: null,
  pulse: [],
  filters: {
    q: "",
    sector: "",
    industry: "",
    domain: "",
    exchange: "",
    sort: "name",
  },
  onlyWatchlist: false,
  viewMode: "table", // "table" | "cards"
  selectedRange: "1M",
  chartMode: "area",
  showBenchmark: true,
  showSector: false,
  showSma20: false,
  showSma50: false,
  stmtTab: "quarterly", // "quarterly" | "annual" | "balance" | "cashflow"
  finBarMetric: "revenue", // "revenue" | "profit"
  finBarPeriod: "annual", // "quarterly" | "annual"
  activeChart: null,
  searchTimer: null,
  searchAbort: null,
  dropdownResults: [],
  dropdownIndex: -1,
  route: { name: "home", symbol: null, exchange: null },
};

const appRoot = document.getElementById("app-root");
const modeBannerContainer = document.getElementById("mode-banner-container");
const headerSourceLabel = document.getElementById("header-source-label");
const statusModalBtn = document.getElementById("status-modal-btn");
const footerSourcesBtn = document.getElementById("footer-sources-btn");
const sourcesModal = document.getElementById("sources-modal");
const sourcesModalBody = document.getElementById("sources-modal-body");
const sourcesModalClose = document.getElementById("sources-modal-close");
const searchInput = document.getElementById("global-search");
const searchDropdown = document.getElementById("search-dropdown");
const themeToggle = document.getElementById("theme-toggle");
const tzSelect = document.getElementById("timezone-select");
const brandLink = document.getElementById("brand-link");

function parseRoute() {
  const path = window.location.pathname;
  const match = path.match(/^\/stock\/([^/]+)\/([^/]+)\/?$/i);
  if (match) {
    return {
      name: "detail",
      exchange: decodeURIComponent(match[1]).toUpperCase(),
      symbol: decodeURIComponent(match[2]).toUpperCase(),
    };
  }
  const matchShort = path.match(/^\/stock\/([^/]+)\/?$/i);
  if (matchShort) {
    return {
      name: "detail",
      exchange: null,
      symbol: decodeURIComponent(matchShort[1]).toUpperCase(),
    };
  }
  return { name: "home", symbol: null, exchange: null };
}

function navigate(path) {
  if (window.location.pathname !== path) {
    window.history.pushState({}, "", path);
  }
  hideDropdown();
  handleRoute();
}

function stockHref(symbol, exchange) {
  return exchange
    ? `/stock/${encodeURIComponent(exchange)}/${encodeURIComponent(symbol)}`
    : `/stock/${encodeURIComponent(symbol)}`;
}

function cleanupChart() {
  if (state.activeChart) {
    state.activeChart.destroy();
    state.activeChart = null;
  }
}

/* ---------- Theme & Timezone ---------- */
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  const sun = document.getElementById("theme-icon-sun");
  const moon = document.getElementById("theme-icon-moon");
  if (theme === "dark") {
    sun.classList.add("hidden");
    moon.classList.remove("hidden");
  } else {
    sun.classList.remove("hidden");
    moon.classList.add("hidden");
  }
  try {
    localStorage.setItem("ml_theme", theme);
  } catch {
    // ignore
  }
  window.dispatchEvent(new CustomEvent("ml-theme-change", { detail: { theme } }));
}

function initPreferences() {
  let savedTheme = "light";
  try {
    savedTheme =
      localStorage.getItem("ml_theme") ||
      (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  } catch {
    savedTheme = "light";
  }
  applyTheme(savedTheme);
  tzSelect.value = getTimezone();

  themeToggle.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  });

  tzSelect.addEventListener("change", () => {
    setTimezone(tzSelect.value);
    handleRoute();
  });
}

/* ---------- Status Banner & Modal ---------- */
function renderHeaderStatus() {
  const s = state.status;
  if (!s) return;
  statusModalBtn.classList.remove("is-demo", "is-live", "is-error");
  if (s.is_demo_mode) {
    statusModalBtn.classList.add("is-demo");
    headerSourceLabel.textContent = "DEMO DATA";
    modeBannerContainer.innerHTML = `
      <div class="mode-banner">
        <div class="container mode-banner-inner">
          <div class="mode-banner-text">
            <strong>◆ Demo Mode:</strong>
            <span>Displaying synthetic data for fictional companies — not live quotes, real filings, or investment advice.</span>
          </div>
          <button type="button" class="mode-banner-link" id="banner-sources-link">Configure live provider →</button>
        </div>
      </div>
    `;
    document.getElementById("banner-sources-link")?.addEventListener("click", openSourcesModal);
  } else {
    const activeCap = (s.providers || []).find((p) => p.active);
    if (activeCap && !activeCap.configured) {
      statusModalBtn.classList.add("is-error");
      headerSourceLabel.textContent = "KEY MISSING";
      modeBannerContainer.innerHTML = `
        <div class="mode-banner is-error">
          <div class="container mode-banner-inner">
            <div class="mode-banner-text">
              <strong>⚠ Provider Unavailable:</strong>
              <span>${escapeHtml(s.selection_reason)}</span>
            </div>
            <button type="button" class="mode-banner-link" id="banner-sources-link">View details</button>
          </div>
        </div>
      `;
      document.getElementById("banner-sources-link")?.addEventListener("click", openSourcesModal);
    } else {
      statusModalBtn.classList.add("is-live");
      if (s.active_provider === "yahoo") {
        headerSourceLabel.textContent = "LIVE · DELAYED";
        modeBannerContainer.innerHTML = `
          <div class="mode-banner" style="background:var(--accent-blue-soft);border-bottom-color:var(--accent-blue);color:var(--accent-blue);">
            <div class="container mode-banner-inner">
              <div class="mode-banner-text">
                <strong>◷ Actual Market Data (Delayed / EOD):</strong>
                <span>Real NSE (.NS), BSE (.BO), and global equities via open-source Yahoo Finance + live news via Google News RSS. Not an exchange-licensed real-time trading feed.</span>
              </div>
              <button type="button" class="mode-banner-link" id="banner-sources-link">Sources &amp; caveats →</button>
            </div>
          </div>
        `;
        document.getElementById("banner-sources-link")?.addEventListener("click", openSourcesModal);
      } else {
        headerSourceLabel.textContent = s.active_provider_name.split(" ")[0].toUpperCase();
        modeBannerContainer.innerHTML = "";
      }
    }
  }
}

async function openSourcesModal() {
  sourcesModal.classList.remove("hidden");
  sourcesModalBody.innerHTML = `<p>Refreshing provider diagnostics…</p>`;
  try {
    state.status = await api.getStatus();
    renderHeaderStatus();
    sourcesModalBody.innerHTML = renderSourcesModalContent(state.status);
  } catch (err) {
    sourcesModalBody.innerHTML = `<div class="warning-box">${escapeHtml(err.message)}</div>`;
  }
}

function closeSourcesModal() {
  sourcesModal.classList.add("hidden");
}

/* ---------- Instant Search Dropdown ---------- */
function hideDropdown() {
  searchDropdown.classList.add("hidden");
  searchInput.setAttribute("aria-expanded", "false");
  state.dropdownIndex = -1;
}

function renderDropdown(items, query, errorMsg = null) {
  if (errorMsg) {
    searchDropdown.innerHTML = `<div class="dropdown-empty">${escapeHtml(errorMsg)}</div>`;
  } else if (!items.length) {
    searchDropdown.innerHTML = `<div class="dropdown-empty">No stocks matched “${escapeHtml(query)}”. Try a ticker, company name, or exchange.</div>`;
  } else {
    searchDropdown.innerHTML = items
      .map(
        (s, idx) => `
        <button type="button" role="option" class="dropdown-item ${idx === state.dropdownIndex ? "active" : ""}" data-idx="${idx}" data-sym="${escapeHtml(s.symbol)}" data-exc="${escapeHtml(s.exchange)}">
          <div>
            <div><span class="ticker-code">${escapeHtml(s.symbol)}</span> <span class="badge badge-exchange">${escapeHtml(s.exchange)}</span></div>
            <div style="font-size:12.5px;color:var(--ink-secondary);">${escapeHtml(s.name)}</div>
          </div>
          <div style="text-align:right;">
            <div class="tabular" style="font-weight:700;font-size:13px;">${escapeHtml(formatPrice(s.latest_price, s.currency))}</div>
            <div style="font-size:11.5px;display:flex;align-items:center;justify-content:flex-end;gap:5px;margin-top:2px;">
              ${s.change_percent !== null ? renderDelta(null, s.change_percent) : ""}
              ${renderStatusBadge(s.meta?.data_status, s.meta?.is_stale)}
            </div>
          </div>
        </button>
      `
      )
      .join("");
    searchDropdown.querySelectorAll(".dropdown-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        navigate(stockHref(btn.dataset.sym, btn.dataset.exc));
      });
    });
  }
  searchDropdown.classList.remove("hidden");
  searchInput.setAttribute("aria-expanded", "true");
}

function initSearch() {
  searchInput.addEventListener("input", () => {
    const q = searchInput.value.trim();
    clearTimeout(state.searchTimer);
    if (!q) {
      hideDropdown();
      return;
    }
    if (q.length < 2) {
      searchDropdown.innerHTML = `<div class="dropdown-empty">Type at least 2 characters to search live tickers…</div>`;
      searchDropdown.classList.remove("hidden");
      searchInput.setAttribute("aria-expanded", "true");
      return;
    }
    searchDropdown.innerHTML = `<div class="dropdown-empty">Searching “${escapeHtml(q)}”…</div>`;
    searchDropdown.classList.remove("hidden");
    searchInput.setAttribute("aria-expanded", "true");
    state.searchTimer = setTimeout(async () => {
      if (state.searchAbort) state.searchAbort.abort();
      state.searchAbort = new AbortController();
      try {
        const res = await api.searchStocks({ q, limit: 8 }, { signal: state.searchAbort.signal });
        state.dropdownResults = res.results || [];
        state.dropdownIndex = -1;
        renderDropdown(state.dropdownResults, q);
      } catch (err) {
        if (err.name === "AbortError") return;
        renderDropdown([], q, err.message);
      }
    }, 450);
  });

  searchInput.addEventListener("keydown", (ev) => {
    const open = !searchDropdown.classList.contains("hidden");
    if (ev.key === "ArrowDown" && open && state.dropdownResults.length) {
      ev.preventDefault();
      state.dropdownIndex = (state.dropdownIndex + 1) % state.dropdownResults.length;
      renderDropdown(state.dropdownResults, searchInput.value.trim());
    } else if (ev.key === "ArrowUp" && open && state.dropdownResults.length) {
      ev.preventDefault();
      state.dropdownIndex =
        state.dropdownIndex <= 0 ? state.dropdownResults.length - 1 : state.dropdownIndex - 1;
      renderDropdown(state.dropdownResults, searchInput.value.trim());
    } else if (ev.key === "Enter") {
      if (open && state.dropdownIndex >= 0 && state.dropdownResults[state.dropdownIndex]) {
        ev.preventDefault();
        const picked = state.dropdownResults[state.dropdownIndex];
        navigate(stockHref(picked.symbol, picked.exchange));
      } else {
        const q = searchInput.value.trim();
        state.filters.q = q;
        hideDropdown();
        if (state.route.name !== "home") {
          navigate("/");
        } else {
          loadDiscoveryResults();
        }
      }
    } else if (ev.key === "Escape") {
      hideDropdown();
      searchInput.blur();
    }
  });

  document.addEventListener("click", (ev) => {
    if (!searchInput.contains(ev.target) && !searchDropdown.contains(ev.target)) {
      hideDropdown();
    }
  });

  document.addEventListener("keydown", (ev) => {
    if (
      ev.key === "/" &&
      document.activeElement.tagName !== "INPUT" &&
      document.activeElement.tagName !== "TEXTAREA" &&
      document.activeElement.tagName !== "SELECT"
    ) {
      ev.preventDefault();
      searchInput.focus();
    }
  });
}

/* ---------- Home / Discovery View ---------- */
async function renderHome() {
  cleanupChart();
  appRoot.innerHTML = renderDiscoverySkeleton();

  const [facetsRes, pulseRes] = await Promise.allSettled([
    api.getFacets(),
    api.getMarketPulse(),
  ]);
  state.facets = facetsRes.status === "fulfilled" ? facetsRes.value : null;
  state.pulse = pulseRes.status === "fulfilled" ? pulseRes.value : [];

  const tz = getTimezone();
  const pulseHtml = state.pulse.length
    ? `<div class="pulse-grid" aria-label="Market pulse benchmarks">
        ${state.pulse
          .map((b) => {
            const pts = b.points || [];
            const last = pts.length ? pts[pts.length - 1].close : null;
            const prev = pts.length >= 2 ? pts[0].close : null;
            const chg = last !== null && prev ? last - prev : null;
            const pct = chg !== null && prev ? (chg / prev) * 100 : null;
            const displayPulseName = (b.name || b.symbol).replace(/\s*\(Synthetic\)\s*$/i, "");
            return `
              <div class="pulse-card">
                <div class="pulse-top">
                  <span class="pulse-name" title="${escapeHtml(b.name)}">${escapeHtml(displayPulseName)}</span>
                  ${renderStatusBadge(b.meta?.data_status)}
                </div>
                <div class="pulse-bottom">
                  <div>
                    <div class="pulse-price">${escapeHtml(last !== null ? last.toLocaleString("en-US", { maximumFractionDigits: 1 }) : "N/A")}</div>
                    <div style="font-size:11.8px;">${renderDelta(null, pct)} <span style="color:var(--ink-muted);">1M</span></div>
                  </div>
                  ${renderSparkline(pts, 78, 26)}
                </div>
              </div>
            `;
          })
          .join("")}
      </div>`
    : "";

  const facets = state.facets;
  const savedCount = getWatchlist().length;
  const sectorChips = facets?.sectors?.length
    ? [
        `<button type="button" class="chip ${!state.filters.sector && !state.onlyWatchlist ? "active" : ""}" data-sector="">All Sectors <span class="chip-count">${facets.total_stocks}</span></button>`,
        `<button type="button" id="chip-watchlist" class="chip ${state.onlyWatchlist ? "active" : ""}" title="Show only your saved stocks (stored locally in this browser)">★ Watchlist <span class="chip-count">${savedCount}</span></button>`,
        ...facets.sectors.map(
          (s) => `<button type="button" class="chip ${state.filters.sector === s.name && !state.onlyWatchlist ? "active" : ""}" data-sector="${escapeHtml(s.name)}" title="${escapeHtml(s.description || "")}">${escapeHtml(s.name)} <span class="chip-count">${s.count}</span></button>`
        ),
      ].join("")
    : `<span style="font-size:12.5px;color:var(--ink-muted);">Sector browsing is unavailable for the current live provider lookup mode. Use the search bar above to query any ticker.</span>`;

  const exchangeOptions = (facets?.exchanges || [])
    .map((e) => `<option value="${escapeHtml(e.name)}" ${state.filters.exchange === e.name ? "selected" : ""}>${escapeHtml(e.name)} (${e.count})</option>`)
    .join("");

  const domainOptions = (facets?.domains || [])
    .map((d) => `<option value="${escapeHtml(d.name)}" ${state.filters.domain === d.name ? "selected" : ""}>${escapeHtml(d.name)} (${d.count})</option>`)
    .join("");

  const industryOptions = (facets?.industries || [])
    .map((i) => `<option value="${escapeHtml(i.name)}" ${state.filters.industry === i.name ? "selected" : ""}>${escapeHtml(i.name)} (${i.count})</option>`)
    .join("");

  appRoot.innerHTML = `
    <div class="discovery-hero">
      <div>
        <h1 class="discovery-title">Explore Equities with Evidence</h1>
        <p class="discovery-subtitle">
          Discover stocks by sector, industry, or exchange. Every stock view separates verified market data,
          cautious movement analysis, and explicit uncertainty — timestamps shown in <strong>${escapeHtml(tzSelect.options[tzSelect.selectedIndex]?.text || tz)}</strong>.
        </p>
      </div>
    </div>

    ${pulseHtml}

    <section class="card card-compact filter-panel" aria-label="Discovery filters">
      <div class="filter-row" id="sector-chips">
        <span class="filter-label">Sector</span>
        ${sectorChips}
      </div>

      <div class="toolbar-row">
        <div class="toolbar-left">
          <select id="filter-exchange" class="select-control" aria-label="Filter by exchange">
            <option value="">All Exchanges</option>
            ${exchangeOptions}
          </select>
          <select id="filter-domain" class="select-control" aria-label="Filter by domain">
            <option value="">All Domains</option>
            ${domainOptions}
          </select>
          <select id="filter-industry" class="select-control" aria-label="Filter by industry">
            <option value="">All Industries</option>
            ${industryOptions}
          </select>
          <button type="button" id="clear-filters-btn" class="link-btn hidden">Reset filters</button>
        </div>

        <div class="toolbar-right">
          <select id="filter-sort" class="select-control" aria-label="Sort stocks">
            <option value="name">Sort: Company Name</option>
            <option value="symbol">Sort: Ticker</option>
            <option value="change_desc">Sort: Top Gainers</option>
            <option value="change_asc">Sort: Top Decliners</option>
            <option value="mcap_desc">Sort: Market Cap</option>
            <option value="price_desc">Sort: Price (High–Low)</option>
          </select>

          <div class="segmented" role="group" aria-label="Results view">
            <button type="button" id="view-table-btn" class="${state.viewMode === "table" ? "active" : ""}">Table</button>
            <button type="button" id="view-cards-btn" class="${state.viewMode === "cards" ? "active" : ""}">Cards</button>
          </div>
        </div>
      </div>

      <div id="active-filters-bar" class="active-filters-bar hidden"></div>
    </section>

    <section id="discovery-results" aria-live="polite"></section>
  `;

  // Wire filter controls
  document.getElementById("filter-sort").value = state.filters.sort;

  document.querySelectorAll("#sector-chips .chip[data-sector]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.onlyWatchlist = false;
      state.filters.sector = btn.dataset.sector || "";
      document.querySelectorAll("#sector-chips .chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadDiscoveryResults();
    });
  });

  document.getElementById("chip-watchlist")?.addEventListener("click", (ev) => {
    state.onlyWatchlist = !state.onlyWatchlist;
    if (state.onlyWatchlist) state.filters.sector = "";
    document.querySelectorAll("#sector-chips .chip").forEach((b) => b.classList.remove("active"));
    ev.currentTarget.classList.toggle("active", state.onlyWatchlist);
    loadDiscoveryResults();
  });

  ["exchange", "domain", "industry", "sort"].forEach((key) => {
    const el = document.getElementById(`filter-${key}`);
    el?.addEventListener("change", () => {
      state.filters[key] = el.value;
      loadDiscoveryResults();
    });
  });

  document.getElementById("clear-filters-btn")?.addEventListener("click", () => {
    state.filters = { q: "", sector: "", industry: "", domain: "", exchange: "", sort: "name" };
    searchInput.value = "";
    renderHome();
  });

  document.getElementById("view-table-btn")?.addEventListener("click", () => {
    state.viewMode = "table";
    document.getElementById("view-table-btn").classList.add("active");
    document.getElementById("view-cards-btn").classList.remove("active");
    loadDiscoveryResults();
  });

  document.getElementById("view-cards-btn")?.addEventListener("click", () => {
    state.viewMode = "cards";
    document.getElementById("view-cards-btn").classList.add("active");
    document.getElementById("view-table-btn").classList.remove("active");
    loadDiscoveryResults();
  });

  await loadDiscoveryResults();
}

function updateActiveFiltersUI() {
  const bar = document.getElementById("active-filters-bar");
  const clearBtn = document.getElementById("clear-filters-btn");
  if (!bar) return;
  const active = [];
  if (state.filters.q) active.push(["q", `Query: "${state.filters.q}"`]);
  if (state.filters.sector) active.push(["sector", `Sector: ${state.filters.sector}`]);
  if (state.filters.industry) active.push(["industry", `Industry: ${state.filters.industry}`]);
  if (state.filters.domain) active.push(["domain", `Domain: ${state.filters.domain}`]);
  if (state.filters.exchange) active.push(["exchange", `Exchange: ${state.filters.exchange}`]);

  if (!active.length) {
    bar.classList.add("hidden");
    clearBtn?.classList.add("hidden");
    return;
  }
  clearBtn?.classList.remove("hidden");
  bar.classList.remove("hidden");
  bar.innerHTML = active
    .map(
      ([k, label]) =>
        `<button type="button" class="chip active" data-clear-key="${escapeHtml(k)}" title="Remove filter">${escapeHtml(label)} ✕</button>`
    )
    .join("");
  bar.querySelectorAll("[data-clear-key]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clearKey;
      state.filters[k] = "";
      if (k === "q") searchInput.value = "";
      renderHome();
    });
  });
}

async function loadDiscoveryResults() {
  const container = document.getElementById("discovery-results");
  if (!container) return;
  updateActiveFiltersUI();
  container.innerHTML = `<div class="skeleton-card" style="height:260px;"></div>`;

  let res;
  try {
    res = await api.searchStocks({ ...state.filters, limit: 50 });
  } catch (err) {
    container.innerHTML = `
      <div class="state-box">
        <h3 class="state-title">Unable to load stocks</h3>
        <p class="state-desc">${escapeHtml(err.message)}</p>
        <button type="button" class="btn btn-primary" id="retry-discovery-btn">Retry</button>
      </div>
    `;
    document.getElementById("retry-discovery-btn")?.addEventListener("click", loadDiscoveryResults);
    return;
  }

  let items = res.results || [];
  if (state.onlyWatchlist) {
    const saved = new Set(getWatchlist());
    items = items.filter((s) => saved.has(String(s.symbol).toUpperCase()));
  }
  const tz = getTimezone();

  if (!items.length) {
    container.innerHTML = `
      <div class="state-box">
        <h3 class="state-title">No matching stocks found</h3>
        <p class="state-desc">Try broadening your search query, selecting another exchange, or clearing the active filters.</p>
        <button type="button" class="btn btn-primary" id="empty-reset-btn">Reset all filters</button>
      </div>
    `;
    document.getElementById("empty-reset-btn")?.addEventListener("click", () => {
      state.filters = { q: "", sector: "", industry: "", domain: "", exchange: "", sort: "name" };
      searchInput.value = "";
      renderHome();
    });
    return;
  }

  const bodyHtml =
    state.viewMode === "table"
      ? `
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Company</th>
                <th>Sector / Industry</th>
                <th class="num">Price</th>
                <th class="num">Change</th>
                <th class="num">Volume</th>
                <th class="num">Market Cap</th>
                <th class="num">P/E</th>
                <th>Freshness</th>
              </tr>
            </thead>
            <tbody>
              ${items
                .map(
                  (s) => `
                  <tr data-href="${escapeHtml(stockHref(s.symbol, s.exchange))}">
                    <td>
                      <a class="row-stock-link" href="${escapeHtml(stockHref(s.symbol, s.exchange))}">
                        <span class="stock-name-main">${escapeHtml(s.name)}</span>
                        <span class="stock-meta-sub">
                          <span class="ticker-code">${escapeHtml(s.symbol)}</span>
                          <span class="badge badge-exchange">${escapeHtml(s.exchange)}</span>
                        </span>
                      </a>
                    </td>
                    <td>
                      <div>${escapeHtml(s.sector || "N/A")}</div>
                      <div style="font-size:11.8px;color:var(--ink-muted);">${escapeHtml(s.industry || "")}</div>
                    </td>
                    <td class="num"><strong>${escapeHtml(formatPrice(s.latest_price, s.currency))}</strong></td>
                    <td class="num">${renderDelta(s.change, s.change_percent, s.currency)}</td>
                    <td class="num">${escapeHtml(formatVolume(s.volume))}</td>
                    <td class="num">${s.market_cap !== null && s.market_cap !== undefined ? escapeHtml(formatCompactCurrency(s.market_cap, s.currency)) : `<span style="color:var(--ink-muted);cursor:help;" title="Click row to load live Market Cap on the detail page">—</span>`}</td>
                    <td class="num">${s.pe_ratio !== null && s.pe_ratio !== undefined ? `${Number(s.pe_ratio).toFixed(1)}x` : `<span style="color:var(--ink-muted);cursor:help;" title="Click row to load live P/E Ratio on the detail page">—</span>`}</td>
                    <td>
                      ${renderStatusBadge(s.meta?.data_status, s.meta?.is_stale)}
                      <div style="font-size:11px;color:var(--ink-muted);margin-top:2px;">${escapeHtml(formatTimestamp(s.price_as_of || s.meta?.as_of, tz))}</div>
                    </td>
                  </tr>
                `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `
      : `
        <div class="stock-grid">
          ${items
            .map(
              (s) => `
              <a class="stock-card" href="${escapeHtml(stockHref(s.symbol, s.exchange))}">
                <div class="stock-card-head">
                  <div>
                    <div style="display:flex;align-items:center;gap:6px;margin-bottom:3px;">
                      <span class="ticker-code">${escapeHtml(s.symbol)}</span>
                      <span class="badge badge-exchange">${escapeHtml(s.exchange)}</span>
                    </div>
                    <div class="stock-name-main">${escapeHtml(s.name)}</div>
                    <div style="font-size:12px;color:var(--ink-muted);margin-top:2px;">${escapeHtml(s.sector || "Sector N/A")}</div>
                  </div>
                  ${renderStatusBadge(s.meta?.data_status, s.meta?.is_stale)}
                </div>
                <div class="stock-card-price-row">
                  <span class="stock-card-price">${escapeHtml(formatPrice(s.latest_price, s.currency))}</span>
                  ${renderDelta(null, s.change_percent)}
                </div>
                <div class="stock-card-meta">
                  <span>MCap: <strong>${escapeHtml(formatCompactCurrency(s.market_cap, s.currency))}</strong></span>
                  <span>${escapeHtml(formatTimestamp(s.price_as_of || s.meta?.as_of, tz))}</span>
                </div>
              </a>
            `
            )
            .join("")}
        </div>
      `;

  container.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-size:12.8px;color:var(--ink-muted);">
      <span>Showing <strong>${items.length}</strong> of <strong>${res.total}</strong> result(s)</span>
      <span>Click any row to inspect history, fundamentals &amp; movement analysis</span>
    </div>
    ${bodyHtml}
    ${renderSourceFooter(res.meta)}
  `;

  container.querySelectorAll("tr[data-href]").forEach((tr) => {
    tr.addEventListener("click", (ev) => {
      if (ev.target.closest("a")) return;
      navigate(tr.dataset.href);
    });
  });
  container.querySelectorAll("a[href^='/stock/']").forEach((a) => {
    a.addEventListener("click", (ev) => {
      ev.preventDefault();
      navigate(a.getAttribute("href"));
    });
  });
}

/* ---------- Stock Detail View ---------- */
async function renderDetail(symbol, exchange) {
  cleanupChart();
  appRoot.innerHTML = renderDetailSkeleton();

  let detail;
  try {
    detail = await api.getStockDetail(symbol, exchange);
  } catch (err) {
    appRoot.innerHTML = `
      <div class="breadcrumb"><a href="/" id="back-home">← Back to Discovery</a></div>
      <div class="state-box">
        <h2 class="state-title">Could not load ${escapeHtml(symbol)}</h2>
        <p class="state-desc">${escapeHtml(err.message)}</p>
        <div style="display:flex;gap:10px;justify-content:center;">
          <button type="button" class="btn btn-primary" id="retry-detail-btn">Retry</button>
          <a href="/" class="btn" id="empty-home-btn">Return Home</a>
        </div>
      </div>
    `;
    document.getElementById("back-home")?.addEventListener("click", (e) => { e.preventDefault(); navigate("/"); });
    document.getElementById("empty-home-btn")?.addEventListener("click", (e) => { e.preventDefault(); navigate("/"); });
    document.getElementById("retry-detail-btn")?.addEventListener("click", () => renderDetail(symbol, exchange));
    return;
  }

  const tz = getTimezone();
  const q = detail.quote;
  const p = detail.profile;
  const f = detail.fundamentals;
  const evResp = detail.events;
  const currency = q?.currency || p?.currency || f?.currency || null;
  const title = p?.name || detail.symbol;

  const warningsHtml = (detail.warnings || []).length
    ? `<div class="warning-box"><strong>Partial data notice:</strong> ${detail.warnings.map(escapeHtml).join(" · ")}</div>`
    : "";

  const fundamentalsHtml = f
    ? `
      <div class="ratios-grid">
        ${(f.metrics || [])
          .map((m) => {
            const fmt = formatMetric(m, f.currency || currency);
            const tip = fmt.isUnavailable ? m.unavailable_reason || "Not reported by provider" : m.description || "";
            return `
              <div class="ratio-tile" title="${escapeHtml(tip)}">
                <span class="ratio-label">${escapeHtml(m.label)}</span>
                <span class="ratio-value ${fmt.isUnavailable ? "is-na" : ""}">${escapeHtml(fmt.text)}</span>
                <span class="ratio-period">${escapeHtml(fmt.isUnavailable ? "Unavailable" : m.period || "")}</span>
              </div>
            `;
          })
          .join("")}
      </div>
      ${renderSourceFooter(f.meta)}
    `
    : `<p style="color:var(--ink-muted);margin:0;">Fundamental ratios are unavailable from the active provider.</p>`;

  const websiteHref = safeUrl(p?.website);
  const profileHtml = p
    ? `
      <p class="profile-desc">${escapeHtml(p.description || "No issuer description supplied by this provider.")}</p>
      <div class="profile-kv">
        <div class="kv-item"><div class="kv-label">Exchange</div><div class="kv-value">${escapeHtml(p.exchange)}</div></div>
        <div class="kv-item"><div class="kv-label">Country</div><div class="kv-value">${escapeHtml(p.country || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Sector</div><div class="kv-value">${escapeHtml(p.sector || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Industry</div><div class="kv-value">${escapeHtml(p.industry || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Domain</div><div class="kv-value">${escapeHtml(p.domain || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Headquarters</div><div class="kv-value">${escapeHtml(p.headquarters || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Employees</div><div class="kv-value tabular">${p.employees !== null && p.employees !== undefined ? p.employees.toLocaleString("en-US") : "N/A"}</div></div>
        <div class="kv-item"><div class="kv-label">Fiscal Year End</div><div class="kv-value">${escapeHtml(p.fiscal_year_end || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">ISIN / ID</div><div class="kv-value" style="font-family:var(--font-mono);font-size:12.5px;">${escapeHtml(p.isin || "N/A")}</div></div>
        <div class="kv-item"><div class="kv-label">Website</div><div class="kv-value">${websiteHref ? `<a href="${escapeHtml(websiteHref)}" target="_blank" rel="noopener noreferrer" style="color:var(--brand);">Visit site ↗</a>` : "N/A"}</div></div>
      </div>
      ${renderSourceFooter(p.meta)}
    `
    : `<p style="color:var(--ink-muted);margin:0;">Company profile is unavailable from the active provider.</p>`;

  const eventsList = evResp?.events || [];
  const eventsHtml = evResp
    ? eventsList.length
      ? `<div class="event-list">
          ${eventsList
            .map((ev) => {
              const evUrl = safeUrl(ev.source_url);
              const catLabel = ev.category.replace("_", " ").toUpperCase();
              return `
                <article class="event-card">
                  <div class="event-head">
                    <span class="badge badge-neutral">${escapeHtml(catLabel)}</span>
                    <span style="font-size:11.5px;color:var(--ink-muted);">${escapeHtml(formatTimestamp(ev.published_at, tz))}</span>
                  </div>
                  <h4 class="event-title">${evUrl ? `<a href="${escapeHtml(evUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.title)} ↗</a>` : escapeHtml(ev.title)}</h4>
                  ${ev.summary ? `<p class="event-summary">${escapeHtml(ev.summary)}</p>` : ""}
                  <div class="event-meta">Source: ${escapeHtml(ev.source_name)}${ev.period_label ? ` • Period: ${escapeHtml(ev.period_label)}` : ""}${ev.is_demo ? " • <strong>Synthetic demo record</strong>" : ""}</div>
                </article>
              `;
            })
            .join("")}
        </div>${renderSourceFooter(evResp.meta)}`
      : `<p style="color:var(--ink-muted);margin:0;">No sourced announcements, filings, or news items were returned for this equity.</p>${renderSourceFooter(evResp.meta)}`
    : `<p style="color:var(--ink-muted);margin:0;">Announcements and filings feed is unavailable.</p>`;

  appRoot.innerHTML = `
    <nav class="breadcrumb" aria-label="Breadcrumb">
      <a href="/" id="detail-back-link">← Discovery</a>
      <span aria-hidden="true">/</span>
      <span>${escapeHtml(detail.exchange)}</span>
      <span aria-hidden="true">/</span>
      <strong>${escapeHtml(detail.symbol)}</strong>
    </nav>

    ${warningsHtml}

    <section class="card detail-header">
      <div>
        <h1 class="detail-title">${escapeHtml(title)}</h1>
        <div class="detail-tags">
          <span class="ticker-code" style="font-size:13.5px;">${escapeHtml(detail.symbol)}</span>
          <span class="badge badge-exchange">${escapeHtml(detail.exchange)}</span>
          ${p?.sector ? `<span class="badge badge-neutral">${escapeHtml(p.sector)}</span>` : ""}
          ${p?.industry ? `<span class="badge badge-neutral">${escapeHtml(p.industry)}</span>` : ""}
          ${q ? renderStatusBadge(q.meta?.data_status, q.meta?.is_stale) : renderStatusBadge("unavailable")}
        </div>
        <div class="detail-actions">
          ${detail.symbol.endsWith(".NS") ? `<button type="button" class="btn" id="switch-ex-btn" data-href="${escapeHtml(stockHref(detail.symbol.replace(/\.NS$/, ".BO"), "BSE"))}">Switch to BSE</button>` : ""}
          ${detail.symbol.endsWith(".BO") ? `<button type="button" class="btn" id="switch-ex-btn" data-href="${escapeHtml(stockHref(detail.symbol.replace(/\.BO$/, ".NS"), "NSE"))}">Switch to NSE</button>` : ""}
          <button type="button" class="btn watch-btn ${isWatchlisted(detail.symbol) ? "is-saved" : ""}" id="watchlist-toggle-btn">${isWatchlisted(detail.symbol) ? "★ Saved" : "☆ Watchlist"}</button>
          <a class="btn" href="${escapeHtml(api.exportCsvUrl(detail.symbol, detail.exchange))}" download>⬇ Export CSV</a>
          <button type="button" class="btn" id="share-link-btn">Share</button>
        </div>
      </div>
      <div class="detail-price-box">
        <div class="detail-price">${escapeHtml(q ? formatPrice(q.price, currency) : "N/A")}</div>
        <div class="detail-delta-row">${q ? renderDelta(q.change, q.change_percent, currency) : `<span style="color:var(--ink-muted);">Quote unavailable</span>`}</div>
        <div class="detail-asof">${q ? `${escapeHtml(q.meta?.source_name)} • ${escapeHtml(formatTimestamp(q.meta?.as_of || q.meta?.fetched_at, tz))}` : "No quote timestamp"}</div>
      </div>
    </section>

    <nav class="section-nav" aria-label="Jump to section">
      <a href="#sec-overview">Overview</a>
      <a href="#sec-chart">Price Chart</a>
      <a href="#sec-analysis">Why Moving</a>
      <a href="#sec-outlook">Future Scope</a>
      <a href="#sec-technicals">Technicals</a>
      <a href="#sec-financials">Financials</a>
      <a href="#sec-peers">Peers</a>
      <a href="#sec-ownership">Ownership &amp; Events</a>
      <a href="#sec-events">News</a>
    </nav>

    <div class="detail-stack">
      <!-- Groww-style Performance Range Bars & Snapshot -->
      <section id="sec-overview" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Performance &amp; Session Snapshot</h2>
            <p class="section-subtitle">Intraday and 52-week trading ranges with current price position.</p>
          </div>
        </div>
        <div class="range-bars-grid">
          ${renderRangeBar("Today's Range", q?.day_low, q?.day_high, q?.price, currency)}
          ${renderRangeBar("52-Week Range", q?.low_52w, q?.high_52w, q?.price, currency)}
        </div>
        <div class="chart-stats-strip">
          <div class="chart-stat"><div class="chart-stat-label">Open</div><div class="chart-stat-value">${escapeHtml(q ? formatPrice(q.open, currency) : "N/A")}</div></div>
          <div class="chart-stat"><div class="chart-stat-label">Prev. Close</div><div class="chart-stat-value">${escapeHtml(q ? formatPrice(q.previous_close, currency) : "N/A")}</div></div>
          <div class="chart-stat"><div class="chart-stat-label">Volume</div><div class="chart-stat-value">${escapeHtml(q ? formatVolume(q.volume) : "N/A")}</div></div>
          <div class="chart-stat"><div class="chart-stat-label">52W High / Low</div><div class="chart-stat-value">${escapeHtml(q && q.high_52w !== null ? `${formatPrice(q.high_52w, currency)} / ${formatPrice(q.low_52w, currency)}` : "N/A")}</div></div>
        </div>
      </section>

      <!-- Price Chart -->
      <section id="sec-chart" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Historical Price Performance</h2>
            <p class="section-subtitle">Hover or use ←/→ arrow keys on the chart to inspect session OHLCV values. Selecting a range also updates movement analysis below.</p>
          </div>
          <div class="segmented" role="group" aria-label="Chart style">
            <button type="button" id="chart-area-btn" class="${state.chartMode === "area" ? "active" : ""}">Line</button>
            <button type="button" id="chart-candle-btn" class="${state.chartMode === "candle" ? "active" : ""}">Candles</button>
          </div>
        </div>

        <div class="chart-controls">
          <div class="range-group" role="group" aria-label="Chart time range">
            ${["1W", "1M", "3M", "6M", "1Y", "ALL"]
              .map((r) => `<button type="button" class="range-btn ${state.selectedRange === r ? "active" : ""}" data-range="${r}">${r}</button>`)
              .join("")}
          </div>
          <div class="overlay-toggles" id="overlay-toggles"></div>
        </div>

        <div class="chart-stats-strip" id="chart-stats-strip"></div>
        <div class="chart-canvas-wrap" id="chart-canvas-wrap">
          <div class="skeleton-card" style="height:100%;"></div>
        </div>
        <div id="chart-source-footer"></div>
      </section>

      <!-- Evidence-Based Price-Movement Analysis -->
      <section id="sec-analysis" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Why the Price Moved (Evidence-Based Analysis)</h2>
            <p class="section-subtitle">Groups observed upward tailwinds, downward headwinds, and market context with exact source citations.</p>
          </div>
          <div id="analysis-badges"></div>
        </div>
        <div id="analysis-content">
          <div class="skeleton-card" style="height:220px;"></div>
        </div>
      </section>

      <!-- Future Scope & Scenario Outlook -->
      <section id="sec-outlook" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Future Scope &amp; Scenario Outlook</h2>
            <p class="section-subtitle">Condition-based Bull / Base / Bear research framework grounded in fundamentals — NOT a price forecast or buy/sell call.</p>
          </div>
          <div id="outlook-badges"></div>
        </div>
        <div id="outlook-content">
          <div class="skeleton-card" style="height:220px;"></div>
        </div>
      </section>

      <!-- Fundamentals + Screener-style Pros/Cons -->
      <section id="sec-fundamentals" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Fundamentals &amp; Key Ratios</h2>
            <p class="section-subtitle">Unavailable values are explicitly shown as N/A and never coerced to zero.</p>
          </div>
        </div>
        ${fundamentalsHtml}
        <div id="pros-cons-container"></div>
      </section>

      <!-- Groww-style Technicals -->
      <section id="sec-technicals" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Technical Indicators &amp; Pivot Levels</h2>
            <p class="section-subtitle">Calculated deterministically from 1Y OHLCV history. Informational indicator readings — not buy/sell advice.</p>
          </div>
        </div>
        <div id="technicals-content"><div class="skeleton-card" style="height:180px;"></div></div>
      </section>

      <!-- Screener + Groww Financial Statements Suite -->
      <section id="sec-financials" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Financial Statements &amp; Growth</h2>
            <p class="section-subtitle">Quarterly Results, Annual Profit &amp; Loss, Balance Sheet, Cash Flows, and Compounded Growth.</p>
          </div>
          <a class="btn" href="${escapeHtml(api.exportCsvUrl(detail.symbol, detail.exchange))}" download>⬇ Export CSV</a>
        </div>
        <div id="financials-content"><div class="skeleton-card" style="height:260px;"></div></div>
      </section>

      <!-- Screener-style Peer Comparison -->
      <section id="sec-peers" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Peer Comparison</h2>
            <p class="section-subtitle">Same-sector equities side-by-side with computed peer median.</p>
          </div>
        </div>
        <div id="peers-content"><div class="skeleton-card" style="height:180px;"></div></div>
      </section>

      <!-- Ownership & Corporate Calendar -->
      <section id="sec-ownership" class="card">
        <div class="section-header">
          <div>
            <h2 class="section-title">Shareholding Pattern &amp; Corporate Calendar</h2>
            <p class="section-subtitle">Reported ownership mix and upcoming earnings / ex-dividend dates.</p>
          </div>
        </div>
        <div id="ownership-content"><div class="skeleton-card" style="height:160px;"></div></div>
      </section>

      <!-- Profile + Events -->
      <div class="detail-two-col">
        <section id="sec-profile" class="card">
          <div class="section-header">
            <h2 class="section-title">Company Profile</h2>
          </div>
          ${profileHtml}
        </section>

        <section id="sec-events" class="card">
          <div class="section-header">
            <div>
              <h2 class="section-title">Announcements, Filings &amp; News</h2>
              <p class="section-subtitle">Timestamped records from authorized or demo sources only.</p>
            </div>
          </div>
          ${eventsHtml}
        </section>
      </div>
    </div>
  `;

  document.getElementById("detail-back-link")?.addEventListener("click", (e) => {
    e.preventDefault();
    navigate("/");
  });

  document.getElementById("switch-ex-btn")?.addEventListener("click", (e) => {
    navigate(e.currentTarget.dataset.href);
  });

  document.getElementById("watchlist-toggle-btn")?.addEventListener("click", (e) => {
    const saved = toggleWatchlist(detail.symbol);
    e.currentTarget.classList.toggle("is-saved", saved);
    e.currentTarget.textContent = saved ? "★ Saved" : "☆ Watchlist";
  });

  document.getElementById("share-link-btn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    try {
      await navigator.clipboard.writeText(window.location.href);
      btn.textContent = "✓ Link Copied";
      setTimeout(() => { btn.textContent = "Share"; }, 1800);
    } catch {
      btn.textContent = "Copy URL";
    }
  });

  document.querySelectorAll(".range-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedRange = btn.dataset.range;
      document.querySelectorAll(".range-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadHistoryAndAnalysis(detail.symbol, detail.exchange, currency);
    });
  });

  document.getElementById("chart-area-btn")?.addEventListener("click", () => {
    state.chartMode = "area";
    document.getElementById("chart-area-btn").classList.add("active");
    document.getElementById("chart-candle-btn").classList.remove("active");
    state.activeChart?.setOptions({ mode: "area" });
  });

  document.getElementById("chart-candle-btn")?.addEventListener("click", () => {
    state.chartMode = "candle";
    state.showBenchmark = false;
    state.showSector = false;
    const tb = document.getElementById("toggle-bench");
    const ts = document.getElementById("toggle-sector");
    if (tb) tb.checked = false;
    if (ts) ts.checked = false;
    document.getElementById("chart-candle-btn").classList.add("active");
    document.getElementById("chart-area-btn").classList.remove("active");
    state.activeChart?.setOptions({ mode: "candle", showBenchmark: false, showSector: false });
  });

  await loadHistoryAndAnalysis(detail.symbol, detail.exchange, currency);
  // Load Screener/Groww research panels concurrently without blocking main view
  loadResearchPanels(detail.symbol, detail.exchange, currency);
}

async function loadResearchPanels(symbol, exchange, fallbackCurrency) {
  const [finRes, techRes, peerRes, outlookRes] = await Promise.allSettled([
    api.getFinancials(symbol, exchange),
    api.getTechnicals(symbol, exchange),
    api.getPeers(symbol, exchange),
    api.getOutlook(symbol, exchange),
  ]);

  // 0. Future Scope & Scenario Outlook
  const outlookEl = document.getElementById("outlook-content");
  const outlookBadgesEl = document.getElementById("outlook-badges");
  if (outlookEl) {
    if (outlookRes.status === "fulfilled") {
      const o = outlookRes.value;
      if (outlookBadgesEl) {
        const cls = o.data_completeness === "rich" ? "badge-live" : o.data_completeness === "moderate" ? "badge-delayed" : "badge-stale";
        outlookBadgesEl.innerHTML = `<span class="badge ${cls}">${escapeHtml(o.data_completeness.toUpperCase())} DATA COVERAGE</span>`;
      }
      const renderFactorList = (items, emptyText) =>
        items && items.length
          ? `<ul class="pc-list">${items
              .map(
                (f) => `<li><strong>${escapeHtml(f.title)}:</strong> ${escapeHtml(f.reasoning)}${f.metric_reference ? ` <span class="badge badge-neutral" style="font-size:10px;">${escapeHtml(f.metric_reference)}</span>` : ""}</li>`
              )
              .join("")}</ul>`
          : `<p class="evidence-body">${escapeHtml(emptyText)}</p>`;

      const scenariosHtml = (o.scenarios || [])
        .map(
          (sc) => `
          <div class="scenario-card is-${escapeHtml(sc.scenario)}">
            <h4>${escapeHtml(sc.title)}</h4>
            <p class="evidence-body" style="margin:0;">${escapeHtml(sc.thesis)}</p>
            <ul class="scenario-list">
              ${(sc.key_conditions || []).map((c) => `<li>${escapeHtml(c)}</li>`).join("")}
            </ul>
          </div>
        `
        )
        .join("");

      const monitorHtml = (o.monitor_next || [])
        .map(
          (m) => `
          <div class="monitor-item">
            <strong>${escapeHtml(m.title)}</strong>
            <div style="color:var(--ink-secondary);margin-top:3px;">${escapeHtml(m.reasoning)}</div>
          </div>
        `
        )
        .join("");

      outlookEl.innerHTML = `
        <div class="analysis-summary-box">
          <p class="analysis-summary-text">${escapeHtml(o.headline)}</p>
          <p style="margin:4px 0 0;font-size:12.5px;color:var(--ink-secondary);">${escapeHtml(o.horizon_note)}</p>
        </div>

        <div class="pros-cons-grid" style="margin-top:0;">
          <div class="pc-box is-pros">
            <h3>Long-Term Growth Drivers</h3>
            ${renderFactorList(o.growth_drivers, "No major growth drivers flagged from available metrics.")}
          </div>
          <div class="pc-box is-cons">
            <h3>Key Risks &amp; Constraints</h3>
            ${renderFactorList(o.key_risks, "No major ratio risks flagged from available metrics.")}
          </div>
        </div>

        <h3 style="margin:16px 0 4px;font-size:14.5px;">Condition-Based Scenarios (Qualitative — No Price Targets)</h3>
        <div class="scenarios-grid">${scenariosHtml}</div>

        <h3 style="margin:14px 0 4px;font-size:14.5px;">What to Monitor Next</h3>
        <div class="monitor-grid">${monitorHtml}</div>

        <div class="validation-strip">
          <span><strong>Uncertainties:</strong> ${escapeHtml((o.uncertainties || []).join(" · "))}</span>
          <span>${escapeHtml(o.disclaimer)}</span>
        </div>
        ${renderSourceFooter(o.meta)}
      `;
    } else {
      outlookEl.innerHTML = `<p style="color:var(--ink-muted);margin:0;">Future scope outlook unavailable: ${escapeHtml(outlookRes.reason?.message || "")}</p>`;
    }
  }

  // 1. Technicals panel
  const techEl = document.getElementById("technicals-content");
  if (techEl) {
    if (techRes.status === "fulfilled") {
      const t = techRes.value;
      const tot = Math.max(1, t.bullish_count + t.neutral_count + t.bearish_count);
      const stanceBadge = (st) => {
        if (st === "bullish") return `<span class="badge badge-live">▲ Bullish</span>`;
        if (st === "bearish") return `<span class="badge badge-unavailable">▼ Bearish</span>`;
        if (st === "neutral") return `<span class="badge badge-neutral">• Neutral</span>`;
        return `<span class="badge badge-neutral">N/A</span>`;
      };
      const renderIndTable = (title, items) => `
        <div>
          <h3 style="margin:0 0 8px;font-size:13.5px;">${escapeHtml(title)}</h3>
          <div class="table-wrap">
            <table class="data-table" style="min-width:0;">
              <thead><tr><th>Indicator</th><th class="num">Value</th><th>Reading</th></tr></thead>
              <tbody>
                ${items.map((it) => `<tr><td><strong>${escapeHtml(it.name)}</strong><div style="font-size:11px;color:var(--ink-muted);">${escapeHtml(it.note || "")}</div></td><td class="num">${escapeHtml(it.formatted)}</td><td>${stanceBadge(it.stance)}</td></tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
      const p = t.pivots || {};
      techEl.innerHTML = `
        <div class="tech-summary-bar" aria-label="Technical indicator reading distribution">
          <div class="tech-bar-bear" style="width:${((t.bearish_count / tot) * 100).toFixed(1)}%;"></div>
          <div class="tech-bar-neut" style="width:${((t.neutral_count / tot) * 100).toFixed(1)}%;"></div>
          <div class="tech-bar-bull" style="width:${((t.bullish_count / tot) * 100).toFixed(1)}%;"></div>
        </div>
        <div class="tech-counts">
          <span style="color:var(--loss);">▼ Bearish: ${t.bearish_count}</span>
          <span style="color:var(--neutral);">• Neutral: ${t.neutral_count}</span>
          <span style="color:var(--gain);">▲ Bullish: ${t.bullish_count}</span>
        </div>
        <div class="tech-grid">
          ${renderIndTable("Moving Averages", t.moving_averages || [])}
          ${renderIndTable("Oscillators & Momentum", t.oscillators || [])}
        </div>
        <h3 style="margin:14px 0 6px;font-size:13.5px;">Classic Pivot Support &amp; Resistance</h3>
        <div class="pivots-strip">
          <div class="pivot-tile"><div class="pivot-lbl">S2</div><div class="pivot-val">${escapeHtml(formatPrice(p.s2, t.currency || fallbackCurrency))}</div></div>
          <div class="pivot-tile"><div class="pivot-lbl">S1</div><div class="pivot-val">${escapeHtml(formatPrice(p.s1, t.currency || fallbackCurrency))}</div></div>
          <div class="pivot-tile is-pivot"><div class="pivot-lbl">Pivot</div><div class="pivot-val">${escapeHtml(formatPrice(p.pivot, t.currency || fallbackCurrency))}</div></div>
          <div class="pivot-tile"><div class="pivot-lbl">R1</div><div class="pivot-val">${escapeHtml(formatPrice(p.r1, t.currency || fallbackCurrency))}</div></div>
          <div class="pivot-tile"><div class="pivot-lbl">R2</div><div class="pivot-val">${escapeHtml(formatPrice(p.r2, t.currency || fallbackCurrency))}</div></div>
        </div>
        ${renderSourceFooter(t.meta)}
      `;
    } else {
      techEl.innerHTML = `<p style="color:var(--ink-muted);margin:0;">Technical indicators unavailable: ${escapeHtml(techRes.reason?.message || "")}</p>`;
    }
  }

  // 2. Financials, Pros/Cons, Shareholding & Calendar
  const finEl = document.getElementById("financials-content");
  const pcEl = document.getElementById("pros-cons-container");
  const ownEl = document.getElementById("ownership-content");
  if (finRes.status === "fulfilled") {
    const fin = finRes.value;
    const cur = fin.currency || fallbackCurrency;

    // Pros / Cons under fundamentals
    if (pcEl && ((fin.pros && fin.pros.length) || (fin.cons && fin.cons.length))) {
      pcEl.innerHTML = `
        <div class="pros-cons-grid">
          <div class="pc-box is-pros">
            <h3>Observed Strengths</h3>
            ${fin.pros.length ? `<ul class="pc-list">${fin.pros.map((x) => `<li>${escapeHtml(x.statement)} <small style="color:var(--ink-muted);">(${escapeHtml(x.basis)})</small></li>`).join("")}</ul>` : `<p class="evidence-body">No threshold-based strengths flagged from current metrics.</p>`}
          </div>
          <div class="pc-box is-cons">
            <h3>Watchpoints</h3>
            ${fin.cons.length ? `<ul class="pc-list">${fin.cons.map((x) => `<li>${escapeHtml(x.statement)} <small style="color:var(--ink-muted);">(${escapeHtml(x.basis)})</small></li>`).join("")}</ul>` : `<p class="evidence-body">No threshold-based watchpoints flagged from current metrics.</p>`}
          </div>
        </div>
      `;
    }

    // Statements + Bars + CAGRs
    const renderFinInner = () => {
      if (!finEl) return;
      const barStmt = state.finBarPeriod === "quarterly" ? fin.quarterly_income : fin.annual_income;
      const stmtMap = {
        quarterly: fin.quarterly_income,
        annual: fin.annual_income,
        balance: fin.balance_sheet,
        cashflow: fin.cash_flow,
      };
      const growthHtml = fin.growth_metrics?.length
        ? `<div class="cagr-grid">${fin.growth_metrics
            .map(
              (g) => `
              <div class="ratio-tile">
                <span class="ratio-label">${escapeHtml(g.label)} (${escapeHtml(g.period)})</span>
                <span class="ratio-value">${renderDelta(null, g.value_percent)}</span>
              </div>
            `
            )
            .join("")}</div>`
        : "";
      finEl.innerHTML = `
        <div class="chart-controls" style="margin-bottom:10px;">
          <div class="segmented" role="group" aria-label="Bar chart metric">
            <button type="button" data-bmetric="revenue" class="${state.finBarMetric === "revenue" ? "active" : ""}">Revenue</button>
            <button type="button" data-bmetric="profit" class="${state.finBarMetric === "profit" ? "active" : ""}">Net Profit</button>
          </div>
          <div class="segmented" role="group" aria-label="Bar chart period">
            <button type="button" data-bperiod="quarterly" class="${state.finBarPeriod === "quarterly" ? "active" : ""}">Quarterly</button>
            <button type="button" data-bperiod="annual" class="${state.finBarPeriod === "annual" ? "active" : ""}">Yearly</button>
          </div>
        </div>
        ${renderFinancialBars(barStmt, state.finBarMetric, cur)}
        <div class="range-group" style="margin:12px 0;" role="tablist" aria-label="Financial statements">
          <button type="button" class="range-btn ${state.stmtTab === "quarterly" ? "active" : ""}" data-stab="quarterly">Quarterly Results</button>
          <button type="button" class="range-btn ${state.stmtTab === "annual" ? "active" : ""}" data-stab="annual">Profit &amp; Loss</button>
          <button type="button" class="range-btn ${state.stmtTab === "balance" ? "active" : ""}" data-stab="balance">Balance Sheet</button>
          <button type="button" class="range-btn ${state.stmtTab === "cashflow" ? "active" : ""}" data-stab="cashflow">Cash Flows</button>
        </div>
        ${renderStatementTable(stmtMap[state.stmtTab])}
        ${growthHtml}
        ${renderSourceFooter(fin.meta)}
      `;
      finEl.querySelectorAll("[data-bmetric]").forEach((b) => b.addEventListener("click", () => { state.finBarMetric = b.dataset.bmetric; renderFinInner(); }));
      finEl.querySelectorAll("[data-bperiod]").forEach((b) => b.addEventListener("click", () => { state.finBarPeriod = b.dataset.bperiod; renderFinInner(); }));
      finEl.querySelectorAll("[data-stab]").forEach((b) => b.addEventListener("click", () => { state.stmtTab = b.dataset.stab; renderFinInner(); }));
    };
    renderFinInner();

    // Shareholding & Corporate Calendar
    if (ownEl) {
      const calHtml = fin.calendar_events?.length
        ? `<div class="calendar-list">${fin.calendar_events
            .map(
              (c) => `
              <div class="calendar-item">
                <div><strong>${escapeHtml(c.label)}</strong><div style="font-size:11.5px;color:var(--ink-muted);">${escapeHtml(c.details || "")}</div></div>
                <span class="badge badge-delayed">${escapeHtml(c.date_str)}</span>
              </div>
            `
            )
            .join("")}</div>`
        : `<p style="color:var(--ink-muted);margin:0;">No upcoming earnings or ex-dividend dates reported by Yahoo Finance.</p>`;
      ownEl.innerHTML = `
        <div class="detail-two-col">
          <div>
            <h3 style="margin:0 0 10px;font-size:14px;">Shareholding Pattern</h3>
            ${renderShareholdingDonut(fin.shareholding)}
          </div>
          <div>
            <h3 style="margin:0 0 10px;font-size:14px;">Upcoming Corporate Calendar</h3>
            ${calHtml}
          </div>
        </div>
        ${renderSourceFooter(fin.meta)}
      `;
    }
  } else {
    if (finEl) finEl.innerHTML = `<p style="color:var(--ink-muted);margin:0;">Financial statements unavailable.</p>`;
    if (ownEl) ownEl.innerHTML = `<p style="color:var(--ink-muted);margin:0;">Shareholding and calendar data unavailable.</p>`;
  }

  // 3. Peer comparison
  const peersEl = document.getElementById("peers-content");
  if (peersEl) {
    if (peerRes.status === "fulfilled" && peerRes.value.peers?.length) {
      const pr = peerRes.value;
      const fmtRow = (r, extraCls = "") => `
        <tr class="${extraCls}" ${!r.is_current && r.symbol !== "MEDIAN" ? `data-href="${escapeHtml(stockHref(r.symbol, r.exchange))}"` : ""}>
          <td><strong>${escapeHtml(r.name)}</strong><div class="stock-meta-sub"><span class="ticker-code">${escapeHtml(r.symbol)}</span>${r.exchange !== "—" ? ` <span class="badge badge-exchange">${escapeHtml(r.exchange)}</span>` : ""}</div></td>
          <td class="num">${escapeHtml(formatPrice(r.latest_price, r.currency))}</td>
          <td class="num">${renderDelta(null, r.change_percent)}</td>
          <td class="num">${escapeHtml(formatCompactCurrency(r.market_cap, r.currency))}</td>
          <td class="num">${r.pe_ratio !== null ? `${Number(r.pe_ratio).toFixed(1)}x` : "N/A"}</td>
          <td class="num">${r.pb_ratio !== null ? `${Number(r.pb_ratio).toFixed(2)}x` : "N/A"}</td>
          <td class="num">${r.roe !== null ? `${Number(r.roe).toFixed(1)}%` : "N/A"}</td>
          <td class="num">${r.dividend_yield !== null ? `${Number(r.dividend_yield).toFixed(2)}%` : "N/A"}</td>
        </tr>
      `;
      peersEl.innerHTML = `
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Company</th><th class="num">Price</th><th class="num">1D Change</th><th class="num">Market Cap</th><th class="num">P/E</th><th class="num">P/B</th><th class="num">ROE</th><th class="num">Div Yield</th></tr>
            </thead>
            <tbody>
              ${pr.peers.map((r) => fmtRow(r, r.is_current ? "current-peer-row" : "")).join("")}
              ${pr.median ? fmtRow(pr.median, "median-row") : ""}
            </tbody>
          </table>
        </div>
        ${renderSourceFooter(pr.meta)}
      `;
      peersEl.querySelectorAll("tr[data-href]").forEach((tr) => tr.addEventListener("click", () => navigate(tr.dataset.href)));
    } else {
      peersEl.innerHTML = `<p style="color:var(--ink-muted);margin:0;">Peer comparison unavailable for this symbol.</p>`;
    }
  }
}

async function loadHistoryAndAnalysis(symbol, exchange, fallbackCurrency) {
  const chartWrap = document.getElementById("chart-canvas-wrap");
  const statsEl = document.getElementById("chart-stats-strip");
  const overlaysEl = document.getElementById("overlay-toggles");
  const chartFooter = document.getElementById("chart-source-footer");
  const analysisEl = document.getElementById("analysis-content");
  const analysisBadgesEl = document.getElementById("analysis-badges");

  const [histRes, analysisRes] = await Promise.allSettled([
    api.getHistory(symbol, state.selectedRange, exchange),
    api.getAnalysis(symbol, state.selectedRange, exchange),
  ]);

  if (histRes.status === "fulfilled") {
    const h = histRes.value;
    const cur = h.currency || fallbackCurrency;
    statsEl.innerHTML = `
      <div class="chart-stat"><div class="chart-stat-label">${escapeHtml(h.range)} Change</div><div class="chart-stat-value">${renderDelta(h.period_change, h.period_change_percent, cur)}</div></div>
      <div class="chart-stat"><div class="chart-stat-label">Period High</div><div class="chart-stat-value">${escapeHtml(formatPrice(h.period_high, cur))}</div></div>
      <div class="chart-stat"><div class="chart-stat-label">Period Low</div><div class="chart-stat-value">${escapeHtml(formatPrice(h.period_low, cur))}</div></div>
      <div class="chart-stat"><div class="chart-stat-label">Sessions</div><div class="chart-stat-value">${h.points?.length || 0}</div></div>
    `;

    const toggles = [];
    if (h.benchmark?.points?.length >= 2) {
      toggles.push(`
        <label class="toggle-label">
          <input type="checkbox" id="toggle-bench" ${state.showBenchmark ? "checked" : ""} />
          <span class="swatch" style="background:var(--chart-bench);"></span>
          ${escapeHtml(h.benchmark.symbol)} (%)
        </label>
      `);
    }
    if (h.sector_benchmark?.points?.length >= 2) {
      toggles.push(`
        <label class="toggle-label">
          <input type="checkbox" id="toggle-sector" ${state.showSector ? "checked" : ""} />
          <span class="swatch" style="background:var(--chart-sector);"></span>
          ${escapeHtml(h.sector_benchmark.symbol)} (%)
        </label>
      `);
    }
    toggles.push(`
      <label class="toggle-label" title="20-session Simple Moving Average (turns off % benchmark overlay)">
        <input type="checkbox" id="toggle-sma20" ${state.showSma20 ? "checked" : ""} />
        <span class="swatch" style="background:#e07a16;"></span>
        SMA 20
      </label>
      <label class="toggle-label" title="50-session Simple Moving Average (turns off % benchmark overlay)">
        <input type="checkbox" id="toggle-sma50" ${state.showSma50 ? "checked" : ""} />
        <span class="swatch" style="background:#8b5cf6;"></span>
        SMA 50
      </label>
    `);
    overlaysEl.innerHTML = toggles.join("");

    cleanupChart();
    if (h.points?.length >= 2) {
      state.activeChart = new MarketChart(chartWrap, h, {
        mode: state.chartMode,
        showBenchmark: state.showBenchmark && Boolean(h.benchmark),
        showSector: state.showSector && Boolean(h.sector_benchmark),
        showSma20: state.showSma20,
        showSma50: state.showSma50,
      });
    } else {
      chartWrap.innerHTML = `<div class="state-box" style="border:none;height:100%;display:flex;flex-direction:column;justify-content:center;"><h3 class="state-title">Historical series unavailable</h3><p class="state-desc">${escapeHtml(h.meta?.notes || "The provider did not return price bars for this window.")}</p></div>`;
    }

    document.getElementById("toggle-bench")?.addEventListener("change", (e) => {
      state.showBenchmark = e.target.checked;
      if (state.showBenchmark && state.chartMode === "candle") {
        state.chartMode = "area";
        document.getElementById("chart-area-btn")?.classList.add("active");
        document.getElementById("chart-candle-btn")?.classList.remove("active");
      }
      state.activeChart?.setOptions({ mode: state.chartMode, showBenchmark: state.showBenchmark });
    });
    document.getElementById("toggle-sector")?.addEventListener("change", (e) => {
      state.showSector = e.target.checked;
      if (state.showSector && state.chartMode === "candle") {
        state.chartMode = "area";
        document.getElementById("chart-area-btn")?.classList.add("active");
        document.getElementById("chart-candle-btn")?.classList.remove("active");
      }
      state.activeChart?.setOptions({ mode: state.chartMode, showSector: state.showSector });
    });
    document.getElementById("toggle-sma20")?.addEventListener("change", (e) => {
      state.showSma20 = e.target.checked;
      if (state.showSma20) {
        state.showBenchmark = false;
        state.showSector = false;
        const tb = document.getElementById("toggle-bench");
        const ts = document.getElementById("toggle-sector");
        if (tb) tb.checked = false;
        if (ts) ts.checked = false;
      }
      state.activeChart?.setOptions({ showBenchmark: state.showBenchmark, showSector: state.showSector, showSma20: state.showSma20 });
    });
    document.getElementById("toggle-sma50")?.addEventListener("change", (e) => {
      state.showSma50 = e.target.checked;
      if (state.showSma50) {
        state.showBenchmark = false;
        state.showSector = false;
        const tb = document.getElementById("toggle-bench");
        const ts = document.getElementById("toggle-sector");
        if (tb) tb.checked = false;
        if (ts) ts.checked = false;
      }
      state.activeChart?.setOptions({ showBenchmark: state.showBenchmark, showSector: state.showSector, showSma50: state.showSma50 });
    });
    chartFooter.innerHTML = renderSourceFooter(h.meta);
  } else {
    chartWrap.innerHTML = `<div class="state-box" style="border:none;"><h3 class="state-title">Chart unavailable</h3><p class="state-desc">${escapeHtml(histRes.reason?.message || "Failed to fetch history.")}</p></div>`;
    statsEl.innerHTML = "";
    chartFooter.innerHTML = "";
  }

  if (analysisRes.status === "fulfilled") {
    const a = analysisRes.value;
    const tz = getTimezone();
    const evLevelBadge =
      a.evidence_level === "moderate"
        ? `<span class="badge badge-live">Moderate Evidence</span>`
        : a.evidence_level === "limited"
        ? `<span class="badge badge-delayed">Limited Evidence</span>`
        : `<span class="badge badge-stale">Insufficient Evidence</span>`;
    const valBadge =
      a.validation?.mode === "fallback_to_data_summary"
        ? `<span class="badge badge-stale">Fallback: Data Summary</span>`
        : a.validation?.mode === "llm_verified"
        ? `<span class="badge badge-live">LLM Claims Verified</span>`
        : `<span class="badge badge-neutral">✓ Deterministic Verified</span>`;

    analysisBadgesEl.innerHTML = `<div style="display:flex;gap:6px;flex-wrap:wrap;">${evLevelBadge}${valBadge}</div>`;

    const obsHtml = a.observations.length
      ? a.observations
          .map(
            (o) => `
            <div class="evidence-item" id="ev-${escapeHtml(o.id)}">
              <div class="evidence-head">
                <span class="cite-id">${escapeHtml(o.id)}</span>
                <span style="font-size:11.5px;font-weight:700;color:var(--ink);">${escapeHtml(o.label)}</span>
              </div>
              <p class="evidence-body">${escapeHtml(o.statement)}</p>
              <div class="evidence-meta">
                ${escapeHtml(o.source_name)}
                ${o.timestamp ? ` • ${escapeHtml(formatTimestamp(o.timestamp, tz))}` : ""}
              </div>
            </div>
          `
          )
          .join("")
      : `<p class="evidence-body">No verified observations available for this range.</p>`;

    const intHtml = a.interpretations.length
      ? a.interpretations
          .map(
            (item) => `
            <div class="evidence-item">
              <div class="evidence-head">
                <strong style="font-size:12.8px;">${escapeHtml(item.headline)}</strong>
                <span class="badge badge-neutral" style="font-size:10px;">${escapeHtml(item.confidence)}</span>
              </div>
              <p class="evidence-body">${escapeHtml(item.explanation)}</p>
              <div style="margin-top:6px;">
                ${(item.citation_ids || [])
                  .map((cid) => `<button type="button" class="cite-chip" data-cite="${escapeHtml(cid)}" title="Highlight cited observation">[${escapeHtml(cid)}]</button>`)
                  .join("")}
              </div>
              ${item.caveat ? `<div class="evidence-meta"><em>Caveat:</em> ${escapeHtml(item.caveat)}</div>` : ""}
            </div>
          `
          )
          .join("")
      : `<p class="evidence-body">No interpretations generated due to insufficient evidence.</p>`;

    const uncItems = [...(a.uncertainties || []), ...(a.limitations || [])];
    const uncHtml = uncItems.length
      ? `<ul class="uncertainty-list">${uncItems.map((u) => `<li>${escapeHtml(u)}</li>`).join("")}</ul>`
      : `<p class="evidence-body">None reported.</p>`;

    // Directional "Why increasing / Why decreasing" driver breakdown
    const allDrivers = a.drivers || [];
    const upDrivers = allDrivers.filter((d) => d.direction === "upward");
    const downDrivers = allDrivers.filter((d) => d.direction === "downward");
    const ctxDrivers = allDrivers.filter((d) => d.direction === "context");
    const renderDriverCards = (list, emptyMsg) =>
      list.length
        ? list
            .map(
              (d) => `
              <div class="driver-card">
                <div class="driver-card-head">
                  <span class="badge badge-neutral" style="font-size:10px;">${escapeHtml(d.theme_tag)}</span>
                  ${(d.citation_ids || []).map((cid) => `<button type="button" class="cite-chip" data-cite="${escapeHtml(cid)}">[${escapeHtml(cid)}]</button>`).join("")}
                </div>
                <strong style="display:block;font-size:12.6px;margin-bottom:3px;">${escapeHtml(d.title)}</strong>
                <div style="color:var(--ink-secondary);font-size:12px;">${escapeHtml(d.reasoning)}</div>
                ${d.source_name ? `<div style="font-size:11px;color:var(--ink-muted);margin-top:4px;">${escapeHtml(d.source_name)}</div>` : ""}
              </div>
            `
            )
            .join("")
        : `<p class="evidence-body" style="margin:0;">${escapeHtml(emptyMsg)}</p>`;

    const driversSectionHtml = allDrivers.length
      ? `
        ${a.directional_summary ? `<div class="drivers-banner">${escapeHtml(a.directional_summary)}</div>` : ""}
        <div class="drivers-grid">
          <div class="driver-col is-up">
            <h3><span>▲ Upward Factors</span><span>${upDrivers.length}</span></h3>
            ${renderDriverCards(upDrivers, "No clear upward catalysts identified in this window.")}
          </div>
          <div class="driver-col is-down">
            <h3><span>▼ Downward Factors</span><span>${downDrivers.length}</span></h3>
            ${renderDriverCards(downDrivers, "No clear downward headwinds identified in this window.")}
          </div>
          <div class="driver-col is-ctx">
            <h3><span>• Market &amp; Context</span><span>${ctxDrivers.length}</span></h3>
            ${renderDriverCards(ctxDrivers, "No neutral context factors recorded.")}
          </div>
        </div>
      `
      : "";

    analysisEl.innerHTML = `
      <div class="analysis-summary-box ${a.insufficient_evidence ? "is-insufficient" : ""}">
        <p class="analysis-summary-text">${escapeHtml(a.summary)}</p>
        ${a.insufficient_reason ? `<p style="margin:4px 0 0;font-size:12.8px;">${escapeHtml(a.insufficient_reason)}</p>` : ""}
      </div>

      ${driversSectionHtml}

      <div class="analysis-columns">
        <div class="analysis-panel analysis-panel-obs">
          <h3 class="analysis-panel-title">
            <span>1. Verified Observations</span>
            <span class="badge badge-delayed">${a.observations.length}</span>
          </h3>
          ${obsHtml}
        </div>

        <div class="analysis-panel analysis-panel-int">
          <h3 class="analysis-panel-title">
            <span>2. Data-Supported Analysis</span>
            <span class="badge badge-neutral">${a.interpretations.length}</span>
          </h3>
          ${intHtml}
        </div>

        <div class="analysis-panel analysis-panel-unc">
          <h3 class="analysis-panel-title">
            <span>3. Uncertainty &amp; Limitations</span>
            <span class="badge badge-stale">${uncItems.length}</span>
          </h3>
          ${uncHtml}
        </div>
      </div>

      <div class="validation-strip">
        <span><strong>Claim Validator:</strong> ${a.validation?.passed ? "Passed" : "Adjusted"} — ${escapeHtml((a.validation?.notes || []).join(" "))}</span>
        <span>${escapeHtml(a.disclaimer)}</span>
      </div>
      ${renderSourceFooter(a.meta)}
    `;

    // Interactive citation highlighting
    analysisEl.querySelectorAll(".cite-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const target = document.getElementById(`ev-${chip.dataset.cite}`);
        if (!target) return;
        analysisEl.querySelectorAll(".evidence-item.highlighted").forEach((el) => el.classList.remove("highlighted"));
        target.classList.add("highlighted");
        target.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
  } else {
    analysisBadgesEl.innerHTML = "";
    analysisEl.innerHTML = `<div class="warning-box">${escapeHtml(analysisRes.reason?.message || "Analysis is temporarily unavailable.")}</div>`;
  }
}

/* ---------- Boot ---------- */
function handleRoute() {
  state.route = parseRoute();
  if (state.route.name === "detail") {
    renderDetail(state.route.symbol, state.route.exchange);
  } else {
    renderHome();
  }
}

async function init() {
  initPreferences();
  initSearch();

  brandLink.addEventListener("click", (ev) => {
    ev.preventDefault();
    navigate("/");
  });
  statusModalBtn.addEventListener("click", openSourcesModal);
  footerSourcesBtn.addEventListener("click", openSourcesModal);
  sourcesModalClose.addEventListener("click", closeSourcesModal);
  sourcesModal.addEventListener("click", (ev) => {
    if (ev.target === sourcesModal) closeSourcesModal();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !sourcesModal.classList.contains("hidden")) {
      closeSourcesModal();
    }
  });
  window.addEventListener("popstate", handleRoute);

  try {
    state.status = await api.getStatus();
    renderHeaderStatus();
  } catch (err) {
    headerSourceLabel.textContent = "OFFLINE";
    statusModalBtn.classList.add("is-error");
  }

  handleRoute();
}

init();
