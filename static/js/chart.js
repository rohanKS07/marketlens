/**
 * Interactive HiDPI Canvas financial chart engine (zero external CDN dependency).
 * Supports:
 * - Line/Area mode and Candlestick mode
 * - Aligned bottom volume histogram
 * - Optional normalized (Base 100) Benchmark & Sector overlay series
 * - Crosshair hover + keyboard arrow inspection
 * - Responsive ResizeObserver redraw and light/dark CSS token support
 */

import { escapeHtml, formatPrice, formatVolume } from "./format.js";

function readCssVar(name, fallback) {
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

export class MarketChart {
  constructor(containerEl, historyData, options = {}) {
    this.container = containerEl;
    this.history = historyData;
    this.mode = options.mode || "area"; // "area" | "candle"
    this.showBenchmark = Boolean(options.showBenchmark);
    this.showSector = Boolean(options.showSector);
    this.showSma20 = Boolean(options.showSma20);
    this.showSma50 = Boolean(options.showSma50);
    this.hoverIndex = null;

    this.container.innerHTML = "";
    this.container.setAttribute("tabindex", "0");
    this.container.setAttribute("role", "img");
    this.container.setAttribute(
      "aria-label",
      `Price history chart for ${historyData.symbol} over ${historyData.range}. Use left and right arrow keys to inspect sessions.`
    );

    this.canvas = document.createElement("canvas");
    this.canvas.className = "chart-canvas";
    this.container.appendChild(this.canvas);

    this.tooltip = document.createElement("div");
    this.tooltip.className = "chart-tooltip hidden";
    this.container.appendChild(this.tooltip);

    this._onMouseMove = this._handleMouseMove.bind(this);
    this._onMouseLeave = this._handleMouseLeave.bind(this);
    this._onKeyDown = this._handleKeyDown.bind(this);
    this._onTheme = () => this.draw();

    this.canvas.addEventListener("mousemove", this._onMouseMove);
    this.canvas.addEventListener("mouseleave", this._onMouseLeave);
    this.container.addEventListener("keydown", this._onKeyDown);
    window.addEventListener("ml-theme-change", this._onTheme);

    this._ro = new ResizeObserver(() => this.draw());
    this._ro.observe(this.container);

    this.draw();
  }

  setOptions({ mode, showBenchmark, showSector, showSma20, showSma50 }) {
    if (mode) this.mode = mode;
    if (typeof showBenchmark === "boolean") this.showBenchmark = showBenchmark;
    if (typeof showSector === "boolean") this.showSector = showSector;
    if (typeof showSma20 === "boolean") this.showSma20 = showSma20;
    if (typeof showSma50 === "boolean") this.showSma50 = showSma50;
    this.draw();
  }

  _computeSma(period) {
    const pts = this.history.points;
    const out = new Array(pts.length).fill(null);
    let sum = 0;
    for (let i = 0; i < pts.length; i++) {
      sum += pts[i].close;
      if (i >= period) sum -= pts[i - period].close;
      if (i >= period - 1) out[i] = sum / period;
    }
    return out;
  }

  destroy() {
    this._ro.disconnect();
    this.canvas.removeEventListener("mousemove", this._onMouseMove);
    this.canvas.removeEventListener("mouseleave", this._onMouseLeave);
    this.container.removeEventListener("keydown", this._onKeyDown);
    window.removeEventListener("ml-theme-change", this._onTheme);
  }

  _isNormalized() {
    return (
      (this.showBenchmark && this.history.benchmark?.points?.length >= 2) ||
      (this.showSector && this.history.sector_benchmark?.points?.length >= 2)
    );
  }

  _layout() {
    const rect = this.container.getBoundingClientRect();
    const width = Math.max(240, rect.width);
    const height = Math.max(220, rect.height);
    const pad = { top: 18, right: 68, bottom: 28, left: 14 };
    const plotW = width - pad.left - pad.right;
    const totalPlotH = height - pad.top - pad.bottom;
    const hasVol = this.history.points.some((p) => p.volume !== null && p.volume > 0);
    const volH = hasVol ? Math.round(totalPlotH * 0.2) : 0;
    const priceH = totalPlotH - (hasVol ? volH + 10 : 0);
    return { width, height, pad, plotW, priceH, volH, hasVol, volTop: pad.top + priceH + 10 };
  }

  _handleMouseMove(ev) {
    const pts = this.history.points;
    if (!pts.length) return;
    const rect = this.canvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const { pad, plotW } = this._layout();
    const ratio = Math.max(0, Math.min(1, (x - pad.left) / Math.max(1, plotW)));
    const idx = Math.round(ratio * (pts.length - 1));
    if (idx !== this.hoverIndex) {
      this.hoverIndex = idx;
      this.draw();
    }
    this._updateTooltip(idx, ev.clientX - rect.left, ev.clientY - rect.top);
  }

  _handleMouseLeave() {
    this.hoverIndex = null;
    this.tooltip.classList.add("hidden");
    this.draw();
  }

  _handleKeyDown(ev) {
    const pts = this.history.points;
    if (!pts.length) return;
    if (ev.key === "ArrowRight") {
      ev.preventDefault();
      this.hoverIndex = this.hoverIndex === null ? pts.length - 1 : Math.min(pts.length - 1, this.hoverIndex + 1);
      this.draw();
      this._updateTooltip(this.hoverIndex, 16, 16);
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      this.hoverIndex = this.hoverIndex === null ? pts.length - 1 : Math.max(0, this.hoverIndex - 1);
      this.draw();
      this._updateTooltip(this.hoverIndex, 16, 16);
    } else if (ev.key === "Escape") {
      this._handleMouseLeave();
    }
  }

  _alignSeries(series) {
    if (!series || !series.points || !series.points.length) return null;
    const byDate = new Map(series.points.map((p) => [p.date, p.close]));
    const pts = this.history.points;
    const vals = pts.map((p, idx) => byDate.get(p.date) ?? series.points[Math.min(idx, series.points.length - 1)].close);
    const base = vals[0];
    if (!base) return null;
    return vals.map((v) => ((v - base) / base) * 100);
  }

  _updateTooltip(idx, mouseX, mouseY) {
    const pts = this.history.points;
    const p = pts[idx];
    if (!p) return;
    const baseClose = pts[0].close || 1;
    const pctFromStart = ((p.close - baseClose) / baseClose) * 100;
    const cur = this.history.currency;
    const rows = [
      `<div class="chart-tooltip-date">${escapeHtml(p.date)}</div>`,
      `<div class="chart-tooltip-row"><span>Close</span><strong>${escapeHtml(formatPrice(p.close, cur))}</strong></div>`,
    ];
    if (p.open !== null && p.high !== null && p.low !== null) {
      rows.push(`<div class="chart-tooltip-row"><span>O / H / L</span><span>${Number(p.open).toFixed(2)} / ${Number(p.high).toFixed(2)} / ${Number(p.low).toFixed(2)}</span></div>`);
    }
    rows.push(
      `<div class="chart-tooltip-row"><span>vs Start</span><span>${pctFromStart >= 0 ? "+" : ""}${pctFromStart.toFixed(2)}%</span></div>`
    );
    if (p.volume !== null) {
      rows.push(`<div class="chart-tooltip-row"><span>Volume</span><span>${escapeHtml(formatVolume(p.volume))}</span></div>`);
    }
    if (this.showBenchmark && this.history.benchmark) {
      const bPct = this._alignSeries(this.history.benchmark);
      if (bPct && bPct[idx] !== undefined) {
        rows.push(`<div class="chart-tooltip-row"><span>${escapeHtml(this.history.benchmark.symbol)}</span><span>${bPct[idx] >= 0 ? "+" : ""}${bPct[idx].toFixed(2)}%</span></div>`);
      }
    }
    if (this.showSector && this.history.sector_benchmark) {
      const sPct = this._alignSeries(this.history.sector_benchmark);
      if (sPct && sPct[idx] !== undefined) {
        rows.push(`<div class="chart-tooltip-row"><span>${escapeHtml(this.history.sector_benchmark.symbol)}</span><span>${sPct[idx] >= 0 ? "+" : ""}${sPct[idx].toFixed(2)}%</span></div>`);
      }
    }

    this.tooltip.innerHTML = rows.join("");
    this.tooltip.classList.remove("hidden");

    const cw = this.container.clientWidth;
    const tw = this.tooltip.offsetWidth || 190;
    const left = mouseX + 18 + tw > cw - 70 ? Math.max(10, mouseX - tw - 16) : mouseX + 16;
    const top = Math.max(10, Math.min(mouseY - 12, this.container.clientHeight - 150));
    this.tooltip.style.left = `${left}px`;
    this.tooltip.style.top = `${top}px`;
  }

  draw() {
    const pts = this.history.points;
    const { width, height, pad, plotW, priceH, volH, hasVol, volTop } = this._layout();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(width * dpr);
    this.canvas.height = Math.round(height * dpr);
    const ctx = this.canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    if (!pts || pts.length < 2) {
      ctx.fillStyle = readCssVar("--ink-muted", "#64748b");
      ctx.font = "13px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Not enough historical points to render chart.", width / 2, height / 2);
      return;
    }

    const gridColor = readCssVar("--chart-grid", "#e8edf3");
    const mutedColor = readCssVar("--ink-muted", "#64748b");
    const gainColor = readCssVar("--gain", "#0a7d56");
    const lossColor = readCssVar("--loss", "#c22e3c");
    const benchColor = readCssVar("--chart-bench", "#3b82f6");
    const sectorColor = readCssVar("--chart-sector", "#7c3aed");

    const isUp = pts[pts.length - 1].close >= pts[0].close;
    const mainColor = isUp ? gainColor : lossColor;
    const normalized = this._isNormalized();

    const baseClose = pts[0].close || 1;
    const stockValues = normalized
      ? pts.map((p) => ((p.close - baseClose) / baseClose) * 100)
      : pts.map((p) => p.close);

    const benchVals = this.showBenchmark ? this._alignSeries(this.history.benchmark) : null;
    const sectorVals = this.showSector ? this._alignSeries(this.history.sector_benchmark) : null;

    let minY = Infinity;
    let maxY = -Infinity;
    const consider = (v) => {
      if (v === null || v === undefined || Number.isNaN(v)) return;
      if (v < minY) minY = v;
      if (v > maxY) maxY = v;
    };

    if (!normalized && this.mode === "candle") {
      pts.forEach((p) => {
        consider(p.low ?? p.close);
        consider(p.high ?? p.close);
      });
    } else {
      stockValues.forEach(consider);
    }
    if (benchVals) benchVals.forEach(consider);
    if (sectorVals) sectorVals.forEach(consider);

    if (minY === maxY) {
      minY -= 1;
      maxY += 1;
    }
    const yPad = (maxY - minY) * 0.08;
    minY -= yPad;
    maxY += yPad;

    const xAt = (i) => pad.left + (i / (pts.length - 1)) * plotW;
    const yAt = (v) => pad.top + ((maxY - v) / (maxY - minY)) * priceH;

    // Horizontal gridlines & Y-axis labels
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    ctx.fillStyle = mutedColor;
    ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textAlign = "left";
    const steps = 4;
    for (let s = 0; s <= steps; s++) {
      const val = minY + ((maxY - minY) * s) / steps;
      const y = Math.round(yAt(val)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();
      const label = normalized ? `${val >= 0 ? "+" : ""}${val.toFixed(1)}%` : val.toFixed(val >= 1000 ? 0 : 2);
      ctx.fillText(label, width - pad.right + 8, y + 3.5);
    }

    // Baseline zero line when normalized
    if (normalized && minY < 0 && maxY > 0) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = mutedColor;
      ctx.beginPath();
      const y0 = yAt(0);
      ctx.moveTo(pad.left, y0);
      ctx.lineTo(width - pad.right, y0);
      ctx.stroke();
      ctx.restore();
    }

    // Volume bars
    if (hasVol) {
      const maxVol = Math.max(...pts.map((p) => p.volume || 0), 1);
      const barW = Math.max(2, Math.min(10, (plotW / pts.length) * 0.66));
      pts.forEach((p, i) => {
        if (!p.volume) return;
        const h = (p.volume / maxVol) * volH;
        const upBar = i === 0 ? true : p.close >= pts[i - 1].close;
        ctx.fillStyle = upBar ? "rgba(10, 125, 86, 0.30)" : "rgba(194, 46, 60, 0.30)";
        ctx.fillRect(xAt(i) - barW / 2, volTop + volH - h, barW, h);
      });
    }

    // Main price series
    if (!normalized && this.mode === "candle") {
      const bodyW = Math.max(3, Math.min(11, (plotW / pts.length) * 0.62));
      pts.forEach((p, i) => {
        const x = xAt(i);
        const o = p.open ?? p.close;
        const h = p.high ?? Math.max(o, p.close);
        const l = p.low ?? Math.min(o, p.close);
        const c = p.close;
        const color = c >= o ? gainColor : lossColor;
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(x, yAt(h));
        ctx.lineTo(x, yAt(l));
        ctx.stroke();

        const top = yAt(Math.max(o, c));
        const bot = yAt(Math.min(o, c));
        ctx.fillStyle = color;
        ctx.fillRect(x - bodyW / 2, top, bodyW, Math.max(1.5, bot - top));
      });
    } else {
      // Soft area fill when not comparing overlays
      if (!normalized) {
        const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + priceH);
        grad.addColorStop(0, isUp ? "rgba(10, 125, 86, 0.20)" : "rgba(194, 46, 60, 0.20)");
        grad.addColorStop(1, "rgba(10, 125, 86, 0.0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        stockValues.forEach((v, i) => {
          const x = xAt(i);
          const y = yAt(v);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.lineTo(xAt(pts.length - 1), pad.top + priceH);
        ctx.lineTo(xAt(0), pad.top + priceH);
        ctx.closePath();
        ctx.fill();
      }

      ctx.strokeStyle = mainColor;
      ctx.lineWidth = 2.1;
      ctx.lineJoin = "round";
      ctx.beginPath();
      stockValues.forEach((v, i) => {
        const x = xAt(i);
        const y = yAt(v);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }

    // Optional Benchmark overlay
    if (benchVals) {
      ctx.strokeStyle = benchColor;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([5, 3]);
      ctx.beginPath();
      benchVals.forEach((v, i) => {
        const x = xAt(i);
        const y = yAt(v);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Optional Sector overlay
    if (sectorVals) {
      ctx.strokeStyle = sectorColor;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      sectorVals.forEach((v, i) => {
        const x = xAt(i);
        const y = yAt(v);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }

    // Optional Moving Average overlays (SMA 20 / SMA 50) when displaying price (not normalized %)
    if (!normalized && (this.showSma20 || this.showSma50)) {
      const drawMa = (vals, color) => {
        ctx.save();
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        let started = false;
        vals.forEach((v, i) => {
          if (v === null) return;
          const x = xAt(i);
          const y = yAt(v);
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else {
            ctx.lineTo(x, y);
          }
        });
        ctx.stroke();
        ctx.restore();
      };
      if (this.showSma20) drawMa(this._computeSma(20), "#e07a16");
      if (this.showSma50) drawMa(this._computeSma(50), "#8b5cf6");
    }

    // X-axis date ticks
    ctx.fillStyle = mutedColor;
    ctx.font = "11px Inter, sans-serif";
    const tickCount = Math.min(5, pts.length);
    for (let t = 0; t < tickCount; t++) {
      const idx = Math.round((t / Math.max(1, tickCount - 1)) * (pts.length - 1));
      const x = xAt(idx);
      ctx.textAlign = t === 0 ? "left" : t === tickCount - 1 ? "right" : "center";
      ctx.fillText(pts[idx].date.slice(2), x, height - 8);
    }

    // Hover crosshair
    if (this.hoverIndex !== null && pts[this.hoverIndex]) {
      const hx = xAt(this.hoverIndex);
      const hy = yAt(stockValues[this.hoverIndex]);
      ctx.save();
      ctx.strokeStyle = mutedColor;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, pad.top);
      ctx.lineTo(hx, hasVol ? volTop + volH : pad.top + priceH);
      ctx.stroke();
      ctx.restore();

      ctx.beginPath();
      ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = mainColor;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = readCssVar("--bg-surface", "#ffffff");
      ctx.stroke();
    }
  }
}
