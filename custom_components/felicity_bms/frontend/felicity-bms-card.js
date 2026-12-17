/* Felicity BMS dashboard card — alfa.1.0.9. No external dependencies. */
(() => {
  "use strict";
  const TAG = "felicity-bms-card";
  if (customElements.get(TAG)) return;

  const dict = {
    en: {battery:"Battery", serial:"Serial number", online:"Online", offline:"Offline", cells:"Cell voltages",
      cycles:"Charge cycles", temps:"Temperature sensors", poll:"Last successful poll",
      empty:"No temperature channels",
      multiple:"Multiple gateways detected. Specify battery_1 and battery_2 in the card configuration.",
      invalid:"Choose two different last-poll sensors.", provisional:"SOC and temperature scaling are provisional.",
      legend:"Red — highest cell, blue — lowest, purple — the rest"},
    ru: {battery:"Аккумулятор", serial:"Серийный номер", online:"На связи", offline:"Нет связи", cells:"Напряжение ячеек",
      cycles:"Циклы зарядки", temps:"Датчики температуры", poll:"Последний успешный опрос",
      empty:"Нет температурных каналов",
      multiple:"Обнаружено несколько шлюзов. Укажите battery_1 и battery_2 в настройках карточки.",
      invalid:"Выберите два разных сенсора последнего опроса.", provisional:"SOC и масштаб температуры пока предварительные.",
      legend:"Красный — самая высокая ячейка, синий — самая низкая, фиолетовый — остальные"},
    uk: {battery:"Акумулятор", serial:"Серійний номер", online:"На зв’язку", offline:"Немає зв’язку", cells:"Напруга комірок",
      cycles:"Цикли заряджання", temps:"Датчики температури", poll:"Останнє успішне опитування",
      empty:"Немає температурних каналів",
      multiple:"Виявлено кілька шлюзів. Вкажіть battery_1 і battery_2 у налаштуваннях картки.",
      invalid:"Виберіть два різні сенсори останнього опитування.", provisional:"SOC і масштаб температури поки попередні.",
      legend:"Червоний — найвища комірка, синій — найнижча, фіолетовий — інші"},
  };

  const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const numeric = v => typeof v === "number" && Number.isFinite(v);
  const decimal = (v, places, locale) => numeric(v)
    ? new Intl.NumberFormat(locale, {minimumFractionDigits: places, maximumFractionDigits: places}).format(v)
    : "—";
  const pollDate = (v, locale, timezone) => {
    if (!v || ["unknown","unavailable"].includes(v)) return null;
    const d = new Date(v);
    if (!Number.isFinite(d.getTime())) return null;
    const options = {year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit",
      minute:"2-digit", second:"2-digit", hourCycle:"h23"};
    try { return new Intl.DateTimeFormat(locale, {...options, timeZone: timezone}).format(d); }
    catch { return new Intl.DateTimeFormat(locale, options).format(d); }
  };

  function resolve(hass, config, known) {
    const states = hass.states || {};
    if (config.battery_1 || config.battery_2) {
      return {ids:[config.battery_1,config.battery_2]};
    }
    const found = Object.entries(states).filter(([id,s]) =>
      id.startsWith("sensor.") && s?.attributes?.felicity_bms_card === true);
    const groups = new Map();
    for (const [id,s] of found) {
      const gateway = s.attributes.gateway_id;
      if (!groups.has(gateway)) groups.set(gateway, []);
      groups.get(gateway).push([id,s]);
    }
    if (groups.size > 1) return {error:"multiple"};
    if (!found.length) return {ids:known};
    if (found.length > 2) return {error:"multiple"};
    const ids = found.sort((a,b) => a[1].attributes.address-b[1].attributes.address)
      .map(([id])=>id);
    // Preserve the order of two known sensors if one temporarily disappears.
    if (ids.length === 1 && known?.length === 2 && known.includes(ids[0])) return {ids:known};
    // If BMS 2 answers first at startup, keep the first panel empty.
    if (ids.length === 1 && found[0][1].attributes.address === 2) return {ids:[null,ids[0]]};
    return {ids};
  }

  const css = `
    :host { display:block; color:var(--primary-text-color); font-variant-numeric:tabular-nums; }
    ha-card { padding:16px; box-sizing:border-box; container-type:inline-size; }
    h2 { font-size:19px; font-weight:600; margin:0 0 15px; line-height:1.3; }
    .grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; align-items:start; }
    .grid.vertical { grid-template-columns:minmax(0,1fr); }
    .pack { min-width:0; border:1px solid var(--divider-color, #b9bfc7); border-radius:15px;
      padding:13px; background:var(--card-background-color, #fff); }
    .head { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:5px 8px; }
    h3 { margin:0; font-size:15px; font-weight:650; overflow-wrap:anywhere; }
    .status { display:inline-flex; align-items:center; gap:5px; font-size:11px; color:var(--secondary-text-color,#68717d); white-space:nowrap; }
    .status::before { content:""; width:7px; height:7px; border-radius:100%; background:var(--success-color,#2a9d73); }
    .offline .status::before { background:var(--error-color,#d14d4d); }
    .values { display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:8px; margin:13px 0 8px; }
    .voltage { font-size:clamp(21px,4cqw,29px); font-weight:650; line-height:1.1; letter-spacing:-.03em; }
    .unit { font-size:12px; color:var(--secondary-text-color,#68717d); font-weight:500; margin-inline-start:3px; }
    .soc { font-size:17px; font-weight:650; white-space:nowrap; }
    .metric-label { font-size:10px; color:var(--secondary-text-color,#68717d); margin-inline-end:5px; font-weight:600; letter-spacing:.06em; }
    .meter { height:8px; border-radius:8px; background:var(--divider-color,#dce2e4); overflow:hidden; margin-bottom:13px; }
    .fill { height:100%; background:var(--success-color,#2a9d73); border-radius:8px; }
    .details { display:grid; gap:6px; margin-bottom:13px; font-size:13px; }
    .details div { display:flex; align-items:baseline; flex-wrap:wrap; gap:2px 8px; overflow-wrap:anywhere; }
    .details span { color:var(--secondary-text-color,#68717d); font-size:11px; }
    .details strong { margin-inline-start:auto; user-select:text; }
    .section-label { margin:0 0 8px; font-size:11px; font-weight:600; color:var(--secondary-text-color,#68717d); }
    .terminal-row { display:flex; justify-content:space-between; padding:0 18px; height:12px; }
    .terminal { width:28px; border:1px solid var(--divider-color,#b9bfc7); border-bottom:0;
      border-radius:5px 5px 0 0; text-align:center; font-size:10px; line-height:12px; color:var(--secondary-text-color,#68717d); background:var(--secondary-background-color,#eef1f4); }
    .case { border:2px solid var(--divider-color,#aeb8c0); border-radius:12px; padding:8px;
      display:grid; grid-template-columns:repeat(var(--case-cols,4),minmax(0,1fr)); gap:5px; background:var(--secondary-background-color,#eff2f4); }
    .cell { min-width:0; position:relative; display:flex; flex-direction:column; align-items:center;
      justify-content:center; gap:4px; min-height:51px; border-radius:7px; border:1px solid var(--divider-color,#cbd4db);
      background:var(--card-background-color,#fff); overflow:hidden; }
    .cell-index { font-size:10px; color:var(--secondary-text-color,#68717d); line-height:1; }
    .cell-value { line-height:1; font-size:clamp(11px,1.8cqw,15px); font-weight:650; letter-spacing:-.035em; white-space:nowrap; }
    .cell-unit { font-size:9px; color:var(--secondary-text-color,#68717d); line-height:1; }
    .bars { display:grid; grid-template-columns:repeat(8,minmax(0,1fr)); gap:5px;
      border:2px solid var(--divider-color,#aeb8c0); border-radius:12px; padding:8px; background:var(--secondary-background-color,#eff2f4); }
    .bar { min-width:0; display:flex; flex-direction:column; align-items:center; gap:3px; }
    .bar-track { width:100%; height:86px; display:flex; align-items:flex-end; overflow:hidden;
      border-radius:6px; border:1px solid var(--divider-color,#cbd4db); background:var(--card-background-color,#fff); }
    .bar-fill { width:100%; border-radius:0 0 5px 5px; }
    .bar-fill.max { background:var(--error-color,#d14d4d); }
    .bar-fill.min { background:#3b82f6; }
    .bar-fill.mid { background:#8b5cf6; }
    .bar-value { font-size:10px; font-weight:650; line-height:1; white-space:nowrap; overflow:hidden; }
    .bar-index { font-size:10px; color:var(--secondary-text-color,#68717d); line-height:1; }
    .legend { margin-top:8px; font-size:10px; color:var(--secondary-text-color,#68717d); line-height:1.45; }
    .temps { margin-top:13px; }
    .temp-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; }
    .temp { display:flex; align-items:center; justify-content:space-between; gap:4px;
      min-width:0; padding:8px 6px; border-radius:7px; background:var(--secondary-background-color,#eff2f4); }
    .temp label { font-size:10px; color:var(--secondary-text-color,#68717d); }
    .temp strong { font-size:12px; white-space:nowrap; }
    .poll { border-top:1px solid var(--divider-color,#dce2e4); padding-top:10px; margin-top:12px;
      font-size:12px; display:flex; flex-direction:column; gap:4px; overflow-wrap:anywhere; }
    .poll span { font-size:11px; color:var(--secondary-text-color,#68717d); }
    .offline .case,.offline .bars,.offline .temp-grid { opacity:.7; }
    .note,.message { font-size:11px; color:var(--secondary-text-color,#68717d); line-height:1.45; }
    .note { margin:10px 0 0; }
    .message { margin:0; padding:10px 0; font-size:13px; }
    @container (max-width: 600px) { .grid { grid-template-columns:minmax(0,1fr); } }
    @container (max-width: 285px) { .case { --case-cols:2 !important; } .pack { padding:9px; } ha-card { padding:10px; } }
  `;

  class FelicityBmsCard extends HTMLElement {
    constructor() { super(); this.attachShadow({mode:"open"}); }
    static getStubConfig() { return {type:"custom:felicity-bms-card"}; }
    setConfig(config) {
      if (Boolean(config.battery_1) !== Boolean(config.battery_2) ||
          (config.battery_1 && config.battery_1 === config.battery_2)) {
        throw new Error("Specify two different battery_1 and battery_2 sensors, or omit both.");
      }
      const layout = config.layout ?? "horizontal";
      if (!["horizontal","vertical"].includes(layout))
        throw new Error("layout must be 'horizontal' or 'vertical'.");
      const columns = Number(config.columns ?? 4);
      if (![1,2,4].includes(columns)) throw new Error("columns must be 1, 2 or 4.");
      const cellBars = ["true","1","yes"].includes(String(config.cell_bars ?? "").toLowerCase());
      this._config = {...config, layout, columns, cellBars};
      this._ids = []; this._addresses = []; this._signature = null; this._render();
    }
    set hass(hass) { this._hass = hass; this._render(); }
    getCardSize() { return this._config?.layout === "vertical" ? 20 : 10; }
    getGridOptions() { return {columns:12, rows:"auto", min_columns:6}; }

    _render() {
      const hass = this._hass || {}, config = this._config;
      if (!config) return;
      const locale = hass.locale?.language || hass.language || "en";
      const t = dict[locale.split("-")[0]] || dict.en;
      const result = resolve(hass, config, this._ids);
      const ids = result.ids || [];
      const objects = ids.map(id => id ? hass.states?.[id] : undefined);
      if (ids.length) {
        // Retain labels only, never the previous measurements of a missing entity.
        this._addresses = objects.map((state,i) => state?.attributes?.address ??
          (ids[i] === this._ids[i] ? this._addresses[i] : undefined));
        this._ids = ids;
      }
      const title = config.title || "Felicity BMS";
      const signature = JSON.stringify([title,locale,hass.config?.time_zone,result,objects.map(s =>
        s ? [s.state,s.attributes] : null)]);
      if (signature === this._signature) return;
      this._signature = signature;
      const gridClass = config.layout === "vertical" ? "grid vertical" : "grid";
      const panels = result.error ? `<p class="message">${esc(t[result.error])}</p>`
        : `<div class="${gridClass}">${[0,1].map(i=>this._panel(objects[i],i,locale,t,hass.config?.time_zone)).join("")}</div>
           <p class="note">${esc(t.provisional)}</p>`;
      this.shadowRoot.innerHTML = `<style>${css}</style><ha-card><h2>${esc(title)}</h2>${panels}</ha-card>`;
    }

    _panel(state, index, locale, t, tz) {
      const a = state?.attributes || {};
      const timestamp = a.felicity_bms_card === true ? pollDate(state.state, locale, tz) : null;
      const online = timestamp !== null && a.online === true;
      const voltage = online ? a.voltage : null;
      const soc = online && numeric(a.soc) && a.soc >= 0 && a.soc <= 100 ? a.soc : null;
      const cycles = online && Number.isInteger(a.cycles) && a.cycles >= 0 ? a.cycles : null;
      const serial = online && typeof a.serial_number === "string" && a.serial_number.trim()
        ? a.serial_number.trim() : "—";
      // Manual configuration may put BMS 2 first, even before BMS 1 responds.
      const fallback = this._addresses[1-index] === index + 1 ? 2 - index : index + 1;
      const address = numeric(this._addresses[index]) ? this._addresses[index] : fallback;
      const cells = Array.from({length:8},(_,i) => online && Array.isArray(a.cells) ? a.cells[i] : null);
      const cfg = this._config;
      // Proportional columns: relative scale, the lowest cell is the shortest bar.
      const valid = cells.filter(numeric);
      const vmax = valid.length ? Math.max(...valid) : null;
      const vmin = valid.length ? Math.min(...valid) : null;
      const span = vmax !== null && vmax > vmin ? vmax - vmin : 0;
      const barsHtml = cells.map((v,i) => {
        let cls = "", height = 0;
        if (numeric(v)) {
          height = span ? 50 + 50*(v - vmin)/span : 70;
          cls = span ? (v === vmax ? "max" : v === vmin ? "min" : "mid") : "mid";
          height = Math.round(height*100)/100;
        }
        return `<div class="bar"><div class="bar-track"><div class="bar-fill${cls ? " "+cls : ""}" style="height:${height}%"></div></div><span class="bar-value">${decimal(v,3,locale)}</span><span class="bar-index">C${i+1}</span></div>`;
      }).join("");
      const cellsHtml = cfg.cellBars
        ? `<div class="bars" aria-label="${esc(t.cells)}">${barsHtml}</div><p class="legend">${esc(t.legend)}</p>`
        : `<div class="terminal-row" aria-hidden="true"><span class="terminal">−</span><span class="terminal">+</span></div>
           <div class="case" style="--case-cols:${cfg.columns}">${cells.map((v,i)=>`<div class="cell"><span class="cell-index">C${i+1}</span><span class="cell-value">${decimal(v,3,locale)}</span><span class="cell-unit">V</span></div>`).join("")}</div>`;
      const temperatures = online && Array.isArray(a.temperatures) ? a.temperatures.slice(0,10) : Array(4).fill(null);
      const tempHtml = temperatures.length ? temperatures.map((v,i)=>`<div class="temp"><label>T${i+1}</label><strong>${decimal(v,1,locale)} °C</strong></div>`).join("")
        : `<span class="message">${esc(t.empty)}</span>`;
      return `<section class="pack ${online?"":"offline"}" aria-label="${esc(t.battery)} ${address}">
        <div class="head"><h3>${esc(t.battery)} ${address}</h3><span class="status">${esc(online?t.online:t.offline)}</span></div>
        <div class="values"><span class="voltage">${decimal(voltage,3,locale)}<span class="unit">V</span></span>
          <span class="soc"><span class="metric-label">SOC</span>${decimal(soc,0,locale)} %</span></div>
        <div class="meter" role="meter" aria-label="SOC" aria-valuemin="0" aria-valuemax="100" ${soc===null?'aria-valuetext="—"':`aria-valuenow="${soc}"`}><div class="fill" style="width:${soc??0}%"></div></div>
        <div class="details">
          <div><span>${esc(t.serial)}</span><strong>${esc(serial)}</strong></div>
          <div><span>${esc(t.cycles)}</span><strong>${decimal(cycles,0,locale)}</strong></div>
        </div>
        <div class="section-label">${esc(t.cells)}</div>
        ${cellsHtml}
        <div class="temps"><div class="section-label">${esc(t.temps)}</div><div class="temp-grid">${tempHtml}</div></div>
        <div class="poll"><span>${esc(t.poll)}</span><strong>${esc(timestamp || "—")}</strong></div>
      </section>`;
    }
  }
  customElements.define(TAG,FelicityBmsCard);
  window.customCards = window.customCards || [];
  if (!window.customCards.some(card=>card.type===TAG)) window.customCards.push({
    type:TAG, name:"Felicity BMS", description:"Two batteries, serial numbers, charge cycles, cell voltages, SOC, temperatures and last poll", preview:true,
  });
})();
