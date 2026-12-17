{
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

// ---------- форматирование ----------
const nf = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const nf1 = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nfc = new Intl.NumberFormat("ru-RU", { notation: "compact", maximumFractionDigits: 1 });
const hasKop = (n) => Math.round(Math.abs(n) * 100) % 100 !== 0;
const rub = (n) => `${(hasKop(n) ? nf2 : nf).format(n)} ₽`;
const rubExact = (n) => `${nf2.format(n)} ₽`;
// крупная сумма: от 100 млн — «1,23 млрд ₽» (точное значение в подсказке), иначе копейки мельче
const rubBig = (n) => {
  const a = Math.abs(n);
  if (a >= 1e9) return `${nf2.format(n / 1e9)} <span class="unit">млрд ₽</span>`;
  if (a >= 1e8) return `${nf1.format(n / 1e6)} <span class="unit">млн ₽</span>`;
  const [i, f] = nf2.format(n).split(",");
  return `${i}<span class="kop">,${f}</span> ₽`;
};
const pc = (n) => (n == null || !isFinite(n) ? "—" : `${nf1.format(n)} %`);
const qtyF = (n) => `${nf.format(n)} шт.`;
const dm = (iso) => iso.slice(8, 10) + "." + iso.slice(5, 7);
const dmy = (iso) => `${dm(iso)}.${iso.slice(0, 4)}`;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ratio = (a, b) => (b ? (a / b) * 100 : null);
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (s, n) => { const d = new Date(s + "T00:00:00"); d.setDate(d.getDate() + n); return iso(d); };

const MP = { ozon: "Ozon", wb: "Wildberries" };
const mpTag = (m) => `<span class="mp ${esc(m)}">${MP[m] || esc(m)}</span>`;
const KIND = { cogs: "Себестоимость", commission: "Комиссия", logistics: "Логистика", ads: "Реклама", other: "Прочее" };
const EXP = ["commission", "logistics", "ads", "other"];
const td = (label, html, cls = "") => `<td data-l="${label}"${cls ? ` class="${cls}"` : ""}>${html}</td>`;
const marginPill = (m) => `<span class="pill ${m == null ? "" : m < 0 ? "bad" : m < 15 ? "warn" : "good"}">${pc(m)}</span>`;
const DEF = {
  profit: "Маржинальная прибыль: выручка − себестоимость − расходы маркетплейса",
  margin: "Маржа / выручка",
  roi: "Маржа / себестоимость проданного",
  drr: "Доля рекламных расходов: реклама / выручка",
  mpexp: "Расходы маркетплейсов: комиссия + логистика + реклама",
};
const PAGE = 15;

const state = {
  meta: null, from: "", to: "", preset: null, dash: null,
  sales: { items: [], total: null }, purchases: [],
  group: "pm", sortBy: "profit", pnlAll: false, stockAll: false, tab: "sales", purchLimit: PAGE,
};

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : j.detail.map((d) => d.msg).join("; "); } catch {}
    throw new Error(msg);
  }
  return r.status === 204 ? null : r.json();
}
const q = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v != null && v !== "")).toString();

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), err ? 5000 : 2200);
}

// ---------- тема ----------
const darkMQ = matchMedia("(prefers-color-scheme: dark)");
const theme = () => document.documentElement.dataset.theme || (darkMQ.matches ? "dark" : "light");
const paintTheme = () => ($("#theme").textContent = theme() === "dark" ? "☀" : "☾");
$("#theme").onclick = () => {
  const t = theme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t; localStorage.setItem("theme", t); paintTheme();
};
darkMQ.addEventListener("change", paintTheme);
paintTheme();

// ---------- период ----------
function setPreset(p) {
  state.preset = p;
  $$("#presets button").forEach((b) => b.classList.toggle("on", b.dataset.preset === p));
  const { date_min, date_max } = state.meta;
  state.to = date_max;
  if (p === "all") state.from = date_min;
  else if (p === "q") {  // текущий календарный квартал
    const d = new Date(date_max + "T00:00:00");
    state.from = iso(new Date(d.getFullYear(), Math.floor(d.getMonth() / 3) * 3, 1));
  } else state.from = addDays(date_max, -(+p - 1));
}

// ---------- загрузка ----------
async function loadMeta() {
  state.meta = await api("/api/meta");
  $$("#dataset button").forEach((b) => b.classList.toggle("on", b.dataset.ds === state.meta.dataset));
}

async function load() {
  $("#dfrom").value = state.from; $("#dto").value = state.to;
  state.pnlAll = state.stockAll = false; state.purchLimit = PAGE;
  const [dash, sales, purchases] = await Promise.all([
    api(`/api/dashboard?${q({ date_from: state.from, date_to: state.to })}`),
    api(`/api/sales?${q({ date_from: state.from, date_to: state.to, limit: PAGE })}`),
    api(`/api/purchases?${q({ date_to: state.to })}`),
  ]);
  Object.assign(state, { dash, sales, purchases: purchases.reverse() });
  renderKpis(); drawChart(); renderWaterfall(); renderPnl(); renderStock(); renderOps();
}

// ---------- KPI ----------
function renderKpis() {
  const k = state.dash.kpi, e = state.dash.expenses_by_kind;
  const mpExp = EXP.reduce((a, x) => a + e[x], 0);
  const cards = [
    { key: "revenue", l: "Выручка", n: k.revenue, m: [qtyF(k.qty), `ср. цена ${k.qty ? rub(Math.round(k.revenue / k.qty)) : "—"}`].map((x) => `<span class="pill">${x}</span>`) },
    { key: "profit", l: "Маржа", t: DEF.profit, n: k.profit, m: [marginPill(k.margin), `<span class="pill" title="${DEF.roi}">ROI ${pc(ratio(k.profit, k.cogs))}</span>`] },
    { key: "mpexp", l: "Расходы МП", t: DEF.mpexp, n: mpExp, m: [`<span class="pill">${pc(ratio(mpExp, k.revenue))} выручки</span>`, `<span class="pill" title="${DEF.drr}">ДРР ${pc(ratio(e.ads, k.revenue))}</span>`] },
    { key: "stock", l: "Остатки", t: "Товарный запас по цене закупки на конец периода", n: k.stock_value, m: [`<span class="pill">${qtyF(k.stock_qty)}</span>`, `<span class="pill">${state.dash.stock.length} SKU</span>`] },
  ];
  $("#kpis").innerHTML = cards.map((c) => `<button type="button" class="kpi" data-k="${c.key}" title="${c.t ? c.t + "\n" : ""}${rubExact(c.n)}">
      <div class="l">${c.l}</div><div class="v">${rubBig(c.n)}</div><div class="m">${c.m.join("")}</div></button>`).join("");
  $$("#kpis .kpi").forEach((b) => (b.onclick = () => {
    if (b.dataset.k === "stock") return openStock();
    openSales({ title: b.querySelector(".l").textContent, sort: b.dataset.k });
  }));
}

// ---------- динамика: по дням или по неделям ----------
const chartRO = new ResizeObserver(() => drawChart());
chartRO.observe($("#chart"));

const MPC = { ozon: "#2f6bff", wb: "#b02ac9" };
let chartMode = localStorage.getItem("chartMode") || "total";

function buckets() {
  const days = state.dash?.daily || [];
  const add = (b, d) => {
    b.to = d.date; b.revenue += d.revenue; b.profit += d.profit;
    for (const [m, v] of Object.entries(d.by_mp)) {
      const x = (b.by_mp[m] ||= { revenue: 0, profit: 0 });
      x.revenue += v.revenue; x.profit += v.profit;
    }
  };
  const week = days.length > 62, out = [];
  for (const d of days) {  // по дням, а на длинных периодах — недели с понедельника
    const key = week ? addDays(d.date, -((new Date(d.date + "T00:00:00").getDay() + 6) % 7)) : d.date;
    let b = out[out.length - 1];
    if (!b || b.key !== key) out.push(b = { key, from: d.date, to: d.date, revenue: 0, profit: 0, by_mp: {} });
    add(b, d);
  }
  return { unit: week ? "week" : "day", list: out };
}

function renderLegend(list) {
  const mps = state.meta.marketplaces.map((m) => m.code);
  if (chartMode === "total") {
    $("#chart-legend").innerHTML = `<span><i class="dot rev"></i>Выручка</span><span><i class="dot pro"></i>Маржа</span>`;
    return mps;
  }
  const rev = Object.fromEntries(mps.map((m) => [m, list.reduce((a, b) => a + (b.by_mp[m]?.revenue || 0), 0)]));
  const all = Object.values(rev).reduce((a, x) => a + x, 0);
  $("#chart-legend").innerHTML = mps.map((m) => `<span title="Доля в выручке за период"><i class="dot ${m}"></i>${MP[m]} <b>${pc(ratio(rev[m], all))}</b></span>`).join("");
  return mps;
}

function drawChart() {
  const svg = $("#chart");
  if (!state.dash) return;
  const { unit, list } = buckets();
  const mps = renderLegend(list), byMp = chartMode === "mp";
  $("#chart-hint").textContent = (unit === "week" ? "по неделям" : "по дням") + (byMp ? " · светлее — выручка, ярче — маржа" : " · клик — продажи");
  const W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !list.length) { svg.innerHTML = ""; return; }
  const pad = { t: 24, b: 26, l: 18, r: 18 };
  const series = (b) => (byMp ? mps.map((m) => ({ m, ...(b.by_mp[m] || { revenue: 0, profit: 0 }) })) : [{ m: null, revenue: b.revenue, profit: b.profit }]);
  const vals = list.flatMap(series);
  const maxV = Math.max(1, ...vals.map((d) => d.revenue));
  const minV = Math.min(0, ...vals.map((d) => d.profit));
  const y = (v) => pad.t + ((maxV - v) / (maxV - minV)) * (H - pad.t - pad.b);
  const step = (W - pad.l - pad.r) / list.length, y0 = y(0);
  const n = byMp ? mps.length : 1, gap = byMp ? Math.min(4, step * 0.06) : 0;
  const bw = Math.max(2, Math.min(byMp ? 30 : 56, (step * 0.72 - gap * (n - 1)) / n)), pw = bw * 0.55;
  const every = Math.ceil(48 / step), showVals = step / n > 44;
  const grid = [0.25, 0.5, 0.75, 1].map((f) => `<line x1="0" x2="${W}" y1="${y(maxV * f)}" y2="${y(maxV * f)}" stroke="var(--line2)"/>`).join("");
  const label = (b) => (unit === "week" ? `${dm(b.from)}–${dm(b.to)}` : dm(b.from));
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = grid + `<line x1="0" x2="${W}" y1="${y0}" y2="${y0}" stroke="var(--line)"/>` + list.map((b, i) => {
    const cx = pad.l + step * i + step / 2, ser = series(b), groupW = n * bw + (n - 1) * gap;
    const tip = `${label(b)} · выручка ${rub(b.revenue)} · маржа ${rub(b.profit)}` +
      (byMp ? ser.map((s) => `\n${MP[s.m]}: выручка ${rub(s.revenue)} (${pc(ratio(s.revenue, b.revenue))}), маржа ${rub(s.profit)}`).join("") : "");
    const bars = ser.map((s, j) => {
      const x = cx - groupW / 2 + j * (bw + gap), py = y(s.profit);
      const soft = s.m ? `fill="${MPC[s.m]}" fill-opacity=".28"` : `fill="var(--accent-soft)"`;
      const hard = s.profit < 0 ? "var(--neg)" : s.m ? MPC[s.m] : "var(--accent)";
      return `<g class="bar" data-m="${s.m || ""}">
        <rect x="${x}" y="${y(s.revenue)}" width="${bw}" height="${Math.max(0, y0 - y(s.revenue))}" rx="3" ${soft}/>
        <rect x="${x + (bw - pw) / 2}" y="${Math.min(py, y0)}" width="${pw}" height="${Math.abs(py - y0)}" rx="2" fill="${hard}"/>
        ${showVals && s.revenue ? `<text class="val" x="${x + bw / 2}" y="${y(s.revenue) - 7}" text-anchor="middle">${nfc.format(s.revenue)}</text>` : ""}</g>`;
    }).join("");
    return `<g class="day" data-i="${i}"><title>${tip}</title>
      <rect class="hit" x="${cx - step / 2}" y="0" width="${step}" height="${H - pad.b}" rx="6" fill="transparent"/>${bars}
      ${i % every === 0 ? `<text x="${cx}" y="${H - 6}" text-anchor="middle">${dm(b.from)}</text>` : ""}</g>`;
  }).join("");
  $$("#chart .day").forEach((g) => (g.onclick = (ev) => {
    const b = list[g.dataset.i], m = ev.target.closest(".bar")?.dataset.m || null;
    const t = unit === "week" ? `Продажи за ${label(b)}` : `Продажи за ${dm(b.from)}`;
    openSales({ title: m ? `${t} · ${MP[m]}` : t, from: b.from, to: b.to, marketplace: m });
  }));
}

$$("#chart-mode button").forEach((btn) => {
  btn.classList.toggle("on", btn.dataset.m === chartMode);
  btn.onclick = () => {
    chartMode = btn.dataset.m; localStorage.setItem("chartMode", chartMode);
    $$("#chart-mode button").forEach((x) => x.classList.toggle("on", x === btn)); drawChart();
  };
});

// ---------- структура выручки ----------
function renderWaterfall() {
  const k = state.dash.kpi, e = state.dash.expenses_by_kind;
  if (!k.revenue) { $("#waterfall").innerHTML = `<div class="empty">Нет продаж за период</div>`; return; }
  const per = (v) => (v / k.revenue) * 100;
  const steps = [["cogs", k.cogs], ...EXP.map((x) => [x, e[x]])].filter(([, v]) => v > 0);
  const abs = { revenue: k.revenue, profit: k.profit, cogs: k.cogs, ...e };
  const short = (v) => `${nfc.format(v)} ₽`;   // «543,2 млн ₽», «1,8 тыс. ₽»
  let left = 100;
  const row = (key, label, bar, pct, sign, cls = "") => `<div class="wf-r ${cls}" data-k="${key}"
      title="${label}: ${rubExact(abs[key])} — ${nf1.format(Math.abs(per(abs[key])))} % выручки">
    <div class="wf-l">${label}</div><div class="wf-track">${bar}</div>
    <div class="wf-v">${sign}${nf1.format(pct)} %<small>${sign}${short(Math.abs(abs[key]))}</small></div></div>`;
  const rows = [row("revenue", "Выручка", `<div class="wf-bar rev" style="left:0;width:100%"></div>`, 100, "")];
  for (const [key, v] of steps) {
    const p = per(v); left -= p;
    rows.push(row(key, KIND[key], `<div class="wf-bar" style="left:${Math.max(0, left)}%;width:${p}%"></div>`, p, "−"));
  }
  const pp = per(k.profit);
  rows.push(row("profit", "Маржа", `<div class="wf-bar ${pp < 0 ? "loss" : "pro"}" style="left:0;width:${Math.abs(pp)}%;top:11px"></div>`,
    Math.abs(pp), pp < 0 ? "−" : "", "total"));
  $("#waterfall").innerHTML = `<div class="wf">${rows.join("")}</div>`;
  $$("#waterfall .wf-r").forEach((r) => (r.onclick = () => openSales({ title: r.querySelector(".wf-l").textContent, sort: r.dataset.k })));
}

// ---------- юнит-экономика ----------
const PNL_COLS = [
  ["qty", "Продано", ""], ["revenue", "Выручка", ""], ["profit", "Маржа", DEF.profit],
  ["margin", "Маржинальность", DEF.margin], ["roi", "ROI", DEF.roi], ["drr", "ДРР", DEF.drr],
];

function groupRows() {
  const g = state.group, out = {};
  for (const x of state.dash.rows) {
    const key = g === "pm" ? `${x.product_id}|${x.marketplace}` : g === "p" ? x.product_id : x.marketplace;
    const a = (out[key] ||= { product_id: g !== "m" ? x.product_id : null, product: x.product, marketplace: g !== "p" ? x.marketplace : null,
      qty: 0, revenue: 0, cogs: 0, commission: 0, logistics: 0, ads: 0, other: 0, profit: 0 });
    for (const f of ["qty", "revenue", "cogs", "commission", "logistics", "ads", "other", "profit"]) a[f] += x[f];
  }
  const rows = Object.values(out).map((a) => ({ ...a, margin: ratio(a.profit, a.revenue), roi: ratio(a.profit, a.cogs), drr: ratio(a.ads, a.revenue) }));
  return rows.sort((a, b) => (b[state.sortBy] ?? -1e18) - (a[state.sortBy] ?? -1e18));
}

function renderPnl() {
  const all = groupRows(), g = state.group, LIMIT = 12;
  const rows = state.pnlAll ? all : all.slice(0, LIMIT);
  if (!all.length) { $("#pnl").innerHTML = `<tbody><tr><td class="empty">Нет продаж за выбранный период</td></tr></tbody>`; $("#pnl-more").innerHTML = ""; return; }
  const name = (x) => g === "m" ? mpTag(x.marketplace) : esc(x.product) + (g === "pm" ? `<div class="sub">${mpTag(x.marketplace)}</div>` : "");
  const flag = (x) => x.profit < 0 ? `<span class="pill bad">убыток</span>` : x.margin < 15 ? `<span class="pill warn">низкая маржа</span>` : "";
  const cell = { qty: (x) => qtyF(x.qty), revenue: (x) => rub(x.revenue), profit: (x) => rub(x.profit),
    margin: (x) => marginPill(x.margin), roi: (x) => pc(x.roi), drr: (x) => pc(x.drr) };
  $("#pnl").innerHTML = `<thead><tr><th>${g === "m" ? "Площадка" : "Товар"}</th>
      ${PNL_COLS.map(([k, l, t]) => `<th class="num sortable${state.sortBy === k ? " on" : ""}" data-s="${k}"${t ? ` title="${t}"` : ""}>${l}${state.sortBy === k ? " ↓" : ""}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((x, i) => `<tr class="click" data-i="${i}" tabindex="0">
      ${td("", `<div class="nmrow"><div>${name(x)}</div>${flag(x)}</div>`, "nm")}
      ${PNL_COLS.map(([k, l]) => td(l, cell[k](x), "num" + (k === "profit" && x.profit < 0 ? " neg" : ""))).join("")}
    </tr>`).join("")}</tbody>`;
  $("#pnl-more").innerHTML = all.length > LIMIT
    ? `<span class="muted">${state.pnlAll ? `Все ${all.length}` : `Топ-${LIMIT} из ${all.length}`} · сортировка: ${PNL_COLS.find((c) => c[0] === state.sortBy)[1].toLowerCase()}</span>
       <button class="btn" type="button" id="pnl-toggle">${state.pnlAll ? "Свернуть" : "Показать все"}</button>` : "";
  if ($("#pnl-toggle")) $("#pnl-toggle").onclick = () => { state.pnlAll = !state.pnlAll; renderPnl(); };
  $$("#pnl th.sortable").forEach((th) => (th.onclick = () => { state.sortBy = th.dataset.s; renderPnl(); }));
  $$("#pnl tr.click").forEach((tr) => (tr.onclick = tr.onkeydown = (ev) => {
    if (ev.type === "keydown" && ev.key !== "Enter") return;
    const x = rows[tr.dataset.i];
    const title = [x.product_id ? x.product : null, x.marketplace ? MP[x.marketplace] : null].filter(Boolean).join(" · ");
    openSales({ title, product_id: x.product_id, marketplace: x.marketplace, sort: "profit" });
  }));
}

// ---------- остатки ----------
function renderStock() {
  const all = [...state.dash.stock].sort((a, b) => b.value - a.value), LIMIT = 8;
  const st = state.stockAll ? all : all.slice(0, LIMIT);
  const total = state.dash.kpi.stock_value || 1;
  $("#stock-date").textContent = `на ${dm(state.dash.period.to)}`;
  $("#stock").innerHTML = !all.length ? `<div class="empty">Остатков нет</div>` : st.map((p) => `
    <div class="st" data-id="${p.product_id}" tabindex="0" title="${rubExact(p.value)}">
      <div><div class="st-n">${esc(p.product)}</div><div class="st-s">${qtyF(p.qty)} · партий: ${p.batches.length}</div></div>
      <div class="num">${rub(Math.round(p.value))}<div class="st-s">${pc((p.value / total) * 100)}</div></div>
      <div class="st-bar"><i style="width:${(p.value / total) * 100}%"></i></div>
    </div>`).join("");
  $("#stock-more").innerHTML = all.length > LIMIT
    ? `<span class="muted">${state.stockAll ? `Все ${all.length}` : `Крупнейшие ${LIMIT} из ${all.length}`}</span><button class="btn" type="button" id="stock-toggle">${state.stockAll ? "Свернуть" : "Показать все"}</button>` : "";
  if ($("#stock-toggle")) $("#stock-toggle").onclick = () => { state.stockAll = !state.stockAll; renderStock(); };
  $$("#stock .st").forEach((r) => (r.onclick = () => openStock(+r.dataset.id)));
}

// ---------- операции ----------
function renderOps() {
  $("#add").textContent = state.tab === "sales" ? "+ Добавить продажу" : "+ Добавить поступление";
  const del = (id, i) => td("", `<span class="acts"><button class="del ed" type="button" data-ed="${i}" title="Изменить" aria-label="Изменить">✎</button><button class="del" type="button" data-del="${id}" title="Удалить" aria-label="Удалить">✕</button></span>`, "num");
  let shown, total;
  if (state.tab === "sales") {
    const items = state.sales.items; shown = items.length; total = state.sales.total.count;
    $("#ops").innerHTML = `<thead><tr><th>Дата</th><th>Площадка</th><th>Товар</th><th class="num">Кол-во</th><th class="num">Цена</th>
      <th class="num">Выручка</th><th class="num">Себестоимость</th><th class="num">Расходы МП</th><th class="num">Маржа</th><th></th></tr></thead><tbody>` +
      (items.map((s, i) => `<tr class="click" data-i="${i}">${td("", `${esc(s.product)} · ${dm(s.date)}`, "nm only-m")}
        ${td("Дата", dm(s.date), "hide-m")}${td("Площадка", mpTag(s.marketplace))}${td("Товар", esc(s.product) + (s.external_id ? '<span class="api-tag" title="Загружено из API площадки">API</span>' : ""), "hide-m nm")}
        ${td("Кол-во", nf.format(s.qty), "num")}${td("Цена", rub(s.unit_price), "num")}${td("Выручка", rub(s.revenue), "num")}
        ${td("Себестоимость", rub(s.cogs), "num")}${td("Расходы МП", rub(s.expenses_total), "num")}
        ${td("Маржа", rub(s.profit), "num " + (s.profit < 0 ? "neg" : ""))}${del(s.id, i)}</tr>`).join("")
       || `<tr><td colspan="10" class="empty">Нет продаж за период</td></tr>`) + "</tbody>";
  } else {
    const items = state.purchases.slice(0, state.purchLimit); shown = items.length; total = state.purchases.length;
    $("#ops").innerHTML = `<thead><tr><th>Дата</th><th>Товар</th><th class="num">Кол-во</th><th class="num">Цена закупки</th>
      <th class="num">Сумма</th><th class="num">Не продано</th><th></th></tr></thead><tbody>` +
      (items.map((p, i) => `<tr>${td("", `${esc(p.product)} · ${dm(p.date)}`, "nm only-m")}
        ${td("Дата", dm(p.date), "hide-m")}${td("Товар", esc(p.product), "hide-m nm")}${td("Кол-во", nf.format(p.qty), "num")}
        ${td("Цена закупки", rub(p.unit_cost), "num")}${td("Сумма", rub(p.amount), "num")}${td("Не продано", qtyF(p.qty_left), "num")}${del(p.id, i)}</tr>`).join("")
       || `<tr><td colspan="7" class="empty">Нет поступлений</td></tr>`) + "</tbody>";
  }
  $("#more").innerHTML = total > shown
    ? `<span class="muted">Показано ${nf.format(shown)} из ${nf.format(total)}, свежие сверху</span><button class="btn" type="button" id="more-btn">Показать ещё</button>` : "";
  if ($("#more-btn")) $("#more-btn").onclick = moreOps;
  $$("#ops tr.click").forEach((tr) => (tr.onclick = (ev) => {
    if (ev.target.closest("[data-del],[data-ed]")) return;
    const s = state.sales.items[tr.dataset.i];
    openSales({ title: `Продажа от ${dm(s.date)}`, list: [s] });
  }));
  $$("#ops [data-ed]").forEach((b) => (b.onclick = () => {
    const op = state.tab === "sales" ? state.sales.items[b.dataset.ed] : state.purchases[b.dataset.ed];
    openForm(op.product_id, op);
  }));
  $$("#ops [data-del]").forEach((b) => (b.onclick = () =>
    remove(`/api/${state.tab}/${b.dataset.del}`, state.tab === "sales" ? "Продажа удалена" : "Поступление удалено")));
}

async function moreOps() {
  if (state.tab === "purchases") { state.purchLimit += PAGE * 2; return renderOps(); }
  const next = await api(`/api/sales?${q({ date_from: state.from, date_to: state.to, limit: PAGE * 2, offset: state.sales.items.length })}`);
  state.sales.items.push(...next.items);
  renderOps();
}

// ---------- детализация ----------
function openDrawer(html) { $("#drawer-body").innerHTML = html; $("#drawer").hidden = false; $("#drawer-x").focus(); }
function closeDrawer() { $("#drawer").hidden = true; }

function saleCard(s, focus) {
  const hl = (k) => (focus === k || (focus === "mpexp" && EXP.includes(k)) ? ' class="hl"' : "");
  const fifo = s.fifo.map((a) => `<tr class="f${focus === "cogs" ? " hl" : ""}"><td>партия от ${dmy(a.purchase_date)}: ${nf.format(a.qty)} × ${rub(a.unit_cost)}</td><td class="num">−${rub(a.amount)}</td></tr>`).join("");
  const exp = EXP.filter((k) => s.expenses[k] != null).map((k) => `<tr${hl(k)}><td>${KIND[k]}</td><td class="num">−${rub(s.expenses[k])}</td></tr>`).join("");
  return `<div class="op"><div class="op-h"><span>${dm(s.date)} · ${mpTag(s.marketplace)} · ${esc(s.product)}</span><span class="muted">${s.external_id ? `${MP[s.marketplace]}: ${esc(s.external_id.length > 14 ? s.external_id.slice(0, 12) + "…" : s.external_id)}` : `#${s.id}`}</span></div>
    <table class="calc">
      <tr${hl("revenue")}><td>Выручка: ${nf.format(s.qty)} × ${rub(s.unit_price)}</td><td class="num">${rub(s.revenue)}</td></tr>
      <tr${hl("cogs")}><td>Себестоимость (FIFO)</td><td class="num">−${rub(s.cogs)}</td></tr>${fifo}${exp}
      <tr class="total${focus === "profit" ? " hl" : ""}"><td>Маржа</td><td class="num ${s.profit < 0 ? "neg" : ""}">${rub(s.profit)}</td></tr>
    </table></div>`;
}

const SORT_LABEL = { revenue: "по выручке", profit: "по марже", cogs: "по себестоимости", mpexp: "по расходам МП",
  commission: "по комиссии", logistics: "по логистике", ads: "по рекламе" };

async function openSales({ title, sort, product_id, marketplace, from, to, list }) {
  const range = { date_from: from || state.from, date_to: to || state.to };
  const params = { ...range, product_id, marketplace, sort: SORT_LABEL[sort] ? sort : "date" };
  openDrawer(`<h3 id="drawer-title">${esc(title)}</h3><div class="sub">Загрузка…</div>`);
  let items = list, total = null;
  if (!list) ({ items, total } = await api(`/api/sales?${q({ ...params, limit: 50 })}`));
  const T = total || { count: items.length, revenue: items.reduce((a, s) => a + s.revenue, 0), profit: items.reduce((a, s) => a + s.profit, 0) };
  const render = () => {
    $("#drawer-body").innerHTML = `<h3 id="drawer-title">${esc(title)}</h3>
      <div class="sub">${range.date_from === range.date_to ? dmy(range.date_from) : `${dmy(range.date_from)} – ${dmy(range.date_to)}`} · операций: ${nf.format(T.count)}${!list && params.sort !== "date" ? ` · сначала крупнейшие ${SORT_LABEL[params.sort]}` : ""}</div>
      <div class="sum"><div><span>Выручка</span><b title="${rubExact(T.revenue)}">${rubBig(T.revenue)}</b></div>
        <div><span>Маржа</span><b class="${T.profit < 0 ? "neg" : ""}" title="${rubExact(T.profit)}">${rubBig(T.profit)}</b></div>
        <div><span>Маржинальность</span><b>${pc(ratio(T.profit, T.revenue))}</b></div></div>
      ${items.map((s) => saleCard(s, sort)).join("") || '<div class="empty">Нет операций</div>'}
      ${T.count > items.length ? `<div class="more"><span class="muted">Показано ${nf.format(items.length)} из ${nf.format(T.count)}</span><button class="btn" type="button" id="dr-more">Показать ещё</button></div>` : ""}`;
    if ($("#dr-more")) $("#dr-more").onclick = async () => {
      const next = await api(`/api/sales?${q({ ...params, limit: 50, offset: items.length })}`);
      items = items.concat(next.items); render();
    };
  };
  render();
}

function openStock(productId) {
  const st = [...state.dash.stock].filter((p) => !productId || p.product_id === productId).sort((a, b) => b.value - a.value);
  openDrawer(`<h3 id="drawer-title">Остатки</h3><div class="sub">на ${dmy(state.dash.period.to)} · непроданные остатки партий по цене закупки (FIFO)</div>
    ${st.map((p) => `<div class="op"><div class="op-h"><span>${esc(p.product)}</span><span class="num">${rub(p.value)}</span></div><table class="calc">
      ${p.batches.map((b) => `<tr><td>Партия от ${dmy(b.date)}: ${qtyF(b.qty)} × ${rub(b.unit_cost)}</td><td class="num">${rub(b.value)}</td></tr>`).join("")}
    </table></div>`).join("") || '<div class="empty">Остатков нет</div>'}`);
}

// ---------- формы ----------
function openForm(selected, op = null) {
  const sale = state.tab === "sales";
  const val = (k) => (op && op[k] != null ? ` value="${esc(op[k])}"` : "");
  const exp = (k) => (op && op.expenses && op.expenses[k] ? ` value="${op.expenses[k]}"` : "");
  const prod = state.meta.products.map((p) => `<option value="${p.id}"${p.id === selected ? " selected" : ""}>${esc(p.name)}</option>`).join("")
    + `<option value="new">+ Новый товар…</option>`;
  const f = (name, label, attrs = "") => `<label for="f-${name}">${label}<input id="f-${name}" name="${name}" type="number" min="0" step="0.01" inputmode="decimal" ${attrs}></label>`;
  const title = op ? (sale ? "Изменить продажу" : "Изменить поступление") : (sale ? "Новая продажа" : "Новое поступление");
  const hint = op
    ? (sale ? "FIFO пересчитается по всей истории: изменится себестоимость этой и следующих продаж товара"
            : `Себестоимость продаж из этой партии пересчитается по FIFO${op.qty_left < op.qty ? `. Уже продано ${op.qty - op.qty_left} шт. — меньше нельзя` : ""}`)
      + (op.external_id ? `<br><b>Загружено из API ${MP[op.marketplace]}</b>: если площадка пришлёт эту операцию с другими данными, они перезапишут правку` : "")
    : (sale ? "Себестоимость спишется по FIFO, показатели пересчитаются" : "Партия встанет в очередь FIFO по дате; можно задним числом");
  const mpOpt = (m) => `<option value="${m}"${op && op.marketplace === m ? " selected" : ""}>${MP[m]}</option>`;
  openDrawer(`<h3 id="drawer-title">${title}</h3>
    <div class="sub">${hint}</div>
    <form class="form" id="f">
      <label for="f-date">Дата<input id="f-date" name="date" type="date" required value="${op ? op.date : state.meta.date_max}"></label>
      ${sale ? `<label for="f-mp">Площадка<select id="f-mp" name="marketplace">${mpOpt("ozon")}${mpOpt("wb")}</select></label>` : ""}
      <label for="f-product" class="${sale ? "full" : ""}">Товар<select id="f-product" name="product_id">${prod}</select></label>
      <label for="f-qty">Количество, шт.<input id="f-qty" name="qty" type="number" min="1" step="1" inputmode="numeric" required${val("qty")}></label>
      ${sale ? f("unit_price", "Цена за единицу, ₽", "required" + val("unit_price")) : f("unit_cost", "Цена закупки, ₽", "required" + val("unit_cost"))}
      ${sale ? `<div class="sec">Расходы маркетплейса по продаже</div>${f("commission", "Комиссия, ₽", exp("commission"))}${f("logistics", "Логистика, ₽", exp("logistics"))}${f("ads", "Реклама, ₽", exp("ads"))}` : ""}
      ${op ? `<button class="btn full" type="button" id="f-cancel">Отмена</button>` : ""}
      <button class="btn primary full" type="submit">${op ? "Сохранить" : sale ? "Добавить продажу" : "Добавить поступление"}</button>
    </form>`);
  $("#f-qty").focus();
  if (op) $("#f-cancel").onclick = closeDrawer;
  $("#f-product").onchange = (e) => { if (e.target.value === "new") openProductForm(null, () => openForm(op ? op.product_id : state.meta.products[0]?.id, op), (id) => openForm(id, op)); };
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    for (const k of Object.keys(fd)) if (fd[k] === "") delete fd[k];
    try {
      const path = sale ? "/api/sales" : "/api/purchases";
      await api(op ? `${path}/${op.id}` : path, { method: op ? "PUT" : "POST", body: JSON.stringify(fd) });
      closeDrawer();
      toast(op ? "Изменения сохранены, FIFO и показатели пересчитаны"
               : sale ? "Продажа добавлена, показатели пересчитаны" : "Поступление добавлено, FIFO пересчитан");
      await refreshAll();
    } catch (err) { toast(err.message, true); }
  };
}

// ---------- справочник товаров ----------
async function openCatalog() {
  openDrawer(`<h3 id="drawer-title">Каталог товаров</h3><div class="sub">Загрузка…</div>`);
  const list = await api("/api/products");
  const ids = (p) => [p.ozon_sku && `Ozon ${esc(p.ozon_sku)}`, p.wb_nm_id && `WB ${esc(p.wb_nm_id)}`].filter(Boolean).join(" · ") || "нет карточек на площадках";
  $("#drawer-body").innerHTML = `<h3 id="drawer-title">Каталог товаров</h3>
    <div class="sub">${list.length} в справочнике · удалить можно товар без операций</div>
    <button class="btn primary" type="button" id="cat-new" style="width:100%;justify-content:center;margin-bottom:14px">+ Новый товар</button>
    <div class="cat">${list.map((p) => {
      const used = p.purchases + p.sales;
      return `<div class="cat-r">
        <div><div class="st-n">${esc(p.name)}</div><div class="st-s">${esc(p.sku)} · ${ids(p)}</div>
          <div class="st-s">остаток ${qtyF(p.stock_qty)} · поступлений ${p.purchases} · продаж ${nf.format(p.sales)}</div></div>
        <div class="cat-a"><button class="btn icon" type="button" data-edit="${p.id}" title="Изменить" aria-label="Изменить ${esc(p.name)}">✎</button>
          <button class="btn icon" type="button" data-pdel="${p.id}" ${used ? `disabled title="Есть операции — удалить нельзя"` : `title="Удалить"`} aria-label="Удалить ${esc(p.name)}">✕</button></div>
      </div>`;
    }).join("")}</div>`;
  $("#cat-new").onclick = () => openProductForm(null, openCatalog, openCatalog);
  $$("[data-edit]").forEach((b) => (b.onclick = () => openProductForm(list.find((p) => p.id === +b.dataset.edit), openCatalog, openCatalog)));
  $$("[data-pdel]").forEach((b) => (b.onclick = async () => {
    const p = list.find((x) => x.id === +b.dataset.pdel);
    if (!confirm(`Удалить товар «${p.name}» из справочника?`)) return;
    try { await api(`/api/products/${p.id}`, { method: "DELETE" }); toast(`Товар «${p.name}» удалён`); await loadMeta(); openCatalog(); }
    catch (err) { toast(err.message, true); }
  }));
}

function openProductForm(product = null, onCancel = closeDrawer, onDone = null) {
  const v = (k) => (product && product[k] ? esc(product[k]) : "");
  openDrawer(`<h3 id="drawer-title">${product ? "Изменить товар" : "Новый товар"}</h3>
    <div class="sub">${product
      ? "Операции останутся за товаром. Новые карточки площадок применятся к следующим загрузкам из API"
      : "Карточки на площадках нужны, чтобы операции из API сопоставлялись с товаром. Их можно не заполнять, если товара там нет"}</div>
    <form class="form" id="pf">
      <label for="p-name" class="full">Название<input id="p-name" name="name" required maxlength="200" placeholder="Например, Термос 1 л" value="${v("name")}"></label>
      <label for="p-sku" class="full">Артикул продавца<input id="p-sku" name="sku" required maxlength="64" placeholder="TH-1000" autocomplete="off" value="${v("sku")}"></label>
      <div class="sec">Карточки на площадках</div>
      <label for="p-oz">SKU Ozon<input id="p-oz" name="ozon_sku" inputmode="numeric" pattern="\\d{1,20}" placeholder="1460003001" value="${v("ozon_sku")}"></label>
      <label for="p-wb">nmID Wildberries<input id="p-wb" name="wb_nm_id" inputmode="numeric" pattern="\\d{1,20}" placeholder="150190001" value="${v("wb_nm_id")}"></label>
      <button class="btn full" type="button" id="pf-cancel">Отмена</button>
      <button class="btn primary full" type="submit">${product ? "Сохранить" : "Добавить товар"}</button>
    </form>`);
  $("#p-name").focus();
  $("#pf-cancel").onclick = () => onCancel();
  $("#pf").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    for (const k of Object.keys(fd)) { fd[k] = fd[k].trim(); if (fd[k] === "") delete fd[k]; }
    try {
      const { id } = await api(product ? `/api/products/${product.id}` : "/api/products",
        { method: product ? "PUT" : "POST", body: JSON.stringify(fd) });
      toast(product ? `Товар «${fd.name}» сохранён` : `Товар «${fd.name}» добавлен`);
      if (product) await refreshAll(); else await loadMeta();   // название могло поменяться во всех блоках
      if (onDone) onDone(id);
      else { state.tab = "purchases"; $$("#tabs button").forEach((x) => x.classList.toggle("on", x.dataset.tab === "purchases")); renderOps(); openForm(id); }
    } catch (err) { toast(err.message, true); }
  };
}

// ---------- импорт из API площадок (имитация) ----------
const MOCK = { ozon: "POST /v3/finance/transaction/list", wb: "GET /api/v5/supplier/reportDetailByPeriod" };
const MOCK_URL = { ozon: "/mock/ozon/v3/finance/transaction/list", wb: "/mock/wb/api/v5/supplier/reportDetailByPeriod" };

function importReport(mp, r) {
  const li = (x) => `<li><code>${esc(x.id)}</code> — ${esc(x.reason)}</li>`;
  return `<div class="imp-rep"><div class="op-h"><span>${MP[mp]} · ${MOCK[mp]}</span><span class="muted">записей: ${r.received}</span></div>
    <div class="sum"><div><span>Добавлено</span><b>${r.added}</b></div><div><span>Обновлено</span><b>${r.updated}</b></div>
      <div><span>Без изменений</span><b>${r.unchanged}</b></div></div>
    <div class="muted">Сырые ответы: новых ${r.raw_new}, изменённых ${r.raw_changed}${!r.raw_new && !r.raw_changed ? " — повтор, ничего не задвоено" : ""}</div>
    ${r.skipped.length ? `<h4>Пропущено (${r.skipped.length})</h4><ul>${r.skipped.map(li).join("")}</ul>` : ""}
    ${r.errors.length ? `<h4>Требует внимания (${r.errors.length})</h4><ul class="err">${r.errors.map(li).join("")}</ul>` : ""}</div>`;
}

function openImport() {
  openDrawer(`<h3 id="drawer-title">Загрузка из API площадок</h3>
    <div class="sub">Имитация: вместо запроса к кабинету продавца читается сохранённый ответ в формате площадки</div>
    <ol class="steps">
      <li>Ответ API целиком сохраняется в <code>raw_events</code> (с хешем содержимого)</li>
      <li>Коннектор переводит его в продажи и расходы, сопоставляя SKU Ozon и nmID WB с товарами</li>
      <li>Запись идёт по ключу «площадка + id операции» — повторная загрузка ничего не задваивает</li>
      <li>FIFO и показатели пересчитываются в той же транзакции</li>
    </ol>
    <div class="steps">Исходные ответы: <a href="${MOCK_URL.ozon}" target="_blank" rel="noopener">Ozon</a> · <a href="${MOCK_URL.wb}" target="_blank" rel="noopener">Wildberries</a></div>
    <div class="imp"><button class="btn primary" type="button" data-imp="ozon">Загрузить Ozon</button>
      <button class="btn primary" type="button" data-imp="wb">Загрузить Wildberries</button></div>
    <div id="imp-out"></div>`);
  $$("[data-imp]").forEach((b) => (b.onclick = async () => {
    const mp = b.dataset.imp;
    b.disabled = true;
    try {
      const r = await api(`/api/import/${mp}`, { method: "POST" });
      $("#imp-out").insertAdjacentHTML("afterbegin", importReport(mp, r));
      toast(r.added || r.updated ? `${MP[mp]}: добавлено ${r.added}, обновлено ${r.updated}` : `${MP[mp]}: новых операций нет`);
      await refreshAll();
    } catch (err) { toast(err.message, true); } finally { b.disabled = false; }
  }));
}

// ---------- действия ----------
async function remove(path, okMsg) {
  try { await api(path, { method: "DELETE" }); toast(okMsg); await refreshAll(); } catch (e) { toast(e.message, true); }
}

async function refreshAll(defaultPreset = false) {
  await loadMeta();
  if (defaultPreset || !state.preset) setPreset(state.meta.dataset === "demo" ? "q" : "7");
  else setPreset(state.preset);
  await load();
}

async function switchDataset(ds) {
  $$("#dataset button").forEach((b) => (b.disabled = true));
  try {
    await api(`/api/reset?dataset=${ds}`, { method: "POST" });
    toast(ds === "demo" ? "Демо-набор: 24 товара, с 01.07" : "Данные тестового задания");
    await refreshAll(true);
  } finally { $$("#dataset button").forEach((b) => (b.disabled = false)); }
}

$$("#presets button").forEach((b) => (b.onclick = () => { setPreset(b.dataset.preset); load(); }));
["#dfrom", "#dto"].forEach((id) => ($(id).onchange = () => {
  state.from = $("#dfrom").value; state.to = $("#dto").value; state.preset = null;
  $$("#presets button").forEach((b) => b.classList.remove("on"));
  if (state.from && state.to) load();
}));
$$("#group button").forEach((b) => (b.onclick = () => {
  state.group = b.dataset.g; state.pnlAll = false; $$("#group button").forEach((x) => x.classList.toggle("on", x === b)); renderPnl();
}));
$$("#tabs button").forEach((b) => (b.onclick = () => {
  state.tab = b.dataset.tab; state.purchLimit = PAGE; $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b)); renderOps();
}));
$$("#dataset button").forEach((b) => (b.onclick = () => switchDataset(b.dataset.ds)));
$("#add").onclick = openForm;
$("#import").onclick = openImport;
$("#add-product").onclick = openCatalog;
$("#reset").onclick = async () => { await api("/api/reset", { method: "POST" }); toast("Данные пересозданы"); await refreshAll(true); };
$("#drawer-x").onclick = closeDrawer;
$("#drawer").onclick = (e) => { if (e.target.id === "drawer") closeDrawer(); };
document.addEventListener("keydown", (e) => e.key === "Escape" && closeDrawer());

refreshAll(true);  // по умолчанию: «Задание» — 7 дней (01–07.12), «Демо» — текущий квартал
}
