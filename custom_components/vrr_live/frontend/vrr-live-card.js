/* VRR Live card – departure board for sensors created by the vrr_live integration. */
const VERSION = "0.1.0";

const PRODUCT_STYLE = {
  longdistance: { bg: "#ffffff", fg: "#ec0016", border: "#ec0016", shape: "rect" },
  regional: { bg: "#636466", fg: "#fff", shape: "rect" },
  train: { bg: "#636466", fg: "#fff", shape: "rect" },
  sbahn: { bg: "#008d4f", fg: "#fff", shape: "pill" },
  ubahn: { bg: "#0a5ca8", fg: "#fff", shape: "rect" },
  tram: { bg: "#c8102e", fg: "#fff", shape: "rect" },
  schwebebahn: { bg: "#0098d8", fg: "#fff", shape: "pill" },
  bus: { bg: "#7a1f6f", fg: "#fff", shape: "pill" },
  ondemand: { bg: "#b5883c", fg: "#fff", shape: "pill" },
  sev: { bg: "#f39200", fg: "#000", shape: "pill" },
  ferry: { bg: "#0a7ea4", fg: "#fff", shape: "pill" },
  other: { bg: "#555", fg: "#fff", shape: "rect" },
};

const T = {
  de: { now: "jetzt", min: "Min.", cancelled: "Fällt aus", platform: "Gl.", stop: "Steig", none: "Keine Abfahrten", unavailable: "Nicht verfügbar" },
  en: { now: "now", min: "min", cancelled: "Cancelled", platform: "Pl.", stop: "Stop", none: "No departures", unavailable: "Unavailable" },
};

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

class VrrLiveCard extends HTMLElement {
  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(
      (e) => e.startsWith("sensor.") && Array.isArray(hass.states[e].attributes.departures)
    );
    return { entity: entity || "" };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "entity", required: true, selector: { entity: { filter: { integration: "vrr_live" } } } },
        { name: "title", selector: { text: {} } },
        { name: "max_entries", selector: { number: { min: 1, max: 30, mode: "box" } } },
        {
          type: "grid",
          name: "",
          schema: [
            { name: "show_platform", selector: { boolean: {} } },
            { name: "show_clock_time", selector: { boolean: {} } },
            { name: "show_infos", selector: { boolean: {} } },
            { name: "hide_header", selector: { boolean: {} } },
          ],
        },
      ],
    };
  }

  setConfig(config) {
    if (!config.entity) throw new Error("entity is required");
    this._config = { show_platform: true, show_clock_time: false, show_infos: true, ...config };
    this._render();
  }

  set hass(hass) {
    const old = this._hass?.states[this._config.entity];
    this._hass = hass;
    if (old !== hass.states[this._config.entity] || !this._rendered) this._render();
  }

  connectedCallback() {
    this._timer = setInterval(() => this._render(), 15000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  getCardSize() {
    return 1 + (this._config?.max_entries || 6);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _t(key) {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
    return (T[lang] || T.en)[key];
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._rendered = true;
    const cfg = this._config;
    const st = this._hass.states[cfg.entity];
    const title = cfg.title ?? st?.attributes.stop_name ?? st?.attributes.friendly_name ?? cfg.entity;

    let body;
    if (!st || st.state === "unavailable") {
      body = `<div class="empty">${this._t("unavailable")}</div>`;
    } else {
      const now = Date.now();
      const offset = st.attributes.offset || 0;
      let deps = (st.attributes.departures || [])
        .map((d) => ({ ...d, mins: Math.floor((Date.parse(d.time) - now) / 60000) }))
        // Between polls, drop what has left (or is now inside the walking time).
        .filter((d) => d.mins >= (offset > 0 ? offset : -1));
      if (cfg.max_entries) deps = deps.slice(0, cfg.max_entries);
      body = deps.length ? deps.map((d) => this._row(d)).join("") : `<div class="empty">${this._t("none")}</div>`;
    }

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        ${cfg.hide_header ? "" : `<div class="header"><ha-icon icon="mdi:sign-direction"></ha-icon><span>${esc(title)}</span></div>`}
        <div class="list">${body}</div>
      </ha-card>`;
  }

  _row(d) {
    const cfg = this._config;
    const s = PRODUCT_STYLE[d.product] || PRODUCT_STYLE.other;
    const badge = `<span class="badge ${s.shape}" style="background:${s.bg};color:${s.fg};${
      s.border ? `box-shadow: inset 0 0 0 2px ${s.border};` : ""
    }">${esc(d.line)}</span>`;

    const planned = new Date(d.planned);
    const clock = (dt) => dt.toLocaleTimeString(this._hass.locale?.language || undefined, { hour: "2-digit", minute: "2-digit" });

    let when;
    if (d.cancelled) when = `<span class="cancelled-label">${this._t("cancelled")}</span>`;
    else if (cfg.show_clock_time) when = clock(new Date(d.time));
    else if (d.mins <= 0) when = `<span class="now">${this._t("now")}</span>`;
    else when = `${d.mins}<small> ${this._t("min")}</small>`;

    let delay = "";
    if (!d.cancelled && d.delay != null) {
      delay = d.delay > 0 ? `<span class="delay late">+${d.delay}</span>` : `<span class="delay ontime">${clock(planned)}</span>`;
    }

    const plat = (d.platform || "")
      .replace(/^(Gleis|Bussteig|Bstg\.?|Steig|Bahnsteig)\s*/i, "")
      .replace(/^0+(?=\d)/, "");
    const isRoad = ["bus", "ondemand", "sev"].includes(d.product);
    const label = this._t(isRoad ? "stop" : "platform");
    const platform =
      cfg.show_platform && plat
        ? `<span class="platform">${esc(/^\d/.test(plat) ? `${label} ${plat}` : plat)}</span>`
        : "";

    const infos =
      cfg.show_infos && d.infos?.length
        ? `<div class="info"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${esc(d.infos[0])}</div>`
        : "";

    return `
      <div class="row ${d.cancelled ? "cancelled" : ""}">
        <div class="line">${badge}</div>
        <div class="main">
          <div class="dest">${esc(d.destination)}</div>
          ${infos}
        </div>
        ${platform}
        <div class="time">${when}${delay ? `<div>${delay}</div>` : ""}</div>
      </div>`;
  }
}

const STYLE = `
  ha-card { overflow: hidden; }
  .header { display:flex; align-items:center; gap:10px; padding:14px 16px 8px; font-size:1.15em; font-weight:600; }
  .header ha-icon { color: var(--primary-color); }
  .list { padding: 0 8px 8px; }
  .row { display:grid; grid-template-columns: 64px 1fr auto auto; align-items:center; gap:10px;
         padding:8px; border-bottom: 1px solid var(--divider-color); }
  .row:last-child { border-bottom: none; }
  .badge { display:inline-flex; align-items:center; justify-content:center; min-width:44px; height:24px;
           padding:0 6px; font-weight:700; font-size:.85em; white-space:nowrap; box-sizing:border-box; }
  .badge.rect { border-radius:3px; }
  .badge.pill { border-radius:12px; }
  .main { min-width:0; }
  .dest { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
  .info { display:flex; gap:4px; align-items:center; font-size:.75em; color: var(--warning-color, #f39200);
          white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .info ha-icon { --mdc-icon-size:14px; flex:none; }
  .platform { font-size:.8em; color: var(--secondary-text-color); white-space:nowrap; }
  .time { text-align:right; font-weight:700; font-variant-numeric: tabular-nums; min-width:52px; line-height:1.15; }
  .time small { font-weight:400; font-size:.75em; color: var(--secondary-text-color); }
  .now { color: var(--success-color, #2e7d32); }
  .delay { font-size:.75em; font-weight:500; }
  .late { color: var(--error-color, #db4437); }
  .ontime { color: var(--secondary-text-color); }
  .cancelled .dest, .cancelled .badge { text-decoration: line-through; opacity:.6; }
  .cancelled-label { color: var(--error-color, #db4437); font-size:.85em; }
  .empty { padding:16px; color: var(--secondary-text-color); text-align:center; }
`;

if (!customElements.get("vrr-live-card")) {
  customElements.define("vrr-live-card", VrrLiveCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "vrr-live-card",
    name: "VRR Live",
    description: "Live departures for VRR stops (Rhein-Ruhr)",
    preview: true,
    documentationURL: "https://github.com/skdot92/ha-vrr-live",
  });
  console.info(`%c VRR-LIVE-CARD %c ${VERSION} `, "background:#7a1f6f;color:#fff", "background:#ddd;color:#000");
}
