/* VRR Live card – departure board for sensors created by the vrr_live integration. */
const VERSION = "0.2.0";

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
const ROAD = new Set(["bus", "ondemand", "sev"]);

const T = {
  de: {
    now: "jetzt", min: "Min.", cancelled: "Fällt aus", platform: "Gl.", stop: "Steig", direction: "Richtung",
    none: "Keine Abfahrten", unavailable: "Nicht verfügbar", changed: "statt", stale: "Stand",
  },
  en: {
    now: "now", min: "min", cancelled: "Cancelled", platform: "Pl.", stop: "Bay", direction: "towards",
    none: "No departures", unavailable: "Unavailable", changed: "instead of", stale: "As of",
  },
};

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const cleanPlatform = (p) =>
  String(p ?? "")
    .replace(/^(Gleis|Bussteig|Bstg\.?|Steig|Bahnsteig)\s*/i, "")
    .replace(/^0+(?=\d)/, "");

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
        { name: "entity", required: true, selector: { entity: { filter: { integration: "vrr_live", domain: "sensor" } } } },
        { name: "title", selector: { text: {} } },
        { name: "max_entries", selector: { number: { min: 1, max: 30, mode: "box" } } },
        {
          name: "group_by_direction",
          selector: { select: { mode: "dropdown", options: ["auto", "always", "never"] } },
        },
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
    if (!config || !config.entity) throw new Error("entity is required");
    this._config = {
      show_platform: true,
      show_clock_time: false,
      show_infos: true,
      group_by_direction: "auto",
      ...config,
    };
    this._html = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  connectedCallback() {
    clearInterval(this._timer);
    this._timer = setInterval(() => this._render(), 15000);
    this._render();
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

  _lang() {
    return (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
  }

  _t(key) {
    return (T[this._lang()] || T.en)[key];
  }

  _clock(value) {
    const dt = new Date(value);
    if (!Number.isFinite(dt.getTime())) return "";
    const opts = { hour: "2-digit", minute: "2-digit" };
    if (this._hass?.locale?.time_zone === "server" && this._hass?.config?.time_zone) {
      opts.timeZone = this._hass.config.time_zone;
    }
    try {
      return dt.toLocaleTimeString(this._hass?.locale?.language || undefined, opts);
    } catch (e) {
      return dt.toISOString().slice(11, 16);
    }
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const html = this._build();
    // Only touch the DOM when something visible changed (no flicker, keeps scroll).
    if (html === this._html) return;
    this._html = html;
    this.shadowRoot.innerHTML = html;
  }

  _build() {
    const cfg = this._config;
    const st = this._hass.states[cfg.entity];
    const a = st?.attributes || {};
    const title = cfg.title ?? a.stop_name ?? a.friendly_name ?? cfg.entity;

    let body;
    let sub = "";
    if (!st || st.state === "unavailable" || !Array.isArray(a.departures)) {
      body = `<div class="empty">${this._t("unavailable")}</div>`;
    } else {
      if (a.direction) sub = `<div class="sub">${this._t("direction")} ${esc(a.direction)}</div>`;
      const now = Date.now();
      const offset = Number(a.offset) || 0;
      let deps = a.departures
        .filter((d) => d && typeof d === "object")
        .map((d) => ({ ...d, mins: Math.floor((Date.parse(d.time) - now) / 60000) }))
        // Between polls, drop what has left (or is now inside the walking time).
        .filter((d) => Number.isFinite(d.mins) && d.mins >= Math.max(offset, 0));
      if (cfg.max_entries) deps = deps.slice(0, cfg.max_entries);
      body = deps.length ? this._rows(deps, a.directions || []) : `<div class="empty">${this._t("none")}</div>`;

      const fetched = Date.parse(a.fetched_at);
      if (Number.isFinite(fetched) && now - fetched > 3 * 60000) {
        sub += `<div class="stale"><ha-icon icon="mdi:cloud-alert"></ha-icon>${this._t("stale")} ${this._clock(a.fetched_at)}</div>`;
      }
    }

    const header = cfg.hide_header
      ? ""
      : `<div class="header"><ha-icon icon="mdi:sign-direction"></ha-icon><div><div>${esc(title)}</div>${sub}</div></div>`;
    return `<style>${STYLE}</style><ha-card>${header}<div class="list">${body}</div></ha-card>`;
  }

  _rows(deps, directions) {
    const ids = [...new Set(deps.map((d) => d.platform_id || ""))];
    const mode = this._config.group_by_direction;
    const group = mode === "always" ? ids.length > 0 : mode === "auto" ? ids.length > 1 && ids.length <= 4 : false;
    if (!group) return deps.map((d) => this._row(d)).join("");

    const byId = Object.fromEntries((directions || []).map((d) => [d.id, d]));
    return ids
      .map((id) => {
        const rows = deps.filter((d) => (d.platform_id || "") === id);
        const info = byId[id];
        const plat = cleanPlatform(info?.platform ?? rows[0]?.platform);
        const isRoad = rows.some((d) => ROAD.has(d.product));
        const dests = (info?.destinations?.length ? info.destinations : [...new Set(rows.map((d) => d.destination))]).slice(0, 3);
        const label = [
          plat ? `${this._t(isRoad ? "stop" : "platform")} ${esc(plat)}` : "",
          `${this._t("direction")} ${esc(dests.join(", "))}`,
        ]
          .filter(Boolean)
          .join(" · ");
        return `<div class="group">${label}</div>${rows.map((d) => this._row(d, true)).join("")}`;
      })
      .join("");
  }

  _row(d, grouped = false) {
    const cfg = this._config;
    const s = PRODUCT_STYLE[d.product] || PRODUCT_STYLE.other;
    const badge = `<span class="badge ${s.shape}" style="background:${s.bg};color:${s.fg};${
      s.border ? `box-shadow: inset 0 0 0 2px ${s.border};` : ""
    }">${esc(d.line)}</span>`;

    let when;
    if (d.cancelled) when = `<span class="cancelled-label">${this._t("cancelled")}</span>`;
    else if (cfg.show_clock_time) when = this._clock(d.time);
    else if (d.mins <= 0) when = `<span class="now">${this._t("now")}</span>`;
    else when = `${d.mins}<small> ${this._t("min")}</small>`;

    let delay = "";
    if (!d.cancelled && Number.isFinite(d.delay)) {
      delay =
        d.delay > 0
          ? `<span class="delay late">+${d.delay}</span>`
          : `<span class="delay ontime">${this._clock(d.planned)}</span>`;
    }

    const plat = cleanPlatform(d.platform);
    const label = this._t(ROAD.has(d.product) ? "stop" : "platform");
    let platform = "";
    if (cfg.show_platform && plat && (!grouped || d.platform_changed)) {
      const text = /^\d/.test(plat) ? `${label} ${plat}` : plat;
      platform = `<span class="platform ${d.platform_changed ? "changed" : ""}">${esc(text)}</span>`;
    }

    const notes = [];
    if (d.platform_changed && d.planned_platform) {
      notes.push(`${label} ${cleanPlatform(d.platform)} ${this._t("changed")} ${cleanPlatform(d.planned_platform)}`);
    }
    if (cfg.show_infos) {
      if (d.delay_reason) notes.push(d.delay_reason);
      else if (Array.isArray(d.infos) && d.infos.length) notes.push(d.infos[0]);
    }
    const text = notes.join(" · ");
    const info = notes.length
      ? `<div class="info" title="${esc(text)}"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${esc(text)}</div>`
      : "";

    return `
      <div class="row ${d.cancelled ? "cancelled" : ""}">
        <div class="line">${badge}</div>
        <div class="main">
          <div class="dest"><span class="arrow">→</span> ${esc(d.destination)}</div>
          ${info}
        </div>
        ${platform}
        <div class="time">${when}${delay ? `<div>${delay}</div>` : ""}</div>
      </div>`;
  }
}

const STYLE = `
  ha-card { overflow: hidden; }
  .header { display:flex; align-items:flex-start; gap:10px; padding:14px 16px 8px; font-size:1.15em; font-weight:600; }
  .header ha-icon { color: var(--primary-color); margin-top:2px; }
  .sub { font-size:.72em; font-weight:400; color: var(--secondary-text-color); }
  .stale { display:flex; align-items:center; gap:4px; font-size:.7em; font-weight:400; color: var(--warning-color, #f39200); }
  .stale ha-icon { --mdc-icon-size:14px; margin:0; color: inherit; }
  .list { padding: 0 8px 8px; }
  .group { padding:10px 8px 4px; font-size:.78em; font-weight:600; letter-spacing:.02em;
           color: var(--secondary-text-color); border-bottom: 1px solid var(--divider-color); }
  .row { display:grid; grid-template-columns: minmax(56px, auto) 1fr auto auto; align-items:center; gap:10px;
         padding:8px; border-bottom: 1px solid var(--divider-color); }
  .row:last-child { border-bottom: none; }
  .badge { display:inline-flex; align-items:center; justify-content:center; min-width:44px; height:24px;
           padding:0 6px; font-weight:700; font-size:.85em; white-space:nowrap; box-sizing:border-box; }
  .badge.rect { border-radius:3px; }
  .badge.pill { border-radius:12px; }
  .main { min-width:0; }
  .dest { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
  .arrow { color: var(--secondary-text-color); font-weight:400; }
  .info { display:flex; gap:4px; align-items:center; font-size:.75em; color: var(--warning-color, #f39200);
          white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .info ha-icon { --mdc-icon-size:14px; flex:none; }
  .platform { font-size:.8em; color: var(--secondary-text-color); white-space:nowrap; }
  .platform.changed { color: var(--warning-color, #f39200); font-weight:700; }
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
