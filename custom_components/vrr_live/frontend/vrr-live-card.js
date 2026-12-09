/* VRR Live card – departure board for sensors created by the vrr_live integration. */
const VERSION = "0.4.0";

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
    none: "Keine Abfahrten", unavailable: "Nicht verfügbar", changed: "statt", stale: "Stand", source: "Quelle",
  },
  en: {
    now: "now", min: "min", cancelled: "Cancelled", platform: "Pl.", stop: "Bay", direction: "towards",
    none: "No departures", unavailable: "Unavailable", changed: "instead of", stale: "As of", source: "Source",
  },
};

// Source attribution as requested by the VRR: their logo and a link to vrr.de.
const VRR_LOGO = '<svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 121.92 136.68"><path fill="#007e32" d="M 63.88672,0 L 63.88672,21.59178 L 103.26172,44.00878 L 103.26172,91.90917 L 63.88672,115.13671 L 63.88672,136.6748 L 121.91895,103.61327 L 121.91895,32.51952 L 63.88672,0"/><path fill="#55ab26" d="M 57.96387,0 L 0,32.51952 L 0,103.61327 L 57.96387,136.6748 L 57.96387,115.13671 L 18.58399,91.90917 L 18.58399,44.00878 L 57.96387,21.59178 L 57.96387,0"/><path fill="#007e32" d="M 27.29492,56.93358 L 33.24219,56.93358 L 39.0918,72.4414 L 39.16016,72.4414 L 45.10742,56.93358 L 50.68848,56.93358 L 40.92774,80.5957 L 36.74805,80.5957 L 27.29492,56.93358"/><path fill="#007e32" d="M 53.16406,56.93358 L 62.31445,56.93358 C 67.16309,56.93358 71.24024,58.60351 71.24024,64.1162 C 71.24024,67.42675 69.47266,70 66.13281,70.60546 L 72.14356,80.5957 L 65.89356,80.5957 L 60.94727,71.13768 L 58.37403,71.13768 L 58.37403,80.5957 L 53.16406,80.5957 L 53.16406,56.93358 z M 58.37403,66.72362 L 61.4502,66.72362 C 63.35449,66.72362 65.8252,66.66015 65.8252,64.08691 C 65.8252,61.71386 63.69141,61.34277 61.78711,61.34277 L 58.37403,61.34277 L 58.37403,66.72362"/><path fill="#007e32" d="M 74.81445,56.93358 L 83.97949,56.93358 C 88.823244,56.93358 92.900392,58.60351 92.900392,64.1162 C 92.900392,67.42675 91.132814,70 87.788088,70.60546 L 93.803713,80.5957 L 87.553713,80.5957 L 82.60742,71.13768 L 80.0293,71.13768 L 80.0293,80.5957 L 74.81445,80.5957 L 74.81445,56.93358 z M 80.0293,66.72362 L 83.10547,66.72362 C 85.00977,66.72362 87.490237,66.66015 87.490237,64.08691 C 87.490237,61.71386 85.34668,61.34277 83.44238,61.34277 L 80.0293,61.34277 L 80.0293,66.72362"/></svg>';
const footer = (label) =>
  `<a class="source" href="https://www.vrr.de/" target="_blank" rel="noopener noreferrer">${VRR_LOGO}<span>${label} vrr.de</span></a>`;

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
    return `<style>${STYLE}</style><ha-card>${header}<div class="list">${body}</div>${footer(this._t("source"))}</ha-card>`;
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
  .source { display:flex; align-items:center; justify-content:flex-end; gap:5px; padding:4px 12px 8px; font-size:.7em; color: var(--secondary-text-color); text-decoration:none; }
  .source svg { height:14px; width:auto; }
  .source:hover span { text-decoration: underline; }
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

/* ------------------------------------------------------------------------------
 * Leave card: "leave in 4 min" for the next departure you can still catch.
 * ---------------------------------------------------------------------------- */

const TL = {
  de: {
    leave_in: (n) => `In ${n} Min. los`, leave_now: "Jetzt los!", at: "ab", walk: (n) => `${n} Min. Fußweg`,
    then: "Danach", none: "Keine erreichbare Abfahrt", unavailable: "Nicht verfügbar", cancelled: "fällt aus",
    platform: "Gl.", stop: "Steig", changed: "statt", stale: "Stand", source: "Quelle", min: "Min.",
  },
  en: {
    leave_in: (n) => `Leave in ${n} min`, leave_now: "Leave now!", at: "at", walk: (n) => `${n} min walk`,
    then: "Then", none: "No reachable departure", unavailable: "Unavailable", cancelled: "cancelled",
    platform: "Pl.", stop: "Bay", changed: "instead of", stale: "As of", source: "Source", min: "min",
  },
};

const lineBadge = (d, cls = "") => {
  const s = PRODUCT_STYLE[d.product] || PRODUCT_STYLE.other;
  return `<span class="badge ${s.shape} ${cls}" style="background:${s.bg};color:${s.fg};${
    s.border ? `box-shadow: inset 0 0 0 2px ${s.border};` : ""
  }">${esc(d.line)}</span>`;
};

class VrrLeaveCard extends VrrLiveCard {
  static getStubConfig(hass) {
    return VrrLiveCard.getStubConfig(hass);
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "entity", required: true, selector: { entity: { filter: { integration: "vrr_live", domain: "sensor" } } } },
        { name: "title", selector: { text: {} } },
        {
          type: "grid",
          name: "",
          schema: [
            { name: "walk_time", selector: { number: { min: 0, max: 60, mode: "box", unit_of_measurement: "min" } } },
            { name: "warn_at", selector: { number: { min: 0, max: 30, mode: "box", unit_of_measurement: "min" } } },
            { name: "show_next", selector: { number: { min: 0, max: 5, mode: "box" } } },
            { name: "hide_header", selector: { boolean: {} } },
          ],
        },
      ],
      // HA passes localize, not hass, here; it sets <html lang> to the UI language.
      computeLabel: (s) => {
        const de = (document.documentElement.lang || "en").startsWith("de");
        const labels = de
          ? { title: "Titel", walk_time: "Fußweg (Min.)", warn_at: "Gelb ab (Min. vorher)", show_next: "Weitere Abfahrten", hide_header: "Kopfzeile ausblenden" }
          : { title: "Title", walk_time: "Walk time (min)", warn_at: "Amber from (min before)", show_next: "Further departures", hide_header: "Hide header" };
        return labels[s.name];
      },
      computeHelper: (s) => {
        const de = (document.documentElement.lang || "en").startsWith("de");
        if (s.name !== "walk_time") return undefined;
        return de ? "Leer = Fußweg aus den Optionen des Eintrags" : "Empty = walking time from the entry's options";
      },
    };
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error("entity is required");
    this._config = { warn_at: 3, show_next: 2, ...config };
    this._html = null;
    this._render();
  }

  connectedCallback() {
    clearInterval(this._timer);
    // Seconds matter here: "leave now" should not lag behind by 15 s.
    this._timer = setInterval(() => this._render(), 5000);
    this._render();
  }

  getCardSize() {
    return 3;
  }

  _t(key) {
    return (TL[this._lang()] || TL.en)[key];
  }

  _build() {
    const cfg = this._config;
    const st = this._hass.states[cfg.entity];
    const a = st?.attributes || {};
    const title = cfg.title ?? a.stop_name ?? a.friendly_name ?? cfg.entity;
    const sensorWalk = Math.max(Number(a.offset) || 0, 0);
    const walk = Number.isFinite(Number(cfg.walk_time)) && cfg.walk_time !== "" && cfg.walk_time != null
      ? Math.max(Number(cfg.walk_time), 0)
      : sensorWalk;

    let body;
    let level = "idle";
    let stale = "";
    if (!st || st.state === "unavailable" || !Array.isArray(a.departures)) {
      body = `<div class="empty">${this._t("unavailable")}</div>`;
    } else {
      const now = Date.now();
      const deps = a.departures
        .filter((d) => d && typeof d === "object")
        .map((d) => ({ ...d, leave: (Date.parse(d.time) - now) / 1000 - walk * 60 }))
        .filter((d) => Number.isFinite(d.leave) && d.leave >= 0);
      const running = deps.filter((d) => !d.cancelled);
      const next = running[0];

      if (!next) {
        body = `<div class="empty">${this._t("none")}</div>`;
      } else {
        const mins = Math.floor(next.leave / 60);
        level = mins <= 0 ? "now" : mins <= (Number(cfg.warn_at) || 0) ? "soon" : "ok";
        const big = mins <= 0 ? this._t("leave_now") : this._t("leave_in")(mins);

        const plat = cleanPlatform(next.platform);
        const platLabel = this._t(ROAD.has(next.product) ? "stop" : "platform");
        const bits = [`${this._t("at")} ${this._clock(next.time)}`];
        if (next.delay > 0) bits.push(`<span class="late">+${next.delay}</span>`);
        if (plat) {
          bits.push(
            `<span class="${next.platform_changed ? "changed" : ""}">${esc(/^\d/.test(plat) ? `${platLabel} ${plat}` : plat)}${
              next.platform_changed && next.planned_platform
                ? ` ${this._t("changed")} ${esc(cleanPlatform(next.planned_platform))}`
                : ""
            }</span>`
          );
        }
        if (walk) bits.push(this._t("walk")(walk));

        // A cancelled departure we would otherwise have taken deserves a mention.
        const skipped = deps.filter((d) => d.cancelled && d.leave < next.leave);
        const warn = skipped.length
          ? `<div class="warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${skipped
              .map((d) => `${esc(d.line)} ${this._clock(d.time)} ${this._t("cancelled")}`)
              .join(" · ")}</div>`
          : next.delay_reason
            ? `<div class="warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${esc(next.delay_reason)}</div>`
            : "";

        const later = running.slice(1, 1 + (Number(cfg.show_next) || 0));
        const thenRow = later.length
          ? `<div class="then"><span class="then-label">${this._t("then")}</span>${later
              .map(
                (d) =>
                  `<span class="opt">${lineBadge(d, "small")}<span>${Math.floor(d.leave / 60)}<small> ${this._t("min")}</small></span></span>`
              )
              .join("")}</div>`
          : "";

        body = `
          <div class="hero">
            <div class="big">${big}</div>
            <div class="what">${lineBadge(next)}<span class="dest"><span class="arrow">→</span> ${esc(next.destination)}</span></div>
            <div class="meta">${bits.join(" · ")}</div>
            ${warn}
          </div>
          ${thenRow}`;
      }

      const fetched = Date.parse(a.fetched_at);
      if (Number.isFinite(fetched) && now - fetched > 3 * 60000) {
        stale = `<div class="stale"><ha-icon icon="mdi:cloud-alert"></ha-icon>${this._t("stale")} ${this._clock(a.fetched_at)}</div>`;
      }
    }

    const header = cfg.hide_header
      ? stale
      : `<div class="header"><ha-icon icon="mdi:walk"></ha-icon><div><div>${esc(title)}</div>${stale}</div></div>`;
    return `<style>${LEAVE_STYLE}</style><ha-card class="lvl-${level}">${header}${body}${footer(this._t("source"))}</ha-card>`;
  }
}

const LEAVE_STYLE = `
  ${STYLE}
  ha-card { --lvl: var(--secondary-text-color); }
  ha-card.lvl-ok { --lvl: var(--success-color, #2e7d32); }
  ha-card.lvl-soon { --lvl: var(--warning-color, #f39200); }
  ha-card.lvl-now { --lvl: var(--error-color, #db4437); }
  .hero { margin: 4px 12px 8px; padding: 14px 16px; border-radius: 12px;
          background: color-mix(in srgb, var(--lvl) 14%, transparent);
          border-left: 5px solid var(--lvl); }
  .big { font-size: 2em; font-weight: 700; line-height: 1.1; color: var(--lvl); font-variant-numeric: tabular-nums; }
  .lvl-now .big { animation: pulse 1.2s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: .55; } }
  @media (prefers-reduced-motion: reduce) { .lvl-now .big { animation: none; } }
  .what { display:flex; align-items:center; gap:8px; margin-top:10px; min-width:0; }
  .what .dest { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
  .meta { margin-top:4px; font-size:.85em; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
  .meta .changed { color: var(--warning-color, #f39200); font-weight:700; }
  .warn { display:flex; gap:4px; align-items:center; margin-top:6px; font-size:.8em; color: var(--warning-color, #f39200); }
  .warn ha-icon { --mdc-icon-size:16px; flex:none; }
  .then { display:flex; flex-wrap:wrap; align-items:center; gap:6px 14px; padding: 2px 16px 6px; font-size:.9em; }
  .then-label { color: var(--secondary-text-color); font-size:.85em; }
  .opt { display:inline-flex; align-items:center; gap:6px; font-weight:600; font-variant-numeric: tabular-nums; }
  .opt small { font-weight:400; color: var(--secondary-text-color); }
  .badge.small { min-width:34px; height:20px; font-size:.75em; }
  .stale { padding: 0 16px; }
`;

/* ------------------------------------------------------------------------------
 * Trip planner card: fixed start stop, destination with suggestions, favourites.
 * ---------------------------------------------------------------------------- */

const TT = {
  de: {
    title: "Fahrt planen", from: "ab", to: "Ziel: Adresse, Haltestelle oder Ort", now: "Jetzt", dep: "Abfahrt", arr: "Ankunft",
    search: "Suchen", searching: "Suche Verbindungen …", none: "Keine Verbindung gefunden", min: "Min.",
    transfers: (n) => (n === 0 ? "direkt" : n === 1 ? "1 Umstieg" : `${n} Umstiege`),
    walk: "Fußweg", platform: "Gl.", stop: "Steig", cancelled: "Fällt aus", tight: "knapper Umstieg",
    towards: "Richtung", later: "Später", arrdelay: "Ankunft", noorigin: "Start fehlt: entity oder origin setzen", source: "Quelle",
    types: { stop: "mdi:bus-stop", address: "mdi:home-outline", street: "mdi:road-variant", poi: "mdi:map-marker-star-outline", locality: "mdi:city-variant-outline" },
  },
  en: {
    title: "Plan a trip", from: "from", to: "To: address, stop or place", now: "Now", dep: "Depart", arr: "Arrive",
    search: "Search", searching: "Searching connections …", none: "No connection found", min: "min",
    transfers: (n) => (n === 0 ? "direct" : n === 1 ? "1 change" : `${n} changes`),
    walk: "Walk", platform: "Pl.", stop: "Bay", cancelled: "Cancelled", tight: "tight change",
    towards: "towards", later: "Later", arrdelay: "Arrival", noorigin: "No start: set entity or origin", source: "Source",
    types: { stop: "mdi:bus-stop", address: "mdi:home-outline", street: "mdi:road-variant", poi: "mdi:map-marker-star-outline", locality: "mdi:city-variant-outline" },
  },
};

class VrrTripCard extends HTMLElement {
  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(
      (e) => e.startsWith("sensor.") && hass.states[e].attributes.stop_id && Array.isArray(hass.states[e].attributes.departures)
    );
    return { entity: entity || "", favorites: [] };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "entity", selector: { entity: { filter: { integration: "vrr_live", domain: "sensor" } } } },
        { name: "title", selector: { text: {} } },
        { name: "results", selector: { number: { min: 1, max: 8, mode: "box" } } },
        { name: "favorites", selector: { object: {} } },
      ],
    };
  }

  setConfig(config) {
    if (!config || (!config.entity && !config.origin)) throw new Error("entity or origin is required");
    if (config.favorites && !Array.isArray(config.favorites)) throw new Error("favorites must be a list");
    this._config = { results: 4, favorites: [], ...config };
    this._state = this._state || { dest: null, mode: "now", time: "", journeys: null, open: -1, busy: false, error: "", label: "" };
    this._built = false;
    this._build();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || !this._built) this._build();
    else this._renderHeader();
  }

  getCardSize() {
    return 3 + (this._state?.journeys?.length || 0) * 2;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _t(key) {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
    return (TT[lang] || TT.en)[key];
  }

  _origin() {
    const cfg = this._config;
    if (cfg.origin) return cfg.origin;
    return cfg.entity;
  }

  _originName() {
    const st = this._config.entity && this._hass?.states[this._config.entity];
    return st?.attributes?.stop_name || this._config.origin || "";
  }

  _clock(value) {
    const dt = new Date(value);
    if (!Number.isFinite(dt.getTime())) return "";
    const opts = { hour: "2-digit", minute: "2-digit" };
    if (this._hass?.locale?.time_zone === "server" && this._hass?.config?.time_zone) opts.timeZone = this._hass.config.time_zone;
    try {
      return dt.toLocaleTimeString(this._hass?.locale?.language || undefined, opts);
    } catch (e) {
      return dt.toISOString().slice(11, 16);
    }
  }

  // -- static shell (built once, so typing is never interrupted) -------------
  _build() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const favs = (this._config.favorites || [])
      .map(
        (f, i) =>
          `<button class="fav" data-i="${i}"><ha-icon icon="${esc(f.icon || "mdi:star-outline")}"></ha-icon>${esc(f.name || f.destination)}</button>`
      )
      .join("");
    this.shadowRoot.innerHTML = `
      <style>${STYLE}${TRIP_STYLE}</style>
      <ha-card>
        <div class="header"><ha-icon icon="mdi:map-search-outline"></ha-icon><div><div class="title"></div><div class="sub"></div></div></div>
        ${favs ? `<div class="favs">${favs}</div>` : ""}
        <div class="form">
          <div class="field">
            <input class="dest" type="text" autocomplete="off" placeholder="${esc(this._t("to"))}" />
            <div class="suggest" hidden></div>
          </div>
          <div class="when">
            <select class="mode">
              <option value="now">${this._t("now")}</option>
              <option value="dep">${this._t("dep")}</option>
              <option value="arr">${this._t("arr")}</option>
            </select>
            <input class="time" type="time" hidden />
            <button class="go"><ha-icon icon="mdi:magnify"></ha-icon>${this._t("search")}</button>
          </div>
        </div>
        <div class="status"></div>
        <div class="results"></div>
        ${footer(this._t("source"))}
      </ha-card>`;
    const $ = (s) => this.shadowRoot.querySelector(s);
    this._el = { input: $(".dest"), suggest: $(".suggest"), mode: $(".mode"), time: $(".time"), status: $(".status"), results: $(".results") };

    this._el.input.value = this._state.label || "";
    this._el.mode.value = this._state.mode;
    this._el.time.value = this._state.time;
    this._el.time.hidden = this._state.mode === "now";

    this._el.input.addEventListener("input", () => {
      this._state.dest = null;
      this._state.label = this._el.input.value;
      clearTimeout(this._debounce);
      this._debounce = setTimeout(() => this._suggest(), 350);
    });
    this._el.input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        this._hideSuggest();
        this._plan();
      } else if (ev.key === "Escape") this._hideSuggest();
    });
    this._el.input.addEventListener("blur", () => setTimeout(() => this._hideSuggest(), 200));
    this._el.mode.addEventListener("change", () => {
      this._state.mode = this._el.mode.value;
      this._el.time.hidden = this._state.mode === "now";
      if (this._state.mode !== "now" && !this._el.time.value) {
        this._el.time.value = new Date(Date.now() + 15 * 60000).toTimeString().slice(0, 5);
      }
      this._state.time = this._el.time.value;
    });
    this._el.time.addEventListener("change", () => (this._state.time = this._el.time.value));
    $(".go").addEventListener("click", () => this._plan());
    this.shadowRoot.querySelectorAll(".fav").forEach((b) =>
      b.addEventListener("click", () => {
        const f = this._config.favorites[Number(b.dataset.i)];
        this._state.dest = { id: f.destination, name: f.name || f.destination };
        this._state.label = f.name || f.destination;
        this._el.input.value = this._state.label;
        this._plan();
      })
    );
    this._el.results.addEventListener("click", (ev) => {
      const row = ev.target.closest(".journey");
      if (row) {
        const i = Number(row.dataset.i);
        this._state.open = this._state.open === i ? -1 : i;
        this._renderResults();
      } else if (ev.target.closest(".later")) this._later();
    });
    this._built = true;
    this._renderHeader();
    this._renderResults();
  }

  _renderHeader() {
    if (!this._built) return;
    const root = this.shadowRoot;
    root.querySelector(".title").textContent = this._config.title || this._t("title");
    const name = this._originName();
    root.querySelector(".sub").textContent = name ? `${this._t("from")} ${name}` : this._t("noorigin");
  }

  // -- backend calls ------------------------------------------------------------
  async _call(service, data) {
    const res = await this._hass.callWS({
      type: "call_service",
      domain: "vrr_live",
      service,
      service_data: data,
      return_response: true,
    });
    return res.response;
  }

  async _suggest() {
    const q = this._el.input.value.trim();
    if (q.length < 3) return this._hideSuggest();
    const ticket = (this._ticket = (this._ticket || 0) + 1);
    let locs = [];
    try {
      locs = (await this._call("search_location", { query: q, limit: 8 })).locations || [];
    } catch (e) {
      return;
    }
    if (ticket !== this._ticket || this._el.input.value.trim() !== q) return; // outdated
    const types = this._t("types");
    this._el.suggest.innerHTML = locs
      .map(
        (l, i) =>
          `<div class="opt" data-i="${i}"><ha-icon icon="${types[l.type] || "mdi:map-marker"}"></ha-icon><span>${esc(l.name)}</span></div>`
      )
      .join("");
    this._el.suggest.hidden = !locs.length;
    this._el.suggest.querySelectorAll(".opt").forEach((o) =>
      o.addEventListener("mousedown", (ev) => {
        ev.preventDefault();
        const l = locs[Number(o.dataset.i)];
        this._state.dest = { id: l.id, name: l.name };
        this._state.label = l.name;
        this._el.input.value = l.name;
        this._hideSuggest();
        this._plan();
      })
    );
  }

  _hideSuggest() {
    if (this._el?.suggest) this._el.suggest.hidden = true;
  }

  _timeParam() {
    if (this._state.mode === "now" || !this._state.time) return {};
    const [h, m] = this._state.time.split(":").map(Number);
    const d = new Date();
    d.setHours(h, m, 0, 0);
    // A departure time that already passed today most likely means tomorrow.
    if (this._state.mode === "dep" && d.getTime() < Date.now() - 30 * 60000) d.setDate(d.getDate() + 1);
    const pad = (n) => String(n).padStart(2, "0");
    return {
      time: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(h)}:${pad(m)}:00`,
      arrive_by: this._state.mode === "arr",
    };
  }

  async _plan(extra = {}) {
    const destination = this._state.dest?.id || this._el.input.value.trim();
    if (!destination || this._state.busy) return;
    this._state.busy = true;
    this._state.error = "";
    this._el.status.innerHTML = `<div class="busy"><ha-icon icon="mdi:timer-sand"></ha-icon>${this._t("searching")}</div>`;
    try {
      const res = await this._call("plan_trip", {
        origin: this._origin(),
        destination,
        results: Number(this._config.results) || 4,
        ...this._timeParam(),
        ...extra,
      });
      const add = extra.time ? (this._state.journeys || []) : [];
      const seen = new Set(add.map((j) => j.departure + j.arrival));
      this._state.journeys = add.concat((res.journeys || []).filter((j) => !seen.has(j.departure + j.arrival)));
      this._state.destName = res.destination?.name;
      if (!extra.time) this._state.open = -1;
      this._el.status.innerHTML = "";
    } catch (e) {
      this._state.error = e?.message || String(e);
      this._el.status.innerHTML = `<div class="err"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${esc(this._state.error)}</div>`;
    } finally {
      this._state.busy = false;
      this._renderResults();
    }
  }

  _later() {
    const last = (this._state.journeys || []).slice(-1)[0];
    if (!last?.departure) return;
    const d = new Date(Date.parse(last.departure) + 60000);
    const pad = (n) => String(n).padStart(2, "0");
    this._plan({
      time: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:00`,
      arrive_by: false,
    });
  }

  // -- results ----------------------------------------------------------------------
  _badge(leg) {
    const s = PRODUCT_STYLE[leg.mode] || PRODUCT_STYLE.other;
    return `<span class="badge ${s.shape}" style="background:${s.bg};color:${s.fg};${
      s.border ? `box-shadow: inset 0 0 0 2px ${s.border};` : ""
    }">${esc(leg.line || "?")}</span>`;
  }

  _delay(n) {
    return Number.isFinite(n) && n !== 0 ? `<span class="delay ${n > 0 ? "late" : "early"}">${n > 0 ? "+" : ""}${n}</span>` : "";
  }

  _plat(leg, which) {
    const p = cleanPlatform(which === "from" ? leg.origin_platform : leg.destination_platform);
    if (!p) return "";
    const label = this._t(ROAD.has(leg.mode) ? "stop" : "platform");
    return `<span class="plat">${esc(/^\d/.test(p) ? `${label} ${p}` : p)}</span>`;
  }

  _renderResults() {
    if (!this._built) return;
    const js = this._state.journeys;
    if (!js) return (this._el.results.innerHTML = "");
    if (!js.length) return (this._el.results.innerHTML = `<div class="empty">${this._t("none")}</div>`);

    const now = Date.now();
    const rows = js
      .map((j, i) => {
        const chips = j.legs
          .map((l) =>
            l.mode === "walk"
              ? `<span class="walk"><ha-icon icon="mdi:walk"></ha-icon>${l.duration}</span>`
              : this._badge(l)
          )
          .join(`<span class="sep">›</span>`);
        const first = j.legs.find((l) => l.mode !== "walk") || j.legs[0];
        const inMin = Math.round((Date.parse(j.departure) - now) / 60000);
        const warn = [
          j.cancelled ? `<span class="tag bad">${this._t("cancelled")}</span>` : "",
          j.tight_transfers?.length ? `<span class="tag warn">${this._t("tight")}</span>` : "",
          j.max_delay > 0 ? `<span class="tag bad">${this._t("arrdelay")} +${j.max_delay}</span>` : "",
        ].join("");
        const detail = this._state.open === i ? this._detail(j) : "";
        return `
          <div class="journey ${j.cancelled ? "is-cancelled" : ""} ${this._state.open === i ? "open" : ""}" data-i="${i}">
            <div class="jtop">
              <div class="jtime">${this._clock(j.departure)} – ${this._clock(j.arrival)}</div>
              <div class="jmeta">${j.duration ?? "?"} ${this._t("min")} · ${this._t("transfers")(j.interchanges)}</div>
            </div>
            <div class="jlegs">${chips}</div>
            <div class="jsub">
              ${first.mode !== "walk" ? `${this._clock(first.departure)} ${this._delay(first.departure_delay)} ${esc(first.line || "")} ${this._t("towards")} ${esc(first.direction || "")} ${this._plat(first, "from")}` : ""}
              ${Number.isFinite(inMin) && inMin >= 0 && inMin < 120 ? `<span class="in">${inMin === 0 ? this._t("now").toLowerCase() : `in ${inMin} ${this._t("min")}`}</span>` : ""}
              ${warn}
            </div>
            ${detail}
          </div>`;
      })
      .join("");
    this._el.results.innerHTML = `${rows}<button class="later">${this._t("later")} <ha-icon icon="mdi:chevron-down"></ha-icon></button>`;
  }

  _detail(j) {
    return `<div class="detail">${j.legs
      .map((l) => {
        if (l.mode === "walk") {
          return `<div class="leg walkleg"><div class="lt"></div><div class="lb"><ha-icon icon="mdi:walk"></ha-icon>${l.duration} ${this._t("min")} ${this._t("walk")}${
            l.destination ? ` → ${esc(l.destination)}` : ""
          }</div></div>`;
        }
        const tight = j.tight_transfers?.includes(l.origin);
        const notes = (l.infos || []).slice(0, 1).map((t) => `<div class="note">${esc(t)}</div>`).join("");
        return `
          <div class="leg ${l.cancelled ? "is-cancelled" : ""}">
            <div class="lt">${this._clock(l.departure)} ${this._delay(l.departure_delay)}</div>
            <div class="lb"><b>${esc(l.origin)}</b> ${this._plat(l, "from")} ${tight ? `<span class="tag warn">${this._t("tight")}</span>` : ""}</div>
            <div class="lt"></div>
            <div class="lb ride">${this._badge(l)} ${this._t("towards")} ${esc(l.direction || "")} · ${l.duration} ${this._t("min")}
              ${l.cancelled ? `<span class="tag bad">${this._t("cancelled")}</span>` : ""}${notes}</div>
            <div class="lt">${this._clock(l.arrival)} ${this._delay(l.arrival_delay)}</div>
            <div class="lb"><b>${esc(l.destination)}</b> ${this._plat(l, "to")}</div>
          </div>`;
      })
      .join("")}</div>`;
  }
}

const TRIP_STYLE = `
  .title { font-weight:600; }
  .favs { display:flex; flex-wrap:wrap; gap:6px; padding:0 16px 8px; }
  .fav { display:inline-flex; align-items:center; gap:4px; border:1px solid var(--divider-color); background:none;
         color: var(--primary-text-color); border-radius:16px; padding:4px 10px; font: inherit; font-size:.85em; cursor:pointer; }
  .fav ha-icon { --mdc-icon-size:16px; color: var(--primary-color); }
  .form { padding:0 16px 8px; display:flex; flex-direction:column; gap:8px; }
  .field { position:relative; }
  input, select { box-sizing:border-box; font: inherit; color: var(--primary-text-color);
                  background: var(--card-background-color, transparent); border:1px solid var(--divider-color);
                  border-radius:8px; padding:8px 10px; }
  .dest { width:100%; }
  .suggest { position:absolute; z-index:5; left:0; right:0; top:100%; margin-top:2px; max-height:260px; overflow:auto;
             background: var(--card-background-color, #fff); border:1px solid var(--divider-color); border-radius:8px;
             box-shadow: 0 4px 12px rgba(0,0,0,.15); }
  .opt { display:flex; gap:8px; align-items:center; padding:8px 10px; cursor:pointer; }
  .opt:hover { background: var(--secondary-background-color); }
  .opt ha-icon { --mdc-icon-size:18px; color: var(--secondary-text-color); flex:none; }
  .when { display:flex; gap:8px; align-items:center; }
  .go { margin-left:auto; display:inline-flex; align-items:center; gap:4px; border:none; border-radius:8px; padding:8px 14px;
        background: var(--primary-color); color: var(--text-primary-color, #fff); font: inherit; cursor:pointer; }
  .go ha-icon { --mdc-icon-size:18px; }
  .status .busy, .status .err { display:flex; gap:6px; align-items:center; padding:4px 16px 8px; font-size:.9em; color: var(--secondary-text-color); }
  .status .err { color: var(--error-color, #db4437); }
  .results { padding:0 8px 8px; }
  .journey { padding:10px 8px; border-top:1px solid var(--divider-color); cursor:pointer; }
  .journey.open { background: var(--secondary-background-color); border-radius:8px; }
  .jtop { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
  .jtime { font-weight:700; font-size:1.05em; font-variant-numeric: tabular-nums; }
  .jmeta { font-size:.85em; color: var(--secondary-text-color); white-space:nowrap; }
  .jlegs { display:flex; flex-wrap:wrap; align-items:center; gap:4px; margin:6px 0 4px; }
  .jlegs .badge { min-width:36px; height:22px; font-size:.8em; }
  .sep { color: var(--secondary-text-color); }
  .walk { display:inline-flex; align-items:center; font-size:.8em; color: var(--secondary-text-color); }
  .walk ha-icon { --mdc-icon-size:16px; }
  .jsub { font-size:.8em; color: var(--secondary-text-color); display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .in { font-weight:600; color: var(--primary-text-color); }
  .tag { font-size:.85em; font-weight:600; padding:0 6px; border-radius:8px; }
  .tag.bad { color: var(--error-color, #db4437); }
  .tag.warn { color: var(--warning-color, #f39200); }
  .early { color: var(--success-color, #2e7d32); }
  .is-cancelled .jtime, .is-cancelled .badge { text-decoration: line-through; opacity:.6; }
  .detail { margin-top:10px; display:flex; flex-direction:column; gap:10px; }
  .leg { display:grid; grid-template-columns: 70px 1fr; gap:2px 10px; font-size:.9em; }
  .lt { font-variant-numeric: tabular-nums; font-weight:600; text-align:right; }
  .lb { min-width:0; }
  .lb.ride { border-left:3px solid var(--divider-color); padding-left:8px; margin-left:-13px; color: var(--secondary-text-color);
             display:flex; flex-wrap:wrap; gap:4px; align-items:center; }
  .walkleg .lb { color: var(--secondary-text-color); display:flex; align-items:center; gap:4px; }
  .walkleg ha-icon { --mdc-icon-size:16px; }
  .plat { font-size:.85em; color: var(--secondary-text-color); white-space:nowrap; }
  .note { flex-basis:100%; font-size:.85em; color: var(--warning-color, #f39200); }
  .later { display:flex; align-items:center; gap:4px; margin:6px auto 0; border:none; background:none; cursor:pointer;
           color: var(--primary-color); font: inherit; }
`;

const CARDS = [
  [VrrLiveCard, {
    type: "vrr-live-card",
    name: "VRR Live",
    description: "Live departures for VRR stops (Rhein-Ruhr)",
    preview: true,
  }],
  [VrrLeaveCard, {
    type: "vrr-leave-card",
    name: "VRR Live – Losgehen",
    description: "When to leave for the next departure you can still catch",
    preview: true,
  }],
  [VrrTripCard, {
    type: "vrr-trip-card",
    name: "VRR Live – Fahrt planen",
    description: "Plan trips from a VRR stop: transfers, platforms, walking, real-time delays",
    preview: false,
  }],
];

// Home Assistant (2026.x) installs the scoped custom element registry polyfill in
// every browser; it replaces window.customElements with a new registry while app.js
// evaluates. Integration modules (add_extra_js_url) are imported in parallel with
// app.js, so this file can run first and would define its elements in the native
// registry, which HA no longer looks at ("Custom element doesn't exist").
// So on the HA page, wait until <home-assistant> is defined (the registry is final
// by then) and only then register, always against the current window.customElements.
function registerCards() {
  window.customCards = window.customCards || [];
  for (const [cls, info] of CARDS) {
    if (!customElements.get(info.type)) customElements.define(info.type, cls);
    if (!window.customCards.some((c) => c.type === info.type)) {
      window.customCards.push({ ...info, documentationURL: "https://github.com/skdot92/ha-vrr-live" });
    }
  }
}

if (document.querySelector("home-assistant") && !customElements.get("home-assistant")) {
  customElements.whenDefined("home-assistant").then(registerCards);
} else {
  registerCards();
}
console.info(`%c VRR-LIVE %c ${VERSION} `, "background:#7a1f6f;color:#fff", "background:#ddd;color:#000");
