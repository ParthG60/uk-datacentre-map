const PAL = { blue: '#4C6A9C', coral: '#E56E5A', teal: '#0F766E', amber: '#E09F3E', plum: '#7B6D8D', grey: '#9CA3AF' };
const LIVE = 'Live / Operational (>= 5 MW)';
const LIFE_COLOR = {
  'Early / Pre-app': PAL.amber, 'In Planning / Appeal': PAL.blue, 'Approved (not built)': PAL.plum,
  'Under Construction': PAL.coral, 'Refused / Withdrawn': PAL.grey,
};
// stacked-bar buckets: [lifecycle value, short label, colour]
const LIFE_BUCKETS = [
  ['Early / Pre-app', 'Early', PAL.amber], ['In Planning / Appeal', 'Planning', PAL.blue],
  ['Approved (not built)', 'Approved', PAL.plum], ['Under Construction', 'Building', PAL.coral],
  ['Refused / Withdrawn', 'Refused', PAL.grey],
];
const OPP_OPTS = [['all', 'All Pipeline'], ['Stated issues', 'Stated issues'],
  ['Contested (reasons unstated)', 'Contested (reasons unstated)'], ['No opposition recorded', 'No opposition recorded']];
const LIFE_OPTS = [['all', 'All Pipeline'], ['Early / Pre-app', 'Early / Pre-app'], ['In Planning / Appeal', 'In Planning / Appeal'],
  ['Approved (not built)', 'Approved (not built)'], ['Under Construction', 'Under Construction'], [LIVE, LIVE],
  ['Refused / Withdrawn', 'Refused / Withdrawn']];
const SCALE_OPTS = [['all', 'All'], ['Hyperscale (>=100 MW)', 'Hyperscale (>=100 MW)'], ['Large (20-99 MW)', 'Large (20-99 MW)'],
  ['Mid (5-19 MW)', 'Mid (5-19 MW)'], ['Sub-5 MW urban infill', 'Sub-5 MW urban infill'], ['Undisclosed', 'Undisclosed']];
const SHORT = {
  green_belt_countryside: 'Green Belt', ecology_wildlife: 'Ecology', flood_risk: 'Flood',
  water_scarcity: 'Water', grid_energy_bills: 'Grid', air_fossil_pollution: 'Air / diesel',
  noise: 'Noise', housing_displacement: 'Housing', low_local_benefit: 'Local benefit',
};
const STYLES = {
  light: 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json',
  dark: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
};
let THEME = 'light';
let INIT_BOUNDS = null, onStyleLoad = null;
function readTheme() { try { return localStorage.getItem('dc-theme') === 'dark' ? 'dark' : 'light'; } catch (e) { return 'light'; } }
function paintTheme() {
  const root = typeof document !== 'undefined' && document.documentElement;
  if (root && THEME === 'dark') root.setAttribute('data-theme', 'dark');
  else if (root) root.removeAttribute('data-theme');
  $('theme-toggle').textContent = THEME === 'dark' ? '☀' : '☾';
}
function setTheme(t) {
  THEME = t;
  paintTheme();
  try { localStorage.setItem('dc-theme', t); } catch (e) {}
  if (map) {
    if (onStyleLoad) map.off('style.load', onStyleLoad);
    onStyleLoad = () => { onStyleLoad = null; addMapLayers(); refresh(); };
    map.once('style.load', onStyleLoad);
    map.setStyle(STYLES[t], { diff: false });
  }
}
const DEFAULT = { opp: 'all', life: 'all', scale: 'all', issue: 'all', country: 'all', outcome: 'all', clusters: false };
const OVERTURN = 'Resolved: Ministerial Override';
const REGULATOR = { England: 'EA (MCPD/IED)', Scotland: 'SEPA', Wales: 'NRW', 'Northern Ireland': 'NIEA' };
const BACKUP_NOTE = 'Not disclosed in PeeringDB/VOA. Permit regulator by country: England EA (MCPD/IED), Scotland SEPA, Wales NRW, Northern Ireland NIEA.';
const NOISE_NOTE = 'Controlled via local planning conditions (24/7 cooling & generator testing)';
// 1-click story presets; cfg lists the filter values a preset sets, everything else stays at default
const PRESETS = [
  { id: 'all', label: () => `All Pipeline (${sites.length})`, cfg: {} },
  { id: 'stated', label: () => 'Where Locals Object', cfg: { opp: 'Stated issues' } },
  { id: 'overturned', label: () => `Overturned by Ministers (${sites.filter(s => s.outcome_group === OVERTURN).length})`, cfg: { outcome: OVERTURN } },
  { id: 'live', label: () => 'Live Facilities (≥5 MW)', cfg: { life: LIVE } },
];

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const div = (a, b) => (b ? a / b : null);
const pct = x => (x == null ? '–' : `${Math.round(x * 100)}%`);
const fmtN = v => (v == null ? 'n/a' : Math.round(v).toLocaleString('en-GB'));
const fmtMW = v => (v == null ? 'n/a' : `${fmtN(v)} MW`);
const fmtGBPm = v => (v == null ? 'n/a' : `£${(v / 1e6).toFixed(1)}m`);
const mwOf = s => s.disclosed_mw ?? s.implied_mw;
const isImplied = s => s.disclosed_mw == null && s.implied_mw != null;
const dateVal = d => { const t = Date.parse(d); return isNaN(t) ? 0 : t; };
const safeUrl = u => (/^https?:\/\//.test(u || '') ? esc(u) : '#');
const radius = mw => (mw == null ? 2.5 : Math.max(2.5, Math.min(14, 0.45 * Math.sqrt(mw))));
const tierOf = mw => (mw == null ? 'Undisclosed' : mw >= 100 ? 'Hyperscale (>=100 MW)' : mw >= 20 ? 'Large (20-99 MW)' : mw >= 5 ? 'Mid (5-19 MW)' : 'Sub-5 MW urban infill');
const sourceLabel = q => {
  const p = String(q || '').split(':')[0];
  return { Strong: 'Official documents', Medium: 'Official status; size from developer/press', Weak: 'Developer/press claims only' }[p] || 'Source quality unknown';
};

let DATA, sites, siteById, opsById, campsBySite, tlBySite, ISSUES, map;
const state = { ...DEFAULT };
const isLive = () => state.life === LIVE;

// pipeline set: lifecycle filter is ignored in Live mode, so the pipeline shows as ghost context
// noIssue: issue-frequency bars ignore the issue filter so the distribution stays comparable
function pipeSet(noIssue = false) {
  return sites.filter(s =>
    (state.opp === 'all' || s.opposition_status === state.opp) &&
    (isLive() || state.life === 'all' || s.lifecycle === state.life) &&
    (state.scale === 'all' || s.scale_tier === state.scale) &&
    (noIssue || state.issue === 'all' || s.issues.includes(state.issue)) &&
    (state.outcome === 'all' || s.outcome_group === state.outcome) &&
    (state.country === 'all' || s.country === state.country));
}

function renderPresets() {
  const cur = PRESETS.find(p => ['opp', 'life', 'outcome'].every(k => state[k] === (p.cfg[k] ?? 'all'))
    && ['scale', 'issue', 'country'].every(k => state[k] === 'all'));
  $('presets').innerHTML = PRESETS.map(p => `<button type="button" class="preset${cur === p ? ' active' : ''}" data-preset="${p.id}">${esc(p.label())}</button>`).join('');
}

// active non-default filters as removable chips; badge count on the Filters button
function activeChips() {
  const out = [];
  if (state.country !== 'all') out.push(['country', `Country: ${state.country}`]);
  if (state.opp !== 'all') out.push(['opp', `Opposition: ${state.opp}`]);
  if (state.life !== 'all') out.push(['life', `Lifecycle: ${isLive() ? 'Live' : state.life}`]);
  if (state.scale !== 'all') out.push(['scale', `Scale: ${state.scale}`]);
  if (state.issue !== 'all') out.push(['issue', `Issue: ${(ISSUES.find(t => t.id === state.issue) || {}).label || state.issue}`]);
  if (state.outcome !== 'all') out.push(['outcome', `Outcome: ${state.outcome}`]);
  if (state.clusters) out.push(['clusters', 'Clusters']);
  return out;
}
function renderChips() {
  const chips = activeChips();
  $('filters-count').textContent = chips.length;
  $('filters-count').hidden = !chips.length;
  $('chips-bar').hidden = !chips.length;
  $('chips-bar').innerHTML = chips.map(([k, l]) => `<span class="achip">${esc(l)}<button type="button" data-clear="${esc(k)}" aria-label="Remove ${esc(l)}">×</button></span>`).join('');
}
const setOn = (el, on) => el.classList.toggle('on', on);
// viewport padding: asymmetric on desktop with the overview card open, symmetric otherwise
function viewPad() {
  const open = !$('layout').classList.contains('side-collapsed') && window.innerWidth > 900;
  return open ? { top: 82, right: 60, bottom: 92, left: 364 } : 40;
}
function setSide(open) { $('layout').classList.toggle('side-collapsed', !open); }
function togglePop(on) {
  $('filters-pop').hidden = !on;
  setOn($('filters-toggle'), on);
}

function syncSelects() {
  $('f-opp').value = state.opp;
  $('f-life').value = state.life;
  $('f-scale').value = state.scale;
  $('f-issue').value = state.issue;
  $('f-country').value = state.country;
  $('f-clusters').checked = state.clusters;
}

function opsSet() {
  return DATA.operational_sites.filter(o => o.mw_threshold_pass &&
    (state.country === 'all' || o.country === state.country) &&
    (state.scale === 'all' || tierOf(o.mw) === state.scale));
}

function issueStats(stated) {
  const n = stated.length;
  return ISSUES.map(t => {
    const k = stated.filter(s => s.issues.includes(t.id)).length;
    return { id: t.id, label: t.label, k, pct: n ? k / n : 0 };
  });
}

// P(col | row) over sites with >=1 issue; diagonal left blank
function cooc(list) {
  const base = list.filter(s => s.issues.length);
  const N = Object.fromEntries(ISSUES.map(r => [r.id, base.filter(s => s.issues.includes(r.id)).length]));
  const M = {};
  for (const r of ISSUES) {
    M[r.id] = {};
    for (const c of ISSUES) {
      if (r.id === c.id) continue;
      const both = base.filter(s => s.issues.includes(r.id) && s.issues.includes(c.id)).length;
      M[r.id][c.id] = N[r.id] ? both / N[r.id] : null;
    }
  }
  return { M, N };
}

function renderKpis(pipe, ops) {
  const stated = pipe.filter(s => s.opposition_status === 'Stated issues');
  const disc = pipe.reduce((a, s) => a + (s.disclosed_mw || 0), 0);
  const imp = pipe.filter(isImplied).reduce((a, s) => a + s.implied_mw, 0);
  const opsMW = ops.reduce((a, o) => a + (o.mw || 0), 0);
  const tile = (lbl, val, sub, life) => `<div class="kpi${life != null ? ' kpi-link' : ''}"${life != null ? ` data-life="${esc(life)}"` : ''}><div class="k-lbl">${lbl}</div><div class="k-val">${val}</div><div class="k-sub">${sub}</div></div>`;
  $('kpis').innerHTML = [
    tile('Pipeline schemes', fmtN(pipe.length), `of ${sites.length} in dataset`, 'all'),
    tile('Live facilities (≥5 MW / hub)', fmtN(ops.length), `${fmtMW(opsMW)} disclosed across ${ops.filter(o => o.mw != null).length} sites`, LIVE),
    tile('Stated opposition', `N=${fmtN(stated.length)}`, `of ${fmtN(pipe.length)} filtered schemes`),
    tile('Disclosed MW', fmtMW(disc), `+ ${fmtMW(imp)} footprint-implied (estimate)`),
  ].join('');
}

// Economic benefits: 2 money KPIs (2026 gross rates, change since 2022) + 5-year FY data centre rates bar chart (inline SVG)
function renderFiscal() {
  const ra = (DATA.council_rates_summary && DATA.council_rates_summary.rates_annual) || [];
  const r26 = ra.find(r => r.year === 2026) || {};
  const r22 = ra.find(r => r.year === 2022) || {};
  const chg = r22.gross_rates_gbp ? (r26.gross_rates_gbp / r22.gross_rates_gbp - 1) * 100 : null;
  const chgTxt = chg == null ? 'n/a' : `${chg >= 0 ? '+' : ''}${chg.toFixed(1)}%`;
  const SLATE = '#94a3b8';
  const maxT = Math.max(...ra.map(r => r.gross_rates_gbp), 1), base = 100, top = 22, bw = 46, gap = 18, x0 = 8;
  const bars = ra.map((r, i) => {
    const x = x0 + i * (bw + gap), cx = x + bw / 2;
    const hL = (r.local_baseline_gbp / maxT) * (base - top), hN = (r.national_share_gbp / maxT) * (base - top);
    const yL = base - hL, yN = yL - hN;
    return `<rect x="${x}" y="${yL}" width="${bw}" height="${hL}" fill="${PAL.blue}"/>
      <rect x="${x}" y="${yN}" width="${bw}" height="${hN}" fill="${SLATE}"/>
      <text x="${cx}" y="${yN - 5}" text-anchor="middle" class="svg-val">${fmtGBPm(r.gross_rates_gbp)}</text>
      <text x="${cx}" y="${base + 14}" text-anchor="middle" class="svg-lbl">${r.fy.slice(2)}</text>`;
  }).join('');
  $('fiscal').innerHTML = `<h2>Economic benefits</h2>
    <div class="kpi-row">
      <div class="kpi"><div class="k-lbl">National / central share (2026/27)</div><div class="k-val">${fmtGBPm(r26.national_share_gbp)}/yr</div><div class="k-sub">50% England central + 100% Wales NDR pool</div></div>
      <div class="kpi"><div class="k-lbl">Local share, pre-reset (2026/27)</div><div class="k-val">${fmtGBPm(r26.local_baseline_gbp)}/yr</div><div class="k-sub">50% England baseline; lower after NNDR resets</div></div>
    </div>
    <p class="muted fiscal-desc">${fmtGBPm(r26.gross_rates_gbp)}/yr gross across ${fmtN(r26.dc_properties)} E&amp;W data centres in ${fmtN(r26.councils)} councils.</p>
    <div class="fiscal-chart"><div class="fiscal-legend"><span><i style="background:${PAL.blue}"></i>Local baseline (pre-reset)</span><span><i style="background:${SLATE}"></i>Central / national share</span></div>
      <svg viewBox="0 0 ${x0 * 2 + ra.length * bw + (ra.length - 1) * gap} 124" role="img" aria-label="Data centre business rates split into local baseline and national share, 2022/23 to 2026/27">${bars}</svg></div>
    <p class="muted fiscal-note">England &amp; Wales annualised gross business rates (compiled VOA 2017/2023/2026 lists × annual multipliers; nominal £m/yr; ${chgTxt} since 22/23).</p>`;
}

// Lifecycle stacked bar: pipeline buckets + Live / Operational segment (shown when life filter is all or Live)
function renderLifecycle(pipe) {
  // operational sites carry no pipeline issue tags, so hide the live segment while an issue filter is active
  const liveN = ((state.life === 'all' || isLive()) && state.issue === 'all') ? opsSet().length : 0;
  const counts = [
    ...LIFE_BUCKETS.map(([k, l, c]) => ({ k, l, c, v: pipe.filter(s => s.lifecycle === k).length })),
    { k: LIVE, l: 'Live / Operational (≥5 MW / hub)', c: PAL.teal, v: liveN },
  ];
  const n = counts.reduce((a, b) => a + b.v, 0);
  $('life-bar').innerHTML = counts.map(b => `<span class="seg${state.life === b.k ? ' active' : ''}" data-life="${esc(b.k)}" style="width:${n ? (b.v / n) * 100 : 0}%;background:${b.c}" title="${esc(b.l)}: ${b.v}"></span>`).join('');
  $('life-legend').innerHTML = counts.map(b => `<li><i style="background:${b.c}"></i>${esc(b.l)} <b>${fmtN(b.v)}</b></li>`).join('');
}

// one-line plain-English definitions for the issue bars
const DEFS = {
  green_belt_countryside: 'Locals say the scheme builds on open countryside or Green Belt that should stay open, and that once built on it is lost for good. The reality check counts only schemes on designated Green Belt or reclassified grey belt. Tylers Way in Hertsmere sits on land reclassified as grey belt, while the Bedmond Road campus at Abbots Langley is partly Green Belt, so the same objection turns on the boundary line.',
  ecology_wildlife: 'Objectors say clearing land will damage habitats, protected species or nearby nature sites that cannot be replaced. The reality check looks for an ecology assessment or a designated site nearby, and most schemes state no ecology figure at all. Quest Park at Stewartby in Bedfordshire is tagged for ecology alongside air, so the claim rests on the survey on file.',
  flood_risk: 'Residents argue the site or its paved surfaces will make flooding worse, on the land and downstream. The reality check reads statutory consultee responses rather than residents\' letters, so a formal objection counts as evidence. At Auchtertool in Fife, SEPA lodged a holding objection on flood risk on 16 July 2026, and Scottish Ministers then directed that an EIA is required.',
  water_scarcity: 'Objectors say cooling demand will drain water in areas already short of it. The reality check tests this against EA water stress ratings for England, using only schemes with a mapped supplier. Thames Valley Park in Reading cites water alongside ecology and noise, which is the kind of claim the supplier rating can test.',
  grid_energy_bills: 'Locals claim a large connection will strain the local grid, push up bills, or delay homes waiting for capacity. The reality check uses stated IT load and connection status, but many sources give no connection figure, so the claim often stays untested. Valore\'s Sequence Park at Iver cites grid strain alongside flood and air, and the local DNO controls the connection question.',
  air_fossil_pollution: 'Residents say diesel backup generators and any gas plant will worsen local air quality and health, especially near homes or schools. The reality check counts the generators and checks whether planning conditions limit testing hours or require abatement. North Weald Airfield in Essex, the Google campus, is tagged for air alone, so the question is whether the generator testing regime is secured by condition.',
  noise: 'Nearby residents report a constant hum from cooling fans and plant that disturbs sleep, even when the site is quiet by day. The reality check looks for a noise assessment and a planning condition setting limits at the nearest homes, rather than relying on how loud the complaint sounds. Manor Farm West at Poyle in Slough is tagged for noise and air together.',
  housing_displacement: 'Objectors argue that land used for servers could have carried homes, and that the scheme takes away housing the area needs. The reality check looks at whether the site had housing consent or allocation before the data centre was proposed. The Truman Brewery scheme on Brick Lane in Tower Hamlets is a mixed-use redevelopment, which puts the trade-off between homes and servers on the table.',
  low_local_benefit: 'Critics say a data centre employs few people and gives little back to the town. In England, half of business rates is the local share, but it is subject to tariff and top-up, so local capture varies by council. In Scotland and Wales, rates go to a national pool with no local retention, so Lanarkshire sites return nothing locally by design. Cambois in Northumberland is tagged for it in England. The scale of jobs and investment is a separate question.',
};

// Issue frequency: denominator is strictly sites with Stated issues
function renderFreq(pipe) {
  const stated = pipe.filter(s => s.opposition_status === 'Stated issues');
  const X = pipe.filter(s => s.opposition_status === 'Contested (reasons unstated)').length;
  const Y = pipe.filter(s => s.opposition_status === 'No opposition recorded').length;
  $('freq-note').textContent = stated.length
    ? `Share of N=${stated.length} sites with stated opposition reasons; excludes ${X} unstated / ${Y} unopposed. Click a bar to filter the map.`
    : `No sites with stated opposition reasons in this filter; excludes ${X} unstated / ${Y} unopposed.`;
  $('freq').innerHTML = issueStats(stated).sort((a, b) => b.k - a.k).map(r => `
    <div class="bar-row${state.issue === r.id ? ' active' : ''}" data-issue="${esc(r.id)}" role="button" tabindex="0">
      <div class="bar-label">${esc(r.label)}</div>
      <div class="bar-line">
        <div class="bar-track"><span class="bar-fill" style="width:${(r.pct * 100).toFixed(1)}%"></span></div>
        <div class="bar-val">${pct(r.pct)} <small>(${r.k})</small></div>
      </div>
      ${state.issue === r.id ? `<p class="bar-def">${esc(DEFS[r.id] || '')}</p>` : ''}
    </div>`).join('');
}

function renderReality(pipe) {
  const checked = pipe.filter(s => !/^Unknown/.test(s.green_belt_status || ''));
  const gb = checked.filter(s => /^(Designated|Grey belt)/.test(s.green_belt_status || ''));
  const eng = pipe.filter(s => s.ea_water_stress && !/^(Not mapped|N\/A)/.test(s.ea_water_stress));
  const ser = eng.filter(s => s.ea_water_stress === 'Serious');
  $('reality').innerHTML = `
    <div class="reality-line"><div class="lbl">Green Belt</div>
      <span class="big">${pct(div(gb.length, checked.length))}</span> of ${fmtN(checked.length)} checked schemes sit on designated Green Belt or reclassified grey belt.</div>
    <div class="reality-line"><div class="lbl">Water stress</div>
      <span class="big">${pct(div(ser.length, eng.length))}</span> of ${fmtN(eng.length)} schemes with a mapped EA rating are in Serious water stress.</div>
    <div class="reality-line"><div class="lbl">Business rates rule</div>
      England: 50% local baseline before the NNDR tariff/top-up reset, so local capture depends on the council. Scotland and Wales: rates go to a national pool with no local retention.</div>`;
}

function renderMatrix(pipe) {
  const stated = pipe.filter(s => s.opposition_status === 'Stated issues');
  const { M, N } = cooc(stated);
  const head = ISSUES.map(c => `<th title="${esc(c.label)}">${esc(SHORT[c.id])}</th>`).join('');
  const rows = ISSUES.map(r => `<tr><th class="row" title="${esc(r.label)}">${esc(SHORT[r.id])} <small>(${N[r.id]})</small></th>${
    ISSUES.map(c => {
      if (r.id === c.id) return '<td class="diag"></td>';
      const v = M[r.id][c.id];
      if (v == null) return '<td class="na">–</td>';
      return `<td style="background:rgba(76,106,156,${(v * 0.85).toFixed(2)});color:${v > 0.5 ? '#fff' : 'var(--ink)'}">${pct(v)}</td>`;
    }).join('')}</tr>`).join('');
  $('cooc').innerHTML = `<thead><tr><th></th>${head}</tr></thead><tbody>${rows}</tbody>`;
}

function renderStatic() {
  $('bundles').innerHTML = (DATA.aggregate_stats.top_issue_bundles || []).slice(0, 6).map(b =>
    `<li><span>${b.labels.map(esc).join(' + ')}</span> <small>${b.schemes} schemes</small></li>`).join('');
  $('pet-list').innerHTML = DATA.national_petitions.map(p => `
    <li>
      <span class="pet-name">${esc(p.campaign_name)}</span>
      <span class="pet-meta"><span class="pet-sig">${fmtN(p.petition_signatures)} signatures</span>
      ${p.petition_url ? `<a href="${safeUrl(p.petition_url)}" target="_blank" rel="noopener">Petition ↗</a>` : '<span class="muted">no link</span>'}</span>
    </li>`).join('');
}

function renderLegend() {
  const zone = `<div><i class="zone"></i>Govt. AI Growth Zones</div>`;
  $('legend').innerHTML = isLive()
    ? `<div><i style="background:${PAL.teal}"></i>Operational facility (≥5 MW / hub)</div>
       <div><i class="ghost"></i>Pipeline ghost (all schemes passing other filters)</div>${zone}
       <div class="legend-size">${state.clusters ? 'Circle size = facility count per hub.' : 'Circle size = disclosed MW.'}</div>`
    : LIFE_BUCKETS.map(([k, l, c]) => `<div><i style="background:${c}"></i>${l}</div>`).join('') + zone +
      `<div class="legend-size">Size = MW</div>`;
}

function toGeo(list, fn) { return { type: 'FeatureCollection', features: list.filter(x => x.lat != null && x.lon != null).map(fn) }; }
const sitesGeo = list => toGeo(list, s => ({
  type: 'Feature', geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
  properties: { id: s.site_id, color: LIFE_COLOR[s.lifecycle] || PAL.blue, r: radius(mwOf(s)), implied: isImplied(s) },
}));
// sites sharing a rounded (lat, lon) get a deterministic golden-angle spiral offset so every pin stays visible/clickable
const opsGeo = list => {
  const seen = {};
  return toGeo(list, o => {
    const k = `${o.lat.toFixed(3)},${o.lon.toFixed(3)}`;
    const idx = seen[k] || 0; seen[k] = idx + 1;
    const a = idx * 2.399963, r = 0.0022 * Math.sqrt(idx);
    return {
      type: 'Feature', geometry: { type: 'Point', coordinates: [o.lon + r * Math.cos(a), o.lat + r * Math.sin(a)] },
      properties: { id: o.id, r: o.mw == null ? 3.5 : Math.max(5, Math.min(20, 1.2 * Math.sqrt(o.mw))) },
    };
  });
};
const clustersGeo = () => toGeo(DATA.operational_clusters, c => ({
  type: 'Feature', geometry: { type: 'Point', coordinates: [c.lon, c.lat] },
  properties: { hub: c.hub, n: c.facility_count, ge5: c.facility_count_ge5mw, dn: c.disclosed_mw_facilities, mw: c.disclosed_mw_total, r: Math.min(26, 6 + 3 * Math.sqrt(c.facility_count)) },
}));

// label points at each AI Growth Zone's mean vertex (simple centroid)
const AIGZ_LABEL = { 'culham-oxfordshire': 'Culham AIGZ', 'north-east-england': 'North East AIGZ', 'north-wales': 'North Wales AIGZ', 'south-wales': 'South Wales AIGZ', 'scotland-lanarkshire': 'Lanarkshire AIGZ' };
function aigzLabelGeo() {
  return { type: 'FeatureCollection', features: DATA.aigz_zones.features.map(f => ({
    type: 'Feature', geometry: { type: 'Point', coordinates: [f.properties.label_lon, f.properties.label_lat] },
    properties: { label: AIGZ_LABEL[f.properties.id] || f.properties.name } })) };
}

function setVis(layer, on) { if (map.getLayer(layer)) map.setLayoutProperty(layer, 'visibility', on ? 'visible' : 'none'); }

function refresh() {
  const live = isLive();
  $('clusters-wrap').hidden = !live;
  setOn($('mode-pipe'), !live);
  setOn($('mode-live'), live);
  const pipe = pipeSet();
  const ops = opsSet();
  $('count').textContent = live ? `${ops.length} live facilities · ${pipe.length} pipeline ghosts` : `${pipe.length} of ${sites.length} schemes`;
  renderKpis(pipe, ops);
  renderFiscal();
  renderPresets();
  renderChips();
  renderLifecycle(pipe);
  renderFreq(pipeSet(true));
  renderReality(pipe);
  renderMatrix(pipe);
  renderLegend();
  if (!map || !map.getSource('sites')) return;
  map.getSource('sites').setData(sitesGeo(pipe));
  map.getSource('ops').setData(opsGeo(ops));
  map.getSource('clusters').setData(clustersGeo());
  map.setPaintProperty('sites', 'circle-opacity', live ? 0.14 : ['case', ['get', 'implied'], 0.45, 0.72]);
  map.setPaintProperty('sites', 'circle-stroke-width', live ? 0 : ['case', ['get', 'implied'], 1, 0.5]);
  setVis('ops', live && !state.clusters);
  setVis('clusters', live && state.clusters);
}

function initFilters() {
  ISSUES = DATA.taxonomy.filter(t => t.id !== 'housing_subtag');
  const fill = (id, opts) => { $(id).innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join(''); };
  fill('f-opp', OPP_OPTS);
  fill('f-life', LIFE_OPTS);
  fill('f-scale', SCALE_OPTS);
  fill('f-issue', [['all', 'All issues'], ...ISSUES.map(t => [t.id, t.label])]);
  const countries = [...new Set(sites.map(s => s.country))].sort();
  fill('f-country', [['all', 'All countries'], ...countries.map(c => [c, c])]);

  const bind = (id, key, isCheck) => $(id).addEventListener('change', e => {
    state[key] = isCheck ? e.target.checked : e.target.value;
    refresh();
  });
  bind('f-opp', 'opp');
  const setLife = v => {
    state.life = v;
    if (isLive()) { state.issue = 'all'; $('f-issue').value = 'all'; }
    if (!isLive()) { state.clusters = false; $('f-clusters').checked = false; }
    $('f-life').value = v;
    refresh();
  };
  $('f-life').addEventListener('change', e => setLife(e.target.value));
  $('kpis').addEventListener('click', e => {
    const t = e.target.closest('.kpi-link');
    if (t) setLife(t.dataset.life);
  });
  $('life-bar').addEventListener('click', e => {
    const seg = e.target.closest('.seg');
    if (seg) setLife(state.life === seg.dataset.life ? 'all' : seg.dataset.life);
  });
  bind('f-scale', 'scale');
  // issue selection leaves the Live (>=5 MW) view, since issues are only raised by pipeline sites
  const leaveLiveForIssue = () => {
    if (!isLive()) return;
    state.life = 'all';
    state.clusters = false;
    $('f-life').value = 'all';
    $('f-clusters').checked = false;
  };
  $('f-issue').addEventListener('change', e => {
    leaveLiveForIssue();
    state.issue = e.target.value;
    refresh();
  });
  $('freq').addEventListener('click', e => {
    const row = e.target.closest('.bar-row');
    if (!row) return;
    leaveLiveForIssue();
    state.issue = state.issue === row.dataset.issue ? 'all' : row.dataset.issue;
    $('f-issue').value = state.issue;
    refresh();
  });
  bind('f-country', 'country');
  bind('f-clusters', 'clusters', true);
  // top-bar Pipeline / Live segment drives the lifecycle select, so both share one code path
  const setLifeVia = v => { $('f-life').value = v; $('f-life').dispatchEvent(new Event('change')); };
  $('mode-pipe').addEventListener('click', () => setLifeVia('all'));
  $('mode-live').addEventListener('click', () => setLifeVia(LIVE));
  // removable chips: clear one filter
  $('chips-bar').addEventListener('click', e => {
    const b = e.target.closest('[data-clear]');
    if (!b) return;
    const k = b.dataset.clear;
    if (k === 'life') return setLifeVia('all');
    state[k] = DEFAULT[k];
    syncSelects();
    refresh();
  });
  $('f-reset').addEventListener('click', () => {
    Object.assign(state, DEFAULT);
    syncSelects();
    refresh();
  });
  $('presets').addEventListener('click', e => {
    const btn = e.target.closest('.preset');
    if (!btn) return;
    const p = PRESETS.find(x => x.id === btn.dataset.preset);
    Object.assign(state, DEFAULT, p.cfg);
    syncSelects();
    refresh();
  });
  document.querySelectorAll('.tab').forEach(btn => btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b === btn));
    $('tab-summary').hidden = btn.dataset.tab !== 'summary';
    $('tab-matrix').hidden = btn.dataset.tab !== 'matrix';
  }));
}

function linksBar(pairs) {
  const items = pairs.filter(([, u]) => u);
  if (!items.length) return '';
  return `<nav class="links">${items.map(([label, url, cls]) =>
    `<a class="pill ${cls || ''}" href="${safeUrl(url)}" target="_blank" rel="noopener">${esc(label)} ↗</a>`).join('')}</nav>`;
}

function badges(s) {
  const b = [`<span class="badge" style="background:${LIFE_COLOR[s.lifecycle] || PAL.blue}">${esc(s.lifecycle)}</span>`,
    `<span class="badge ghost">${esc(s.scale_tier)}</span>`];
  if (s.ai_growth_zone_confirmed) b.push(`<span class="badge confirmed" title="Inside a GOV.UK-confirmed AI Growth Zone">AI Growth Zone (confirmed)</span>`);
  else if (s.ai_growth_zone_claimed) b.push(`<span class="badge claimed" title="${esc(s.ai_growth_zone_basis)}">AI Growth Zone (claimed)</span>`);
  if (s.fast_track && s.fast_track !== 'None') b.push(`<span class="badge ghost" title="Planning fast-track route">Fast-track: ${esc(s.fast_track)}</span>`);
  if (s.housing_subtag && !['n/a', 'None'].includes(s.housing_subtag)) b.push(`<span class="badge ghost">Housing: ${esc(s.housing_subtag)}</span>`);
  b.push(`<span class="badge ghost">${esc(sourceLabel(s.source_quality))}</span>`);
  return b.join(' ');
}

// on-site "What's happening" card built from the scheme's own fields
function summaryCard(s) {
  const mw = mwOf(s);
  const raw = [s.public_objections, (s.claims_opposition || [])[0], (s.campaigns_list || [])[0]].find(x => x && String(x).trim());
  const snip = raw ? String(raw).trim() : '';
  const short = snip.length > 220 ? `${snip.slice(0, 217).trimEnd()}…` : snip;
  return `<div class="summary-card">
    <div class="lbl">What's happening</div>
    <p><b>${esc(s.stage || 'Stage not stated')}</b>${s.status ? ` · ${esc(s.status)}` : ''}. Applicant: ${esc(s.applicant || 'not stated')}.
    Capacity: ${mw != null ? `${fmtMW(mw)}${isImplied(s) ? ' (footprint estimate)' : ''}` : 'not disclosed'}.</p>
    <p class="sm"><b>Proposed benefits:</b> ${esc(benefitLine(s))}.</p>
    <p class="sm">${esc(s.opposition_status)} · ${s.public_objection_count ?? 0} recorded objections${s.issues.length ? ` · raised: ${s.issues.map(i => esc(SHORT[i] || i)).join(', ')}` : ''}.</p>
    ${short ? `<blockquote>${esc(short)}</blockquote>` : '<p class="sm">No public opposition text recorded for this scheme.</p>'}
  </div>`;
}

function setDrawer(on) {
  $('drawer').classList.toggle('open', on);
  $('drawer-scrim').classList.toggle('show', on);
}

function openDrawer(id) {
  const s = siteById[id];
  const camps = campsBySite[id] || [];
  const tl = tlBySite[id] || [];
  const primary = Object.values(s.sources || {}).find(u => /^https?:/.test(u)) || tl.flatMap(e => e.source_urls || []).find(u => /^https?:/.test(u));
  const dcw = `https://datacentrewatch.uk/scheme/${encodeURIComponent(s.site_id)}/`;
  const mw = s.disclosed_mw != null
    ? `${fmtMW(s.disclosed_mw)} <small class="muted">(${esc(s.disclosed_mw_source || 'disclosed')})</small>`
    : (s.implied_mw != null ? `<span class="flag">${fmtMW(s.implied_mw)} estimate</span> <small class="muted">(${esc(s.mw_basis)})</small>` : 'n/a');
  const petition = camps.find(c => c.petition_url);
  const campHtml = camps.map(c =>
    `<li>${esc(c.campaign_name)} · ${fmtN(Number(c.petition_signatures))}${c.petition_url ? ` · <a href="${safeUrl(c.petition_url)}" target="_blank" rel="noopener">Petition ↗</a>` : ''}</li>`).join('');
  const tlHtml = tl.map(e => `
    <li>
      <time>${esc(e.date)}${e.is_objection ? ' · objection' : ''}</time>
      <p>${esc(e.text)}</p>
      ${(e.source_urls || []).map(u => `<a href="${safeUrl(u)}" target="_blank" rel="noopener">[Source ↗]</a>`).join(' ')}
    </li>`).join('');

  $('d-body').innerHTML = `
    <h2 class="d-title">${esc(s.site_name)}</h2>
    <p class="muted">${esc(s.where)} · ${esc(s.country)}</p>
    <div class="badges">${badges(s)}</div>
    ${summaryCard(s)}

    <dl class="kv">
      <dt>Applicant</dt><dd>${esc(s.applicant)}</dd>
      <dt>Stage</dt><dd>${esc(s.stage)} · ${esc(s.status)}</dd>
      <dt>Decision</dt><dd>${esc(s.decision_body)}${s.council_decision ? ' · ' + esc(s.council_decision) : ''}</dd>
      <dt>Capacity</dt><dd>${mw}</dd>
      <dt>Size</dt><dd>${esc(s.size_text)}</dd>
      <dt>Opposition</dt><dd>${esc(s.opposition_status)} · ${s.public_objection_count ?? 'n/a'} objections${s.public_objections ? '<br><small class="muted">' + esc(s.public_objections) + '</small>' : ''}</dd>
      <dt>Issues</dt><dd>${s.issues.length ? s.issues.map(i => esc(SHORT[i] || i)).join(', ') : 'None cited'}</dd>
    </dl>

    <h3>Reality checks</h3>
    <div class="grid2">
      <div class="cell"><div class="lbl">Green Belt</div>
        <div class="val">${esc(s.green_belt_status)}</div>
        <div class="sm">Verified: ${s.green_belt_verified ? 'yes' : 'no'} · Previous use: ${esc(s.previous_use || 'not stated')}</div></div>
      <div class="cell"><div class="lbl">Water</div>
        <div class="val">${esc(s.water_company)}</div>
        <div class="sm">EA water stress: ${esc(s.ea_water_stress)} · Cooling: ${esc(s.cooling_water || 'not stated')}</div></div>
      <div class="cell"><div class="lbl">Grid</div>
        <div class="val">${esc(s.dno_operator)}</div>
        <div class="sm">The local DNO controls the substation connection, so local grid strain is a connection question, not a wholesale price one.</div></div>
      <div class="cell"><div class="lbl">Jobs and rates</div>
        <div class="val">${esc(s.developer_claimed_jobs)}</div>
        <div class="sm">Rates: ${esc(s.business_rates_framework)}</div></div>
    </div>

    ${campHtml ? `<h3>Petitions</h3><ul class="plain">${campHtml}</ul>` : ''}

    <h3>Timeline</h3>
    <ol class="stepper">${tlHtml || '<li><p class="muted">No dated events.</p></li>'}</ol>

    <nav class="refs">Sources: ${[['DCW record', dcw], ['Primary source', primary], ['Petition', petition && petition.petition_url]]
      .filter(([, u]) => u).map(([l, u]) => `<a href="${safeUrl(u)}" target="_blank" rel="noopener">${esc(l)} ↗</a>`).join(' · ')}</nav>
  `;
  setDrawer(true);
}

// empty-state card shown before any pin is clicked
function welcomeHtml() {
  const rows = LIFE_BUCKETS.map(([, l, c]) => `<div class="w-row"><i class="w-sw" style="background:${c}"></i><span>${esc(l)}</span></div>`).join('')
    + `<div class="w-row"><i class="w-sw" style="background:${PAL.teal}"></i><span>Live / operational facility (≥5 MW or hub)</span></div>`;
  return `<div class="welcome">
    <h2 class="d-title">Click any pin on the map</h2>
    <p class="lead muted">Each pin is a data-centre scheme or live facility. Here is what the map encodes.</p>
    <div class="w-row"><span style="font-weight:700;min-width:58px">Colour</span><span>Project stage (planning to construction), or teal for live facilities.</span></div>
    <div class="w-row"><span style="font-weight:700;min-width:58px">Size</span><span>Disclosed capacity in MW. Grey ring = footprint-implied estimate, not a disclosed figure.</span></div>
    <div class="w-row"><span style="font-weight:700;min-width:58px">Zones</span><span>Shaded areas are Govt. AI Growth Zones.</span></div>
    <div class="w-row"><span style="font-weight:700;min-width:58px">Click</span><span>A pin opens the scheme's objections, reality checks and timeline. A teal cluster opens its facilities in that hub.</span></div>
    <h3>Stage key</h3>
    ${rows}
    <div class="w-row"><i class="w-sw zone"></i><span>Govt. AI Growth Zones</span></div>
  </div>`;
}

// physical footprint rows shared by facility and cluster drawers
function footprintRows(clusterN, countries = []) {
  const cl = clusterN != null
    ? `Cluster of ${fmtN(clusterN)} facilities. Cumulative emissions and noise are not modelled here; each site sits under its own permits and planning conditions.`
    : null;
  const reg = countries.length ? countries.map(c => `${c}: ${REGULATOR[c] || 'not verified'}`).join(' · ') : BACKUP_NOTE;
  return `<div class="phys-row"><b>Backup / emissions</b>${reg}</div>
    <div class="phys-row"><b>Noise / proximity</b>${cl || NOISE_NOTE}</div>`;
}

function openCluster(hub) {
  const c = DATA.operational_clusters.find(x => x.hub === hub);
  const ops = DATA.operational_sites.filter(o => o.hub === hub);
  if (!c) return;
  const operators = Array.isArray(c.operators) ? c.operators.join(', ') : (c.operators || 'not stated');
  $('d-body').innerHTML = `
    <h2 class="d-title">${esc(hub)} cluster</h2>
    <p class="muted">${fmtN(c.facility_count)} facilities · ${fmtN(c.facility_count_ge5mw)} at ≥5 MW</p>
    <div class="badges"><span class="badge" style="background:${PAL.teal}">Live / Operational hub</span></div>
    <dl class="kv">
      <dt>Operators</dt><dd>${esc(operators)}</dd>
      <dt>Disclosed MW</dt><dd>${fmtMW(c.disclosed_mw_total)} <small class="muted">(${fmtN(c.disclosed_mw_facilities)} facilities with MW)</small></dd>
      <dt>VOA Rateable Value</dt><dd>${c.voa_rv_gbp != null ? `${fmtGBPm(c.voa_rv_gbp)} <small class="muted">(gross rates ${fmtGBPm(c.voa_gross_rates_gbp)}; ${fmtN(c.voa_matched_facilities)} facilities matched)</small>` : 'no VOA match'}</dd>
    </dl>
    <h3>Facilities</h3>
    <ol class="plain">${ops.map(o => `<li><b>${esc(o.name)}</b> · ${o.mw != null ? fmtMW(o.mw) : 'MW not disclosed'}</li>`).join('')}</ol>
    <h3>Physical footprint</h3>
    <div class="cell fiscal phys"><div class="lbl">Physical footprint</div>
      <div class="val">${fmtMW(c.disclosed_mw_total)}</div>
      <div class="sm">Aggregate of disclosed facility MW.</div>
      ${footprintRows(c.facility_count, [...new Set(ops.map(o => o.country))])}</div>
  `;
  setDrawer(true);
}

// key-value metric row used in the fiscal / physical cards
function metricRow(label, val, note) {
  return `<div class="metric"><div class="m-lbl">${esc(label)}</div><div class="m-val">${val}</div>${note ? `<div class="m-note">${note}</div>` : ''}</div>`;
}
const isEng = o => o.country === 'England';
function voaRvVal(o) {
  return o.voa_rv_gbp != null ? fmtGBPm(o.voa_rv_gbp) : '<small class="muted">no VOA match</small>';
}
function voaRvNote(o) {
  if (o.voa_rv_gbp == null) return 'Not matched to a VOA 2026 data-centre entry';
  return `${fmtN(o.voa_property_count)} VOA ${o.voa_property_count === 1 ? 'entry' : 'entries'} · matched by ${esc(o.voa_match_method)}`;
}
function grossVal(o) {
  return o.voa_gross_rates_gbp != null ? fmtGBPm(o.voa_gross_rates_gbp) : '<small class="muted">n/a</small>';
}
const NDR_NOTE = {
  England: 'RV × 0.508 (≥£500k) or × 0.499, 2026-27 England multipliers',
  Wales: 'RV × 0.515 (>£100k) or × 0.502, 2026-27 Welsh multipliers',
  Scotland: 'Scottish poundage; national NDR pool (not in the VOA England & Wales list)',
  'Northern Ireland': 'Northern Ireland rates regime (not in the VOA England & Wales list)',
};
function grossNote(o) { return NDR_NOTE[o.country] || 'Not in the VOA England & Wales list'; }
function retentionVal(o) { return isEng(o) ? 'Varies by council NNDR tariff/top-up reset' : 'National pool, redistributed by formula'; }
function retentionNote(o) { return ''; }
const hasValue = v => !!v && !/^(N\/A|Not)/.test(v);  // skips 'Not disclosed', 'Not mapped', 'N/A (Wales)' etc.
function waterVal(o) {
  const ea = hasValue(o.ea_water_stress) ? `EA stress: ${esc(o.ea_water_stress)}` : null;
  const cool = hasValue(o.cooling_water) ? `cooling ${esc(o.cooling_water)}` : null;
  return [ea, cool].filter(Boolean).join(' · ') || 'Not disclosed';
}

function openOps(id) {
  const o = opsById[id];
  const mw = o.mw != null
    ? `${fmtMW(o.mw)} <small class="muted">(${esc(o.mw_source)})</small>`
    : 'Not disclosed';
  $('d-body').innerHTML = `
    <h2 class="d-title">${esc(o.name)}</h2>
    <p class="muted">${esc(o.city)} · ${esc(o.country)}${o.hub ? ' · ' + esc(o.hub) + ' hub' : ''}</p>
    ${linksBar([
      ['PeeringDB', o.peeringdb_url, 'teal'],
      ['Operator', o.website, 'teal'],
    ])}
    <div class="badges">
      <span class="badge" style="background:${PAL.teal}">Live / Operational</span>
      ${o.mw_threshold_pass ? '<span class="badge ghost">≥5 MW or hub</span>' : ''}
    </div>

    <dl class="kv">
      <dt>Operator</dt><dd>${esc(o.operator)}</dd>
      <dt>Capacity</dt><dd>${mw}</dd>
      <dt>Local authority</dt><dd>${esc(o.local_authority)}</dd>
      <dt>Facility type</dt><dd>${esc(o.facility_type || 'not stated')}</dd>
      <dt>Networks</dt><dd>${o.net_count ?? 'n/a'} connected networks (PeeringDB)</dd>
    </dl>

    <h3>Fiscal capture vs physical footprint</h3>
    <div class="grid2">
      <div class="cell fiscal"><div class="lbl">Fiscal capture (local)</div>
        ${metricRow('VOA Rateable Value', voaRvVal(o), voaRvNote(o))}
        ${metricRow('Gross Business Rates', grossVal(o), grossNote(o))}
        ${metricRow('Local retention', retentionVal(o), retentionNote(o))}
      </div>
      <div class="cell fiscal phys"><div class="lbl">Physical footprint</div>
        ${metricRow('Power', fmtMW(o.mw), o.mw_source ? esc(o.mw_source) : '')}
        ${metricRow('Heat network', o.heat_network && o.heat_network !== 'None disclosed' ? esc(o.heat_network) : 'None disclosed', '')}
        ${metricRow('Water & cooling', waterVal(o), '')}
        ${metricRow('Backup / noise', `${esc(REGULATOR[o.country] || 'Not verified')} permits & planning conditions`, '')}
      </div>
    </div>
  `;
  setDrawer(true);
}

// Proposed benefits from scheme fields (developer claims; waste heat and S106 flags from the scheme text)
function benefitLine(s) {
  const items = [];
  if (s.developer_claimed_jobs_n != null) items.push(`Jobs: ${fmtN(s.developer_claimed_jobs_n)} FTE (developer claim)`);
  if (s.has_waste_heat) items.push('Waste heat (proposed)');
  if (s.has_s106_community) items.push('S106 / community fund');
  return items.length ? items.join(' · ') : 'Not stated';
}

function hover(layer, textFn) {
  const tip = $('tip');
  map.on('mousemove', layer, e => {
    map.getCanvas().style.cursor = 'pointer';
    tip.innerHTML = textFn(e.features[0].properties);
    tip.hidden = false;
    const m = map.getContainer();
    const x = Math.min(e.point.x + 14, m.clientWidth - tip.offsetWidth - 8);
    const y = Math.min(e.point.y + 14, m.clientHeight - tip.offsetHeight - 8);
    tip.style.left = `${Math.max(8, x)}px`;
    tip.style.top = `${Math.max(8, y)}px`;
  });
  map.on('mouseleave', layer, () => { tip.hidden = true; map.getCanvas().style.cursor = ''; });
}

function addMapLayers() {
  if (!map.getSource('aigz')) map.addSource('aigz', { type: 'geojson', data: DATA.aigz_zones });
  if (!map.getSource('sites')) map.addSource('sites', { type: 'geojson', data: sitesGeo([]) });
  if (!map.getSource('ops')) map.addSource('ops', { type: 'geojson', data: opsGeo([]) });
  if (!map.getSource('clusters')) map.addSource('clusters', { type: 'geojson', data: clustersGeo() });
  if (!map.getLayer('aigz-fill')) map.addLayer({ id: 'aigz-fill', type: 'fill', source: 'aigz', paint: { 'fill-color': PAL.blue, 'fill-opacity': 0.08 } });
  if (!map.getLayer('aigz-line')) map.addLayer({ id: 'aigz-line', type: 'line', source: 'aigz', paint: { 'line-color': PAL.blue, 'line-width': 1, 'line-opacity': 0.35, 'line-dasharray': [3, 2] } });
  if (!map.getSource('aigz-labels')) map.addSource('aigz-labels', { type: 'geojson', data: aigzLabelGeo() });
  if (!map.getLayer('aigz-labels')) map.addLayer({
    id: 'aigz-labels', type: 'symbol', source: 'aigz-labels',
    layout: { 'text-field': ['get', 'label'], 'text-size': 12, 'text-font': ['Noto Sans Regular'], 'text-allow-overlap': true },
    paint: { 'text-color': '#1e3a8a', 'text-halo-color': '#ffffff', 'text-halo-width': 2 },
  });
  if (!map.getLayer('sites')) map.addLayer({
    id: 'sites', type: 'circle', source: 'sites',
    paint: {
      'circle-color': ['get', 'color'], 'circle-radius': ['get', 'r'], 'circle-opacity': ['case', ['get', 'implied'], 0.45, 0.72],
      'circle-stroke-color': ['case', ['get', 'implied'], '#374151', '#fff'],
      'circle-stroke-width': ['case', ['get', 'implied'], 1, 0.5],
    },
  });
  if (!map.getLayer('ops')) map.addLayer({
    id: 'ops', type: 'circle', source: 'ops', layout: { visibility: 'none' },
    paint: { 'circle-color': PAL.teal, 'circle-radius': ['get', 'r'], 'circle-opacity': 0.95, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1 },
  });
  if (!map.getLayer('clusters')) map.addLayer({
    id: 'clusters', type: 'circle', source: 'clusters', layout: { visibility: 'none' },
    paint: { 'circle-color': PAL.teal, 'circle-radius': ['get', 'r'], 'circle-opacity': 0.8, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
  });
}

function initMap() {
  const lons = sites.map(s => s.lon), lats = sites.map(s => s.lat);
  const bounds = [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]];
  INIT_BOUNDS = bounds;
  map = new maplibregl.Map({ container: 'map', style: STYLES[THEME], bounds, fitBoundsOptions: { padding: viewPad(), maxZoom: 6.5 }, maxBounds: [[-14.0, 48.0], [5.0, 62.5]], minZoom: 3.2 });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
  map.on('load', () => {
    addMapLayers();
    map.on('click', () => togglePop(false));
    hover('sites', p => {
      const s = siteById[p.id];
      return `<b>${esc(s.site_name)}</b>${esc(s.where)}<br>${esc(s.lifecycle)}<br>${s.disclosed_mw != null ? fmtMW(s.disclosed_mw) : (s.implied_mw != null ? `~${fmtMW(s.implied_mw)} (footprint estimate)` : 'MW n/a')}<br><span class="muted">${esc(benefitLine(s))}</span>`;
    });
    hover('ops', p => {
      const o = opsById[p.id];
      return `<b>${esc(o.name)}</b>${esc(o.operator)} · ${esc(o.city)}<br>${o.mw != null ? fmtMW(o.mw) : 'MW not disclosed'}`;
    });
    hover('clusters', p => `<b>${esc(p.hub)} cluster</b>${fmtN(p.n)} facilities (${fmtN(p.ge5)} ≥5 MW)<br>${fmtN(p.dn)} with disclosed MW · ${fmtMW(p.mw)}`);
    map.on('click', 'sites', e => openDrawer(e.features[0].properties.id));
    map.on('click', 'ops', e => openOps(e.features[0].properties.id));
    map.on('click', 'clusters', e => openCluster(e.features[0].properties.hub));
    refresh();
  });
}

async function main() {
  THEME = readTheme(); paintTheme();
  $('theme-toggle').addEventListener('click', () => setTheme(THEME === 'dark' ? 'light' : 'dark'));
  DATA = await (await fetch('data/uk_dc_dashboard.json')).json();
  sites = DATA.sites;
  siteById = Object.fromEntries(sites.map(s => [s.site_id, s]));
  opsById = Object.fromEntries(DATA.operational_sites.map(o => [o.id, o]));
  campsBySite = {};
  for (const c of DATA.campaigns) if (c.site_id) (campsBySite[c.site_id] ||= []).push(c);
  tlBySite = {};
  for (const e of DATA.timeline) if (e.site_id && siteById[e.site_id]) (tlBySite[e.site_id] ||= []).push(e);
  for (const k in tlBySite) tlBySite[k].sort((a, b) => dateVal(a.date) - dateVal(b.date));
  $('gen').textContent = DATA.generated;
  renderStatic();
  initFilters();
  $('d-body').innerHTML = welcomeHtml();
  initMap();
  if (window.innerWidth <= 900) setSide(false);
  $('d-close').addEventListener('click', () => setDrawer(false));
  $('drawer-scrim').addEventListener('click', () => setDrawer(false));
  $('filters-toggle').addEventListener('click', () => togglePop($('filters-pop').hidden));
  $('side-toggle').addEventListener('click', () => setSide(false));
  $('side-open').addEventListener('click', () => setSide(true));
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (!$('filters-pop').hidden) togglePop(false);
    else setDrawer(false);
  });
  $('map-reset').addEventListener('click', () => map.fitBounds(INIT_BOUNDS, { padding: viewPad(), maxZoom: 6.5, duration: 600 }));
  window.addEventListener('resize', () => map && map.resize());
}

main();
