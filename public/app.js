// JALRAKSHAK dashboard: talks to the FastAPI backend (/api/cities, /api/overview,
// /api/risk, /api/timeseries) and draws the map, ward details, chart and ranking.

const LEVEL_COLOR = { low: "#0aac23", medium: "#fbb315", high: "#dc3c3d" };
const LEVEL_ICON = { low: "✓", medium: "!", high: "▲" };
// Colours for the map and chart come from the theme in style.css
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

const DEFAULTS = { horizon: "3h", blockage: 20, green: 0, rain: 0, tide: "auto", offset: 0 };
const STALE_AFTER_MS = 60 * 60 * 1000;      // live data older than this is never called live
const SAVED_MAX_MS = 24 * 60 * 60 * 1000;   // how long a copy saved in this browser may be shown
const REFRESH_MS = 10 * 60 * 1000;
const RETRY_MS = 60 * 1000;
const state = {
  lang: recall("jal_lang") || "en",
  city: recall("jal_city") || "mumbai",
  cities: [],
  places: readPlaces(),   // cities found with the search box, newest first
  overview: [],
  mode: "live",
  date: "2005-07-26",
  ...DEFAULTS,
  selected: null,
  data: null,
  playing: null,
};

let map, chart, hoverBox, legend;
let markers = {};
let requestSeq = 0;
let overviewSeq = 0;
let lastSeries = null; // data of the chart on screen, to redraw it when the theme changes

// ------------------------------------------------------------------ i18n ----
function t(key, params = {}) {
  const dict = I18N[state.lang];
  let s = key.split(".").reduce((o, k) => (o ? o[k] : undefined), dict);
  if (s === undefined) s = key.split(".").reduce((o, k) => (o ? o[k] : undefined), I18N.en) ?? key;
  return s.replace(/\{(\w+)\}/g, (_, k) => (params[k] ?? ""));
}

function applyI18n() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  document.getElementById("langBtn").textContent = state.lang === "en" ? "मराठी" : "English";
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPh);
    el.setAttribute("aria-label", el.placeholder);
  });
  renderThemeButton();
  renderUsage();
  closeSearch();
  updateSliderLabels();
  renderCityPicker();
  renderOverview();
}

// ----------------------------------------------------------------- theme ----
const isDark = () => document.documentElement.dataset.theme === "dark";

// The button names the theme you would switch to.
function renderThemeButton() {
  const btn = document.getElementById("themeBtn");
  btn.textContent = isDark() ? `☀ ${t("theme_light")}` : `☾ ${t("theme_dark")}`;
  btn.title = t(isDark() ? "theme_to_light" : "theme_to_dark");
}

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  renderThemeButton();
  if (state.data) renderMap(state.data.wards);
  if (lastSeries && chart) drawChart(lastSeries);
}

function initTheme() {
  document.getElementById("themeBtn").addEventListener("click", () => {
    setTheme(!isDark());
    store("jal_theme", isDark() ? "dark" : "light");
  });
  // follow the device until the visitor chooses
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
    if (!recall("jal_theme")) setTheme(e.matches);
  });
}

// ------------------------------------------------------- API calls left ----
let usage = null;
let usageAt = 0;

async function loadUsage() {
  if (Date.now() - usageAt < 15000) return; // the count changes slowly; don't ask on every slider move
  usageAt = Date.now();
  try { usage = await api("/api/usage", new URLSearchParams()); } catch { usage = null; }
  renderUsage();
}

function renderUsage() {
  const el = document.getElementById("usagePill");
  el.hidden = !usage;
  if (!usage) return;
  const n = (x) => x.toLocaleString("en-IN");
  const share = usage.left / usage.limit;
  el.textContent = usage.left <= 0 ? t("usage_blocked") : t("usage_left", { left: n(usage.left), limit: n(usage.limit) });
  el.title = t("usage_tip", { used: n(usage.used) });
  el.className = `pill usage ${share <= 0 ? "out" : share < 0.2 ? "few" : ""}`;
}

// ---------------------------------------------------------------- cities ----
function cityName(id = state.city) {
  const c = [...state.cities, ...state.places].find((x) => x.id === id);
  return c ? (state.lang === "mr" ? c.name_mr : c.name) : "";
}

function renderCityPicker() {
  const name = cityName();
  document.getElementById("subtitle").textContent = t("subtitle", { city: name }).replace(/:\s*$/, "");
  if (!state.cities.length) return;
  const sel = document.getElementById("citySelect");
  const options = (list) => list.map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(cityName(c.id))}</option>`).join("");
  sel.innerHTML = state.places.length
    ? `<optgroup label="${t("main_cities")}">${options(state.cities)}</optgroup><optgroup label="${t("my_cities")}">${options(state.places)}</optgroup>`
    : options(state.cities);
  sel.value = state.city;
}

async function loadCities() {
  try {
    state.cities = (await api("/api/cities", new URLSearchParams())).cities;
    if (![...state.cities, ...state.places].some((c) => c.id === state.city)) state.city = state.cities[0].id;
    renderCityPicker();
  } catch (err) {
    showWarning(t("error", { msg: err.message }));
  }
}

// ----------------------------------------------------------- city search ----
const MAX_PLACES = 8;
let searchSeq = 0;
let searchHits = [];
let searchActive = -1;

function readPlaces() {
  try {
    const list = JSON.parse(recall("jal_places"));
    return Array.isArray(list) ? list.filter((p) => p && /^at:[\d.]+,[\d.]+$/.test(p.id) && p.name) : [];
  } catch { return []; }
}

async function runSearch() {
  const q = document.getElementById("citySearch").value.trim();
  const seq = ++searchSeq;
  if (q.length < 2) return closeSearch();
  showSearch([], t("search_wait"));
  try {
    const { results } = await api("/api/search", new URLSearchParams({ q }));
    if (seq === searchSeq) showSearch(results, results.length ? "" : t("search_none"));
  } catch (err) {
    if (seq === searchSeq) showSearch([], t("error", { msg: err.message }));
  }
}
const runSearchSoon = debounce(runSearch, 300);

function showSearch(hits, message = "") {
  searchHits = hits;
  searchActive = hits.length ? 0 : -1;
  const ul = document.getElementById("searchResults");
  ul.innerHTML = message ? `<li class="msg">${escapeHtml(message)}</li>` : hits.map((h, i) => `
    <li role="option" id="hit${i}" data-i="${i}"><b>${escapeHtml(state.lang === "mr" ? h.name_mr : h.name)}</b>
      <small>${escapeHtml(h.detailed ? t("search_detailed") : h.district)}</small></li>`).join("");
  ul.hidden = false;
  // mousedown, not click: it fires before the input loses focus and closes the list
  ul.querySelectorAll("[data-i]").forEach((li) => li.addEventListener("mousedown", (e) => { e.preventDefault(); pickHit(Number(li.dataset.i)); }));
  markHit();
}

function markHit() {
  const input = document.getElementById("citySearch");
  document.querySelectorAll("#searchResults [data-i]").forEach((li, i) => {
    li.setAttribute("aria-selected", i === searchActive);
    if (i === searchActive) li.scrollIntoView({ block: "nearest" });
  });
  input.setAttribute("aria-expanded", !document.getElementById("searchResults").hidden);
  if (searchActive >= 0) input.setAttribute("aria-activedescendant", `hit${searchActive}`);
  else input.removeAttribute("aria-activedescendant");
}

function closeSearch() {
  searchSeq++;
  searchHits = [];
  searchActive = -1;
  document.getElementById("searchResults").hidden = true;
  markHit();
}

function pickHit(i) {
  const hit = searchHits[i];
  if (!hit) return;
  if (!hit.detailed) {
    state.places = [hit, ...state.places.filter((p) => p.id !== hit.id)].slice(0, MAX_PLACES);
    store("jal_places", JSON.stringify(state.places));
  }
  const input = document.getElementById("citySearch");
  input.value = "";
  input.blur();
  closeSearch();
  if (hit.id === state.city) renderCityPicker();
  else selectCity(hit.id);
}

function initSearch() {
  const input = document.getElementById("citySearch");
  input.addEventListener("input", () => { searchHits = []; runSearchSoon(); });
  input.addEventListener("blur", closeSearch);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { input.value = ""; closeSearch(); }
    else if (e.key === "Enter") { e.preventDefault(); if (searchHits.length) pickHit(searchActive); }
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && searchHits.length) {
      e.preventDefault();
      searchActive = (searchActive + (e.key === "ArrowDown" ? 1 : -1) + searchHits.length) % searchHits.length;
      markHit();
    }
  });
}

function selectCity(id) {
  if (id === state.city) return;
  stopPlay();
  state.city = id;
  usageAt = 0; // a new city may cost a call, so show the new count
  store("jal_city", id);
  // forget the old city straight away, so its areas can't be clicked while the new one loads
  clearView();
  renderCityPicker();
  renderOverview();
  loadRisk();
}

function clearView() {
  state.selected = null;
  state.data = null;
  Object.values(markers).forEach((m) => m.remove());
  markers = {};
  hoverBox.show(null);
  if (chart) { chart.destroy(); chart = null; }
  document.getElementById("ranking").innerHTML = "";
  document.getElementById("detail").innerHTML = `<p class="muted" data-i18n="select_ward">${t("select_ward")}</p>`;
  ["cntHigh", "cntMedium", "cntLow", "maxRain", "tideNow", "source"].forEach((x) => (document.getElementById(x).textContent = "–"));
  document.getElementById("cityNote").hidden = true;
}

async function loadOverview() {
  const seq = ++overviewSeq;
  try {
    const p = params();
    p.delete("city"); // same answer for every city, so let the CDN share it
    const data = await api("/api/overview", p);
    if (seq !== overviewSeq) return;
    state.overview = data.cities;
  } catch {
    if (seq !== overviewSeq) return;
    state.overview = []; // the main view reports errors; don't show old comparisons
  }
  renderOverview();
}

function renderOverview() {
  const ul = document.getElementById("overview");
  ul.innerHTML = state.overview.map((c) => {
    const flag = state.mode === "live" && c.status !== "live" ? `<span class="flag ${c.status}">${t("pill_" + c.status)}</span>` : "";
    return `<li><button type="button" data-city="${c.id}" class="${c.id === state.city ? "selected" : ""}">
      ${badge(c.level, true)}<span class="ov-name">${escapeHtml(cityName(c.id))} ${flag}</span>
      <span class="ov-rain">${c.max_intensity_mmhr} mm/hr</span></button></li>`;
  }).join("");
  ul.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => selectCity(b.dataset.city)));
}

// ------------------------------------------------------------------- api ----
function params(extra = {}) {
  const p = new URLSearchParams({
    city: state.city, mode: state.mode, horizon: state.horizon, blockage: state.blockage, green: state.green,
    tide: state.tide, rain: state.rain, offset: state.offset, ...extra,
  });
  if (state.mode === "replay") p.set("date", state.date);
  return p;
}

async function api(path, p) {
  for (let attempt = 1; ; attempt++) {
    let res;
    try {
      res = await fetch(`${path}?${p.toString()}`, { signal: AbortSignal.timeout(30000) });
    } catch (err) {
      if (attempt === 1 && err.name !== "TimeoutError") { await wait(800); continue; } // brief network drop
      throw err;
    }
    const body = await res.json().catch(() => null);
    if (res.ok && body) return body;
    if (attempt === 1 && res.status >= 500 && res.status !== 503) { await wait(800); continue; }
    throw new Error(body?.detail || `HTTP ${res.status}`);
  }
}

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

// Browser storage can be full or blocked; the site must work without it.
function store(key, value) { try { localStorage.setItem(key, value); } catch { /* ignore */ } }
function recall(key) { try { return localStorage.getItem(key); } catch { return null; } }

// ------------------------------------------------- last good copy (browser) ----
const isDefaultView = () => state.mode === "live" && Object.keys(DEFAULTS).every((k) => state[k] === DEFAULTS[k]);
const ageMs = (meta) => Date.now() - Date.parse(meta.fetched_at);

function saveCopy(data) {
  if (isDefaultView() && data.meta.status === "live") store(`jal_last_${state.city}`, JSON.stringify(data));
}

function savedCopy() {
  if (!isDefaultView()) return null;
  try {
    const data = JSON.parse(recall(`jal_last_${state.city}`));
    return data && ageMs(data.meta) < SAVED_MAX_MS ? data : null;
  } catch { return null; }
}

// A response can also be old because the CDN served its last good copy, so check the age itself.
function markIfOld(data) {
  if (data.meta.status === "live" && ageMs(data.meta) > STALE_AFTER_MS) data.meta.status = "stale";
  return data;
}

function updateWarning() {
  const meta = state.data?.meta;
  if (meta?.status === "stale") showWarning(t("warn_stale", { when: meta.fetched_at.slice(0, 16).replace("T", " ") }));
  else showWarning(meta?.warning);
}

async function loadRisk() {
  const seq = ++requestSeq;
  setPill(t("loading"), "loading");
  try {
    const data = await api("/api/risk", params());
    if (seq !== requestSeq) return; // a newer request is on its way
    state.data = markIfOld(data);
    saveCopy(data);
    updateWarning();
    render();
    loadOverviewSoon();
    loadUsageSoon();
    if (!state.cities.length) loadCities();
  } catch (err) {
    if (seq !== requestSeq) return;
    stopPlay();
    loadUsageSoon();
    if (state.mode !== "live") {
      showWarning(t("error", { msg: err.message }));
      setPill("ERROR", "error");
      return;
    }
    // Live failed: keep what is on screen, else this browser's saved copy, else say so.
    // Whatever is shown must not stay marked as live.
    if (state.data && state.data.meta.mode !== "live") clearView();
    if (!state.data) state.data = savedCopy();
    if (state.data) {
      state.data.meta.status = "stale";
      render();
      updateWarning();
    } else {
      setPill(t("pill_none"), "stale", t("flag_none"));
      showWarning(t("warn_none"));
    }
  }
}

const loadRiskSoon = debounce(loadRisk, 250);
const loadOverviewSoon = debounce(loadOverview, 400);
const loadUsageSoon = debounce(loadUsage, 1000);

// ---------------------------------------------------------------- render ----
function render() {
  const { meta, summary, wards } = state.data;
  if (meta.place) {
    wards[0].name = cityName() || meta.city_id;
    wards[0].zone = t("place_zone");
    state.selected = wards[0].id; // only one area, so open it straight away
  }
  // time slider follows the dataset
  const off = document.getElementById("offset");
  off.min = meta.min_offset;
  off.max = meta.max_offset;
  off.value = meta.offset;
  state.offset = meta.offset;
  document.getElementById("timeLabel").textContent = formatViewTime(meta);

  showStatus(meta);
  document.getElementById("tideField").hidden = !meta.tidal;
  document.getElementById("tideNowLabel").hidden = !meta.tidal;
  document.getElementById("tideNow").hidden = !meta.tidal;
  const note = document.getElementById("cityNote");
  note.hidden = !meta.assumed;
  note.textContent = t(meta.place ? "place_note" : "city_note", { city: cityName() || meta.city });

  document.getElementById("cntHigh").textContent = summary.counts.high;
  document.getElementById("cntMedium").textContent = summary.counts.medium;
  document.getElementById("cntLow").textContent = summary.counts.low;
  document.getElementById("maxRain").textContent = `${summary.max_intensity_mmhr} mm/hr`;
  document.getElementById("tideNow").textContent = `${tideWord(meta.tide_now)} (${Math.round(meta.tide_now * 100)}%)`;
  document.getElementById("source").textContent = meta.source;
  document.getElementById("source").title = meta.tide_source;

  legend.refresh();
  renderMap(wards);
  renderRanking(wards);
  if (state.selected) renderDetail(state.selected);
}

function renderMap(wards) {
  const newCity = !Object.keys(markers).length;
  wards.forEach((w) => {
    const style = {
      radius: 9 + Math.sqrt(w.area_km2) * 1.7,
      fillColor: LEVEL_COLOR[w.level],
      fillOpacity: 0.85,
      color: w.id === state.selected ? css("--marker-selected") : css("--marker-line"),
      weight: w.id === state.selected ? 3 : 2,
    };
    if (!markers[w.id]) {
      const m = L.circleMarker([w.lat, w.lon], style).addTo(map);
      m.bindTooltip(w.id, { permanent: true, direction: "center", className: "ward-label" });
      m.on("click", () => selectWard(w.id));
      m.on("mouseover", () => hoverBox.show(w.id));
      m.on("mouseout", () => hoverBox.show(null));
      markers[w.id] = m;
    } else {
      markers[w.id].setStyle(style);
    }
  });
  if (newCity) map.fitBounds(wards.map((w) => [w.lat, w.lon]), { padding: [45, 45], maxZoom: state.data.meta.place ? 12 : 13 });
}

function renderRanking(wards) {
  const ul = document.getElementById("ranking");
  ul.innerHTML = wards.map((w) => `
    <li data-id="${w.id}" class="${w.id === state.selected ? "selected" : ""}">
      ${badge(w.level, true)}
      <span class="rk-name"><b>${w.id}</b> ${escapeHtml(w.name)}</span>
      <span class="rk-bar"><span style="width:${Math.min(w.ratio / 2, 1) * 100}%"></span><i></i></span>
      <span class="rk-val">${w.ratio.toFixed(2)}</span>
    </li>`).join("");
  ul.querySelectorAll("li").forEach((li) => li.addEventListener("click", () => selectWard(li.dataset.id)));
}

function selectWard(id) {
  state.selected = id;
  renderMap(state.data.wards);
  renderRanking(state.data.wards);
  renderDetail(id);
  const w = wardById(id);
  if (w) map.panTo([w.lat, w.lon], { animate: true });
}

async function renderDetail(id) {
  const w = wardById(id);
  if (!w) return;
  const place = state.data.meta.place;
  const flow = place ? `m³/s ${t("per_km2")}` : "m³/s";
  const tidePct = Math.round((1 - w.tide_factor) * 100);
  const explain = t(state.data.meta.assumed ? "explain_assumed" : "explain", {
    design: w.design_mmhr,
    blockage: state.blockage,
    tideTxt: tidePct > 0 ? t("explain_tide", { pct: tidePct }) : "",
    limit: w.limit_mmhr,
  });
  const tags = [
    w.low_lying ? `<span class="tag">${t("low_lying")}</span>` : "",
    w.coastal ? `<span class="tag">${t("coastal")}</span>` : "",
  ].join("");

  document.getElementById("detail").innerHTML = `
    <div class="detail-head">
      <div>
        <h2 class="ward-title">${place ? "" : `${w.id} · `}${escapeHtml(w.name)}</h2>
        <p class="muted">${escapeHtml(w.zone)}${place ? "" : ` · ${w.area_km2} km²`} ${tags}</p>
      </div>
      ${badge(w.level)}
    </div>
    <p class="explain">${explain}</p>
    <div class="metrics">
      <div><span>${t("rain")}</span><b>${w.intensity_mmhr}</b><small>mm/hr · ${t("peak_at")} ${w.peak_time.slice(11, 16)}</small></div>
      <div><span>${t("runoff")}</span><b>${w.runoff_m3s}</b><small>${flow} (C = ${w.runoff_c})</small></div>
      <div><span>${t("capacity")}</span><b>${w.effective_capacity_m3s}</b><small>${flow}</small></div>
      <div><span>${t("ratio")}</span><b>${w.ratio.toFixed(2)}</b><small>${t("limit")} ${w.limit_mmhr} mm/hr</small></div>
    </div>
    <div class="chart-wrap"><canvas id="wardChart" aria-label="Hourly rain versus drain limit"></canvas></div>
    ${w.hotspots.length ? `<h3>${t("hotspots")}</h3>
    <div class="chips">${w.hotspots.map((h) => `<span class="chip">${escapeHtml(h)}</span>`).join("")}</div>` : ""}
    <h3>${t("actions")}</h3>
    <ul class="actions">${w.solutions.map((s) => `<li>${escapeHtml(t("sol." + s.code, s.params))}</li>`).join("")}</ul>`;

  const city = state.city;
  try {
    const ts = await api("/api/timeseries", params({ id }));
    if (state.selected === id && state.city === city) drawChart(ts);
  } catch (err) {
    if (state.data?.meta.status !== "stale") showWarning(t("error", { msg: err.message }));
  }
}

function drawChart(ts) {
  const canvas = document.getElementById("wardChart");
  if (!canvas) return;
  lastSeries = ts;
  const ink = css("--ink"), ink2 = css("--ink-2");
  if (chart) chart.destroy();
  const viewIndex = ts.now_index + (state.data?.meta.offset ?? 0);
  const labels = ts.times.map((s) => s.slice(11, 16));

  const viewLine = {
    id: "viewLine",
    afterDatasetsDraw(c) {
      const x = c.scales.x.getPixelForValue(viewIndex);
      const { top, bottom } = c.chartArea;
      const ctx = c.ctx;
      ctx.save();
      ctx.strokeStyle = ink2;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
      ctx.restore();
    },
  };

  chart = new Chart(canvas, {
    data: {
      labels,
      datasets: [
        { type: "bar", label: t("chart_rain"), data: ts.rain, backgroundColor: css("--rain"),
          borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: "bottom", barPercentage: 0.7, categoryPercentage: 0.9, order: 2 },
        { type: "line", label: t("chart_limit"), data: ts.limit_mmhr, borderColor: ink, borderWidth: 2,
          borderDash: [6, 4], pointRadius: 0, pointHoverRadius: 4, stepped: true, order: 1 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "top", align: "start", labels: { boxWidth: 12, color: ink, font: { family: "Mukta" } } },
        tooltip: {
          callbacks: {
            title: (items) => ts.times[items[0].dataIndex].replace("T", " "),
            afterBody: (items) => `${t("ratio")}: ${t("level_" + ts.levels[items[0].dataIndex])}`,
          },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: ink2, maxRotation: 0, autoSkip: false,
          callback: (v, i) => (i % 6 === 0 ? labels[i] : "") } },
        y: { beginAtZero: true, grid: { color: css("--grid") }, ticks: { color: ink2 },
          title: { display: true, text: "mm/hr", color: ink2 } },
      },
    },
    plugins: [viewLine],
  });
}

// ---------------------------------------------------------------- helpers ---
function badge(level, compact = false) {
  return `<span class="badge ${compact ? "compact" : ""}"><i style="background:${LEVEL_COLOR[level]}">${LEVEL_ICON[level]}</i>${compact ? "" : t("level_" + level)}</span>`;
}
function wardById(id) { return state.data?.wards.find((w) => w.id === id); }
function tideWord(x) { return x >= 0.66 ? t("tide_high") : x >= 0.33 ? t("tide_mid") : t("tide_low"); }
function escapeHtml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function debounce(fn, ms) { let id; return (...a) => { clearTimeout(id); id = setTimeout(() => fn(...a), ms); }; }

function formatViewTime(meta) {
  const [d, hm] = meta.view_time.split("T");
  const [y, mo, da] = d.split("-").map(Number);
  const dt = new Date(y, mo - 1, da, Number(hm.slice(0, 2)));
  const day = dt.toLocaleDateString(state.lang === "mr" ? "mr-IN" : "en-IN", { weekday: "short", day: "numeric", month: "short", year: meta.mode === "replay" ? "numeric" : undefined });
  const rel = meta.mode === "replay" || (meta.status === "stale" && ageMs(meta) > STALE_AFTER_MS) ? "" : meta.offset === 0 ? ` (${t("now")})` : ` (${t("now")} ${meta.offset > 0 ? "+" : ""}${meta.offset} h)`;
  return `${day}, ${hm}${rel}`;
}

// The data flag in the header: live, stale, demo, replay, or rain set by the slider.
function showStatus(meta) {
  const kind = meta.rain_override > 0 ? "sim" : meta.status;
  const [day, time] = [meta.fetched_at.slice(0, 10), meta.fetched_at.slice(11, 16)];
  const when = kind === "stale" ? `${day} ${time}` : time;
  const suffix = kind === "live" || kind === "stale" ? ` · ${t("updated")} ${when} IST` : "";
  setPill(t("pill_" + kind) + suffix, kind, t("flag_" + kind));
}

function setPill(text, cls, title = "") {
  const el = document.getElementById("statusPill");
  el.textContent = text;
  el.title = title;
  el.className = `pill ${cls}`;
}

function showWarning(msg) {
  const el = document.getElementById("warning");
  el.hidden = !msg;
  el.textContent = msg || "";
}

function updateSliderLabels() {
  document.getElementById("blockageVal").textContent = `${state.blockage}%`;
  document.getElementById("greenVal").textContent = `${state.green}%`;
  document.getElementById("rainVal").textContent = state.rain > 0 ? `${state.rain} mm/hr` : t("off");
}

function setActive(groupId, attr, value) {
  document.querySelectorAll(`#${groupId} button`).forEach((b) => b.classList.toggle("active", b.dataset[attr] === value));
}

// ------------------------------------------------------------- playback ----
function togglePlay() {
  if (state.playing) return stopPlay();
  const btn = document.getElementById("playBtn");
  btn.textContent = "❚❚";
  btn.setAttribute("aria-label", "Pause");
  state.playing = setInterval(() => {
    const max = Number(document.getElementById("offset").max);
    if (state.offset >= max) return stopPlay();
    state.offset += 1;
    loadRisk();
  }, 1200);
}

function stopPlay() {
  clearInterval(state.playing);
  state.playing = null;
  const btn = document.getElementById("playBtn");
  btn.textContent = "▶";
  btn.setAttribute("aria-label", "Play");
}

// ------------------------------------------------------------------ setup ---
function initMap() {
  map = L.map("map", { zoomControl: true }).setView([19.08, 72.875], 11);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · Rain: <a href="https://open-meteo.com/">Open-Meteo</a>',
  }).addTo(map);

  legend = L.control({ position: "bottomleft" });
  legend.onAdd = () => L.DomUtil.create("div", "legend");
  legend.refresh = () => {
    legend.getContainer().innerHTML = ["high", "medium", "low"].map((l) => `<div>${badge(l)}</div>`).join("");
  };
  legend.addTo(map);
  legend.refresh();

  hoverBox = L.control({ position: "topright" });
  hoverBox.onAdd = () => { const d = L.DomUtil.create("div", "hoverbox"); d.hidden = true; return d; };
  hoverBox.show = (id) => {
    const el = hoverBox.getContainer();
    const w = id && wardById(id);
    el.hidden = !w;
    if (w) el.innerHTML = `<b>${w.id} · ${escapeHtml(w.name)}</b><br>${badge(w.level)} ${w.intensity_mmhr} mm/hr · ${t("ratio")} ${w.ratio.toFixed(2)}`;
  };
  hoverBox.addTo(map);
}

function initControls() {
  document.getElementById("langBtn").addEventListener("click", () => {
    state.lang = state.lang === "en" ? "mr" : "en";
    store("jal_lang", state.lang);
    applyI18n();
    if (state.data) { render(); updateWarning(); } else loadRisk();
  });

  document.getElementById("citySelect").addEventListener("change", (e) => selectCity(e.target.value));

  document.querySelectorAll("#modeGroup button").forEach((b) => b.addEventListener("click", () => {
    stopPlay();
    state.mode = b.dataset.mode;
    state.offset = 0;
    setActive("modeGroup", "mode", state.mode);
    document.getElementById("replayRow").hidden = state.mode !== "replay";
    if (state.mode === "replay") {
      state.horizon = "24h";
      document.getElementById("horizon").value = "24h";
    }
    loadRisk();
  }));
  document.getElementById("replayGo").addEventListener("click", () => {
    state.date = document.getElementById("replayDate").value || "2005-07-26";
    state.offset = 0;
    loadRisk();
  });

  document.getElementById("horizon").addEventListener("change", (e) => { state.horizon = e.target.value; loadRisk(); });

  ["blockage", "green", "rain"].forEach((id) => {
    document.getElementById(id).addEventListener("input", (e) => {
      state[id] = Number(e.target.value);
      updateSliderLabels();
      loadRiskSoon();
    });
  });

  document.querySelectorAll("#tideGroup button").forEach((b) => b.addEventListener("click", () => {
    state.tide = b.dataset.tide;
    setActive("tideGroup", "tide", state.tide);
    loadRisk();
  }));

  document.getElementById("offset").addEventListener("input", (e) => {
    stopPlay();
    state.offset = Number(e.target.value);
    loadRiskSoon();
  });
  document.getElementById("playBtn").addEventListener("click", togglePlay);

  document.getElementById("resetBtn").addEventListener("click", () => {
    stopPlay();
    Object.assign(state, DEFAULTS);
    document.getElementById("horizon").value = state.horizon;
    ["blockage", "green", "rain"].forEach((id) => (document.getElementById(id).value = state[id]));
    setActive("tideGroup", "tide", state.tide);
    updateSliderLabels();
    loadRisk();
  });

  // Keep live data current: refresh every 10 minutes, or every minute while something is wrong.
  // Hidden tabs don't refresh (saves the free quota); they catch up when opened again.
  let lastTry = Date.now();
  const refresh = () => {
    if (document.hidden || state.mode !== "live" || state.playing) return;
    const healthy = state.data?.meta.status === "live" && ageMs(state.data.meta) < STALE_AFTER_MS;
    if (Date.now() - lastTry < (healthy ? REFRESH_MS : RETRY_MS) - 1000) return;
    lastTry = Date.now();
    loadRisk();
  };
  setInterval(refresh, RETRY_MS);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("online", () => { lastTry = 0; refresh(); });
}

initMap();
initControls();
initSearch();
initTheme();
applyI18n();
loadCities().then(loadRisk);
