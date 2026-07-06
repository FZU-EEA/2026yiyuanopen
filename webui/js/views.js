// ============================================================
// All feature views. Each export is a factory returning a view
// instance with { mount(el), unmount() }. Views subscribe to the
// store's granular events and patch/re-render; unmount() tears down
// every subscription + timer so switching tabs never leaks.
// ============================================================

import { store } from './store.js';
import { api, CAM_STREAM, CAM_SNAPSHOT, voiceData } from './api.js';
import {
  h, clear, toast, act, modal, toggle, slider,
  argbToCss, rgbArrToCss, rgbArrToHex, hexToRgbArr,
  fmtTime, ago, clockTime, devIcon, signalBars,
  sparkArea, ringSVG,
} from './ui.js';
import { ic, weatherIconName, devHue } from './icons.js';

// icon badge helper: a rounded tile holding an svg line-icon.
function iconBadge(name, on, size) { return h('div.ico-badge' + (on ? '.on' : ''), { html: ic(name, size || 20) }); }

// ---- base ----
class View {
  constructor() { this.subs = []; this.timers = []; this._tileSubs = []; this.el = null; }
  sub(ev, cb) { this.subs.push(store.on(ev, cb)); }            // persists for view lifetime
  every(ms, fn) { const id = setInterval(fn, ms); this.timers.push(id); return id; }
  tileSub(ev, cb) { this._tileSubs.push(store.on(ev, cb)); }    // cleared on every re-render
  // Mark the mount container so entrance animations play ONCE per tab
  // switch — data-driven re-renders must NOT replay them (otherwise the
  // backend's 5s telemetry tick makes the whole page "blink" forever).
  attach(el) {
    this.el = el;
    el.classList.add('anim');
    clearTimeout(this._animT);
    this._animT = setTimeout(() => el.classList.remove('anim'), 1100);
  }
  // tear down anything created during a render pass (timers + per-element subs)
  _resetEphemeral() {
    this.timers.forEach(clearInterval); this.timers = [];
    this._tileSubs.forEach(u => u()); this._tileSubs = [];
  }
  rerender() { this._resetEphemeral(); if (this.el) this.render(); }
  // coalesced re-render driver
  bindRender(events) {
    let scheduled = false;
    const run = () => { scheduled = false; this.rerender(); };
    const trigger = () => { if (!scheduled) { scheduled = true; requestAnimationFrame(run); } };
    events.forEach(ev => this.sub(ev, trigger));
  }
  mount(el) { this.attach(el); this.render(); }
  unmount() {
    this.subs.forEach(u => u()); this.subs = []; this._resetEphemeral();
    clearTimeout(this._animT);
    if (this.el) this.el.classList.remove('anim');
    this.el = null;
  }
  render() {}
}

const titleBar = (t, right) => h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between' } },
  [h('div.page-title', { text: t }), right || null]);

// Page header with subtitle + right-aligned summary pills.
// pills: [{ v, k, cls }]  cls = '' | 'accent' | 'good'
function pageHead(title, sub, pills) {
  return h('div.page-head', {}, [
    h('div', {}, [h('div.page-title', { text: title }), sub ? h('div.page-sub', { text: sub }) : null]),
    pills && pills.length ? h('div.head-pills', {}, pills.map(p =>
      h('div.head-pill' + (p.cls ? '.' + p.cls : ''), {}, [h('b', { text: String(p.v) }), h('span.hp-k', { text: p.k })]))) : null,
  ]);
}
// section title with an optional count badge
function sectionTitle(label, count) {
  return h('div.section-title', {}, [label, count != null ? h('span.st-count', { text: String(count) }) : null]);
}

// A titled dashboard card. `body` may be a node or an array of nodes.
function panel(title, body) {
  return h('div.card.panel', {}, [ title ? h('div.panel-h', { text: title }) : null, body ]);
}
// Wrap dashboard items so they flow into balanced columns on desktop.
function masonry(children) { return h('div.masonry', {}, children); }

// Is a device dimmable / continuous?
function isDimmable(d) { return (d.max ?? 0) > (d.min ?? 0); }
function devValueLabel(d) {
  if (d.valueLabel) return d.valueLabel;
  if (isDimmable(d)) return Math.round(d.value) + (d.unit || '');
  return d.on ? '开' : '关';
}

// =====================================================================
// HOME
// =====================================================================
export class HomeView extends View {
  constructor() { super(); }
  mount(el) {
    this.attach(el);
    // Structure-changing events → full re-render (rare).
    this.bindRender(['hello', 'favorites', 'scenes']);
    // High-frequency WS ticks → in-place patches, NO full re-render
    // (telemetry every ~5s, time_series_point per room per tick, music
    // progress, cost/usage minutes). Full re-renders here would make
    // the whole page visibly "refresh" forever.
    this.sub('telemetry',  () => this.patchTelemetry());
    this.sub('timeseries', () => this.scheduleChartPatch());
    this.sub('music',      () => this.patchMusic());
    this.sub('cost',       () => this.patchChips());
    this.sub('security',   () => this.patchChips());
    this.sub('family',     () => this.patchChips());
    this.sub('devices',    () => this.patchChips());   // tiles patch themselves
    this.sub('activity',   () => this.patchActivity());
    this.render();
  }

  // ---- in-place patchers (update content, keep DOM nodes) ----
  patchChips() {
    if (!this._chipsBox) return;
    clear(this._chipsBox);
    this.buildChips().forEach(c => c && this._chipsBox.appendChild(c));
  }
  patchTelemetry() {
    const w = store.telemetry && store.telemetry.weather;
    if (w && this._wxBox) { clear(this._wxBox); this.buildWx(w).forEach(n => this._wxBox.appendChild(n)); }
    if (w && this._aqiBox) { clear(this._aqiBox); const a = this.buildAqi(w); if (a) this._aqiBox.appendChild(a); }
    if (this._envBody) { clear(this._envBody); this.buildEnvRows().forEach(r => this._envBody.appendChild(r)); }
  }
  scheduleChartPatch() {
    // time_series_point arrives once per room per tick — coalesce.
    if (this._chartT) return;
    this._chartT = setTimeout(() => { this._chartT = null; this.patchChart(); }, 1200);
  }
  patchChart() {
    if (!this._chartBox) return;
    clear(this._chartBox);
    const c = this.buildChart(); if (c) this._chartBox.appendChild(c);
  }
  patchMusic() {
    if (!this._musicBox) return;
    // the progress ticker lives in this.timers — clear before rebuilding
    this.timers.forEach(clearInterval); this.timers = [];
    clear(this._musicBox);
    if (store.nowPlaying && store.nowPlaying.title) this._musicBox.appendChild(nowPlayingCard(this, true));
  }
  patchActivity() {
    if (!this._actBody) return;
    clear(this._actBody);
    this.buildActRows().forEach(r => this._actBody.appendChild(r));
  }
  unmount() { clearTimeout(this._chartT); this._chartT = null; super.unmount(); }

  // ---- hero builders (shared by render + patchers) ----
  buildWx(w) {
    return [
      h('div.wx-ic', { html: ic(weatherIconName(w.condition), 38) }),
      h('div', {}, [
        h('div.temp', { text: Math.round(w.temperature) + '°' }),
        h('div.cond', { text: (w.condition || '') + ' · 湿度 ' + Math.round(w.humidity) + '%' }),
      ]),
    ];
  }
  buildAqi(w) {
    if (!w) return null;
    return h('span.hero-aqi' + (w.aqi > 150 ? '.bad' : w.aqi > 75 ? '.warn' : ''),
      {}, [h('span', { html: ic('leaf', 13) }), `AQI ${w.aqi} ${w.aqiLabel || ''}`]);
  }
  buildChips() {
    const onCount = store.allDevices().filter(d => d.on).length;
    const modeNames = { disarm: '撤防', home: '在家', away: '离家', sleep: '睡眠' };
    const chip = (icon, hue, v, k) => h('div.stat-chip.' + hue, {}, [
      h('div.sc-ic', { html: ic(icon, 16) }),
      h('div', {}, [h('div.sc-v', { text: v }), h('div.sc-k', { text: k })]),
    ]);
    return [
      chip('shield', 'hue-green', modeNames[store.securityMode] || store.securityMode, '安防模式'),
      chip('bulb', 'hue-amber', onCount + ' 台', '设备开启'),
      store.cost ? chip('zap', 'hue-cyan', (store.cost.todayKwh ?? 0).toFixed(1) + ' kWh', '今日 ¥' + (store.cost.todayYuan ?? 0).toFixed(1)) : null,
      store.family.length ? chip('user', 'hue-violet', store.family.filter(f => f.present).length + '/' + store.family.length, '在家成员') : null,
    ];
  }
  // greeting + live weather + colored stat chips, in one gradient hero card
  hero() {
    const now = new Date();
    const hr = now.getHours();
    const greet = hr < 5 ? '夜深了' : hr < 11 ? '早上好' : hr < 13 ? '中午好' : hr < 18 ? '下午好' : '晚上好';
    const w = store.telemetry && store.telemetry.weather;
    // city comes from the backend's real-weather driver (IP-geolocated)
    const date = `${now.getMonth() + 1}月${now.getDate()}日 · 周${'日一二三四五六'[now.getDay()]}`
      + (w && w.city ? ' · ' + w.city : '');

    this._wxBox = h('div.hero-wx');
    if (w) this.buildWx(w).forEach(n => this._wxBox.appendChild(n));
    this._aqiBox = h('div');
    const a = this.buildAqi(w); if (a) this._aqiBox.appendChild(a);
    this._chipsBox = h('div.stat-chips');
    this.buildChips().forEach(c => c && this._chipsBox.appendChild(c));

    // gradient follows the time of day (morning/day/evening/night)
    const tod = hr < 5 ? 'night' : hr < 10 ? 'morning' : hr < 17 ? 'day' : hr < 20 ? 'evening' : 'night';
    return h('div.hero.hero-' + tod, {}, [
      h('div.hero-top', {}, [
        h('div', {}, [h('div.hero-greet', { text: greet }), h('div.hero-date', { text: date }), this._aqiBox]),
        this._wxBox,
      ]),
      this._chipsBox,
    ]);
  }
  render() {
    const el = this.el; clear(el);

    // ===== hero: greeting + weather + stat chips =====
    el.appendChild(this.hero());

    const m = masonry([]);

    // forecast strip (kept out of the hero so it stays clean)
    const w = store.telemetry && store.telemetry.weather;
    if (w && Array.isArray(w.forecast) && w.forecast.length) {
      const fc = h('div.forecast', { style: { marginTop: '0' } });
      w.forecast.forEach(d => fc.appendChild(h('div.fd', {}, [
        h('div', { text: d.label }),
        h('div', { style: { margin: '5px 0', color: 'var(--accent-2)' }, html: ic(weatherIconName(d.condition), 18) }),
        h('div.muted', { text: Math.round(d.high) + '° / ' + Math.round(d.low) + '°' }),
      ])));
      m.appendChild(panel('未来天气', fc));
    }

    // favorites
    const favs = (store.favorites || []).map(f => ({ f, d: store.device(f.deviceId) })).filter(x => x.d);
    if (favs.length) {
      const g = h('div.grid.mini');
      favs.forEach(({ f, d }) => g.appendChild(deviceTile(this, d, f.label)));
      m.appendChild(panel('收藏', g));
    }

    // scenes
    if (store.scenes.length) {
      const g = h('div.grid.cols2');
      store.scenes.forEach(s => g.appendChild(sceneTile(s)));
      m.appendChild(panel('场景', g));
    }

    // now playing (container patched in place on music ticks)
    this._musicBox = h('div');
    if (store.nowPlaying && store.nowPlaying.title) {
      this._musicBox.appendChild(nowPlayingCard(this, true));
      m.appendChild(panel('正在播放', this._musicBox));
    }

    // 24h energy area chart (container patched on time_series_point)
    this._chartBox = h('div');
    const chart = this.buildChart();
    if (chart) { this._chartBox.appendChild(chart); m.appendChild(panel('能耗趋势 · 24h', this._chartBox)); }

    // rooms telemetry (container patched on telemetry ticks)
    const rt = (store.telemetry && store.telemetry.rooms) || [];
    if (rt.length) {
      this._envBody = h('div');
      this.buildEnvRows().forEach(r => this._envBody.appendChild(r));
      m.appendChild(panel('环境', this._envBody));
    }

    // recent activity (container patched on activity_append)
    if (store.recentActivity.length) {
      this._actBody = h('div');
      this.buildActRows().forEach(r => this._actBody.appendChild(r));
      m.appendChild(panel('动态', this._actBody));
    }

    el.appendChild(m);
  }

  buildChart() {
    const ts = store.timeSeries || [];
    if (!ts.length) return null;
    const sum = new Map();
    ts.forEach(r => (r.powerW || []).forEach(p => sum.set(p.t, (sum.get(p.t) || 0) + p.v)));
    const series = [...sum.entries()].sort((a, b) => a[0] - b[0]).map(([t, v]) => ({ t, v }));
    if (series.length < 2) return null;
    const cur = Math.round(series[series.length - 1].v);
    const peak = Math.round(Math.max(...series.map(p => p.v)));
    return h('div', {}, [
      h('div', { style: { display: 'flex', alignItems: 'baseline', gap: '10px', marginBottom: '4px' } }, [
        h('span', { style: { fontSize: '26px', fontWeight: '800' }, text: cur }),
        h('span.muted', { text: 'W 当前 · 峰值 ' + peak + ' W' }),
      ]),
      h('div', { html: sparkArea(series, { color: '#0a6cff', id: 'pw' }) }),
    ]);
  }

  buildEnvRows() {
    const rt = (store.telemetry && store.telemetry.rooms) || [];
    const nameOf = id => (store.rooms.find(r => r.id === id) || {}).name || id;
    return rt.map(t => h('div.row', {}, [
      h('div', { html: ringSVG(t.comfortScore ?? 0, { size: 40 }), title: '舒适度' }),
      h('div.grow', {}, [h('div.title', { text: nameOf(t.roomId) }),
        h('div.sub', { text: 'PM2.5 ' + Math.round(t.pm25 || 0) + ' · CO₂ ' + Math.round(t.co2 || 0) + 'ppm' })]),
      h('div', { style: { textAlign: 'right' } }, [
        h('div', { style: { fontWeight: 700 }, text: Math.round(t.temperature) + '° · ' + Math.round(t.humidity) + '%' }),
        h('div.muted', { text: Math.round(t.powerW || 0) + ' W' }),
      ]),
    ]));
  }

  buildActRows() {
    return store.recentActivity.slice(0, 8).map(a => h('div.row', {}, [
      h('div.ico-badge', { html: actIcon(a.category) }),
      h('div.grow', {}, [h('div.title', { text: a.title }), h('div.sub', { text: a.subtitle || '' })]),
      h('div.muted', { style: { fontSize: '12px' }, text: ago(a.timestamp) }),
    ]));
  }
}
function metric(v, k, accent) {
  return h('div.metric', {}, [h('div', { class: 'v' + (accent ? ' accent' : '') }, [v]), h('div.k', { text: k })]);
}
function actIcon(cat) { return ic(({ device: 'bulb', scene: 'sparkles', automation: 'robot', system: 'info' })[cat] || 'activity'); }

// shared device tile (used on home favorites + devices page).
// `view` is the owning View so the per-device subscription is tracked
// and torn down on the next re-render (no leaks / no stale callbacks).
function deviceTile(view, d, labelOverride) {
  const hue = devHue(d.type);
  const tile = h('div.tile.' + hue + (d.on ? '.on' : ''));
  const sw = toggle(d.on, (next) => doToggle(d, sw), true);
  tile.appendChild(h('div.tile-top', {}, [
    h('div.ico-badge.' + hue + (d.on ? '.on' : ''), { html: devIcon(d.type) }),
    sw,
  ]));
  tile.appendChild(h('div.tile-name', { text: labelOverride || d.name }));
  tile.appendChild(h('div.tile-val', { text: devValueLabel(d) }));
  if (isDimmable(d)) {
    const sl = slider({
      min: d.min || 0, max: d.max || 100, step: 1, value: d.value,
      onCommit: (v) => act(() => api.setDeviceValue(d.id, v, true), '设置失败'),
    });
    tile.appendChild(sl);
  }
  // tapping the tile body (not the switch/slider) toggles
  tile.addEventListener('click', (e) => {
    if (e.target.closest('.switch') || e.target.closest('.slider')) return;
    doToggle(d, sw);
  });
  // live patch for this specific device (subscription owned by the view)
  view.tileSub('device:' + d.id, (nd) => {
    tile.classList.toggle('on', nd.on);
    tile.querySelector('.ico-badge').classList.toggle('on', nd.on);
    const inp = sw.querySelector('input'); inp.checked = nd.on; sw.classList.toggle('on', nd.on); sw.classList.remove('pending');
    const vl = tile.querySelector('.tile-val'); if (vl) vl.textContent = devValueLabel(nd);
    const sl = tile.querySelector('.slider'); if (sl && document.activeElement !== sl && sl._setValue) sl._setValue(nd.value);
    Object.assign(d, nd);
  });
  return tile;
}
function doToggle(d, sw) { sw.classList.add('pending'); act(() => api.toggleDevice(d.id), '切换失败'); }

function sceneIconName(id) {
  return ({ home: 'home', away: 'door', sleep: 'moon', movie: 'film', night: 'moon',
    morning: 'sunrise', leave: 'door', cinema: 'film' })[id] || 'sparkles';
}
function sceneTile(s) {
  const active = store.activeSceneId === s.id;
  const t = h('div.scene-tile' + (active ? '.active' : ''), {
    style: { '--sc': argbToCss(s.color) },
    onclick: () => { store.activeSceneId = s.id; act(() => api.activateScene(s.id).then(() => toast(s.name + ' 已激活', 'ok')), '激活失败'); },
  }, [
    h('div.scene-dot', { html: ic(sceneIconName(s.id), 18) }),
    h('div.scene-name', { text: s.name }),
  ]);
  return t;
}

// =====================================================================
// DEVICES
// =====================================================================
export class DevicesView extends View {
  mount(el) { this.attach(el);this.bindRender(['hello','rooms']); this.render(); }
  render() {
    const el = this.el; clear(el);
    const all = store.allDevices();
    const on = all.filter(d => d.on).length;
    el.appendChild(pageHead('设备', `${store.rooms.length} 个房间 · ${all.length} 台设备`, [
      { v: on, k: '开启', cls: 'accent' },
      { v: all.length - on, k: '关闭' },
    ]));
    if (!store.rooms.length) { el.appendChild(h('div.empty', { text: '暂无设备' })); return; }
    store.rooms.forEach(r => {
      if (!r.devices || !r.devices.length) return;
      const onN = r.devices.filter(d => d.on).length;
      el.appendChild(sectionTitle(r.name, onN ? onN + ' 开' : null));
      const g = h('div.grid.auto');
      r.devices.forEach(d => g.appendChild(deviceTile(this, d)));
      el.appendChild(g);
    });
  }
}

// =====================================================================
// LIGHTS (DSLamp / MQTT)
// =====================================================================
const LAMP_EFFECTS = ['static', 'rainbow_cycle', 'rainbow_chase', 'breath', 'off'];
const EFFECT_NAMES = { static: '常亮', rainbow_cycle: '彩虹循环', rainbow_chase: '彩虹追逐', breath: '呼吸', off: '关闭' };
export class LightsView extends View {
  mount(el) { this.attach(el);this.bindRender(['lamps']); store.refreshLamps(); this.render(); }
  render() {
    const el = this.el; clear(el);
    const status = store.lamps.status || '—';
    const lamps = store.lamps.lamps || [];
    const onN = lamps.filter(l => l.state && l.state.power).length;
    el.appendChild(pageHead('灯带', 'MQTT 智能灯带 · ' + (status === 'online' ? '已连接' : status), [
      { v: lamps.length, k: '灯具' },
      { v: onN, k: '点亮', cls: 'accent' },
    ]));
    if (!lamps.length) { el.appendChild(h('div.empty', { text: store.lamps.status === 'online' ? '未发现灯具' : 'MQTT 未连接 / 无灯具' })); return; }
    el.appendChild(masonry(lamps.map(l => this.lampCard(l))));
  }
  lampCard(l) {
    const st = l.state || {};
    const sfx = l.suffix;
    const card = h('div.card');
    card.appendChild(h('div.row', { style: { padding: '2px' } }, [
      iconBadge('sparkles', st.power),
      h('div.grow', {}, [h('div.title', { text: st.name || ('灯 ' + sfx) }),
        h('div.sub', { text: (st.online === false ? '离线' : '在线') + ' · ' + (EFFECT_NAMES[st.effect] || st.effect || '') })]),
      toggle(!!st.power, (next) => act(() => api.lampPower(sfx, next), '操作失败')),
    ]));
    // brightness
    card.appendChild(h('div.row', { style: { padding: '6px 2px' } }, [
      h('span.row-ic', { html: ic('sun', 18) }),
      h('div.grow', {}, [slider({ min: 0, max: 100, value: Math.round((st.brightness || 0) * 100),
        onCommit: (v) => act(() => api.lampBrightness(sfx, v / 100), '操作失败') })]),
    ]));
    // color + effect
    const colorInp = h('input.color-input', { type: 'color', value: rgbArrToHex(st.color || [255,255,255]) });
    colorInp.addEventListener('change', () => act(() => api.lampColor(sfx, hexToRgbArr(colorInp.value)), '操作失败'));
    const effSel = h('select.field', { style: { margin: 0, flex: 1 } },
      LAMP_EFFECTS.map(e => h('option', { value: e, text: EFFECT_NAMES[e] || e })));
    effSel.value = st.effect || 'static';
    effSel.addEventListener('change', () => act(() => api.lampEffect(sfx, effSel.value), '操作失败'));
    card.appendChild(h('div.row', { style: { padding: '6px 2px', gap: '10px' } }, [
      colorInp, effSel,
    ]));
    // strips (expandable)
    const strips = st.strips || [];
    if (strips.length) {
      const wrap = h('div', { style: { display: 'none', marginTop: '8px' } });
      strips.forEach((s, i) => wrap.appendChild(this.stripRow(sfx, i, s)));
      const btn = h('button.btn.sm.block', { text: '分段控制 (' + strips.length + ' 段) ▾' });
      btn.addEventListener('click', () => {
        const open = wrap.style.display === 'none';
        wrap.style.display = open ? 'block' : 'none';
        btn.textContent = '分段控制 (' + strips.length + ' 段) ' + (open ? '▴' : '▾');
      });
      card.appendChild(btn); card.appendChild(wrap);
    }
    return card;
  }
  stripRow(sfx, idx, s) {
    const colorInp = h('input.color-input', { type: 'color', value: rgbArrToHex(s.color || [255,255,255]) });
    colorInp.addEventListener('change', () => act(() => api.lampStrip(sfx, { strip: idx, rgb: hexToRgbArr(colorInp.value), effect: 'static' }), '操作失败'));
    return h('div.card.tight', { style: { background: 'var(--bg2)' } }, [
      h('div.row', { style: { padding: '2px' } }, [
        h('div.grow', { text: '段 ' + (idx + 1) }),
        colorInp,
        toggle(!!s.power, (next) => act(() => api.lampStrip(sfx, { strip: idx, power: next }), '操作失败'), true),
      ]),
      slider({ min: 0, max: 100, value: Math.round((s.brightness || 0) * 100),
        onCommit: (v) => act(() => api.lampStrip(sfx, { strip: idx, brightness: v / 100 }), '操作失败') }),
    ]);
  }
}

// =====================================================================
// XIAOMI (米家)
// =====================================================================
// 键名必须带 key_ 前缀,和后端驱动 REMOTE_KEYS / App 一致(否则报 unknown action)
const XIAOMI_KEYS = [
  { k: 'key_power', label: '电源' }, { k: 'key_home', label: '主页' },
  { k: 'key_back', label: '返回' }, { k: 'key_menu', label: '菜单' },
  { k: 'key_up', label: '▲' }, { k: 'key_down', label: '▼' },
  { k: 'key_left', label: '◀' }, { k: 'key_right', label: '▶' },
  { k: 'key_ok', label: 'OK' },
  { k: 'key_vol_up', label: '音量 +' }, { k: 'key_vol_down', label: '音量 -' },
];
export class XiaomiView extends View {
  mount(el) { this.attach(el);this.bindRender(['xiaomi']); store.refreshXiaomi(); this.render(); }
  render() {
    const el = this.el; clear(el);
    const devs = (store.xiaomi && store.xiaomi.devices) || [];
    const onN = devs.filter(d => d.on).length;
    el.appendChild(pageHead('米家', 'Xiaomi MIoT 设备', [
      { v: devs.length, k: '设备' },
      { v: onN, k: '开启', cls: 'accent' },
    ]));
    if (!devs.length) { el.appendChild(h('div.empty', { text: '未发现米家设备' })); return; }
    el.appendChild(masonry(devs.map(d => this.devCard(d))));
  }
  devCard(d) {
    const card = h('div.card');
    card.appendChild(h('div.row', { style: { padding: '2px' } }, [
      h('div.ico-badge' + (d.on ? '.on' : ''), { html: devIcon(d.type) }),
      h('div.grow', {}, [h('div.title', { text: d.name }), h('div.sub', { text: (d.type || '') + (d.valueLabel ? ' · ' + d.valueLabel : '') })]),
      toggle(!!d.on, (next) => act(() => api.xiaomiProp(d.did, 'power', next), '操作失败')),
    ]));
    if (typeof d.value === 'number' && d.value > 0 || d.valueLabel) {
      card.appendChild(slider({ min: 0, max: 100, value: Math.max(0, Math.min(100, d.value || 0)),
        onCommit: (v) => act(() => api.xiaomiProp(d.did, 'value', v), '操作失败') }));
    }
    if (d.remote) {
      const row = h('div.btn-row', { style: { marginTop: '10px' } });
      XIAOMI_KEYS.forEach(it => row.appendChild(h('button.btn.sm', { text: it.label, onclick: () => act(() => api.xiaomiAction(d.did, it.k), '不支持此按键') })));
      card.appendChild(row);
    }
    return card;
  }
}

// =====================================================================
// MEDIA
// =====================================================================
function nowPlayingCard(view, mini) {
  const np = store.nowPlaying || {};
  const card = h('div.card');
  const cover = h('div.cover', {
    style: { background: `linear-gradient(135deg, ${argbToCss(np.coverColor)}, rgba(0,0,0,.25)), ${argbToCss(np.coverColor)}` },
    html: ic('music', 26),
  });
  card.appendChild(h('div.row', { style: { padding: '2px', alignItems: 'center' } }, [
    cover,
    h('div.grow', {}, [
      h('div.title', { text: np.title || '未在播放' }),
      h('div.sub', { text: (np.artist || '') + (np.album ? ' · ' + np.album : '') }),
    ]),
  ]));
  // progress (advances locally between updates)
  const bar = h('div.progress', {}, [h('i')]);
  const fill = bar.querySelector('i');
  const tCur = h('span', { text: '0:00' }), tDur = h('span', { text: fmtTime(np.durationS) });
  card.appendChild(bar);
  card.appendChild(h('div.time-row', {}, [tCur, tDur]));

  const base = np.positionS || 0;
  const startedAt = Date.now() / 1000;
  const tick = () => {
    const cur = store.nowPlaying || {};
    const dur = cur.durationS || 1;
    let pos = cur.positionS || 0;
    if (cur.playing) pos = Math.min(dur, (cur.positionS || 0) + (Date.now() / 1000 - (cur._t || startedAt)));
    fill.style.width = Math.min(100, (pos / dur) * 100) + '%';
    tCur.textContent = fmtTime(pos);
    tDur.textContent = fmtTime(dur);
  };
  view.every(1000, tick); tick();

  const cmd = (c) => act(() => api.musicCommand(c), '操作失败');
  const playing = np.playing;
  card.appendChild(h('div.transport', {}, [
    h('div.tbtn', { html: ic('prev', 20), onclick: () => cmd('prev') }),
    h('div.tbtn.play', { html: ic(playing ? 'pause' : 'play', 24), onclick: () => cmd('toggle') }),
    h('div.tbtn', { html: ic('next', 20), onclick: () => cmd('next') }),
  ]));
  return card;
}
export class MediaView extends View {
  mount(el) { this.attach(el); this.sub('music', () => this.rerender()); this.sub('hello', () => this.rerender()); this.render(); }
  render() {
    this.timers.forEach(clearInterval); this.timers = [];
    const el = this.el; clear(el);
    el.appendChild(pageHead('音乐', '正在播放'));
    el.appendChild(h('div.media-center', {}, [this.immersive()]));
  }
  immersive() {
    const np = store.nowPlaying || {};
    const tint = argbToCss(np.coverColor) || '#3b82f6';
    const card = h('div.np-hero', { style: { '--np': tint } });
    card.appendChild(h('div.np-cover', { html: ic('music', 56) }));
    card.appendChild(h('div.np-title', { text: np.title || '未在播放' }));
    card.appendChild(h('div.np-artist', { text: (np.artist || '') + (np.album ? ' · ' + np.album : '') }));

    const bar = h('div.np-prog', {}, [h('i')]);
    const fill = bar.querySelector('i');
    const tCur = h('span', { text: '0:00' }), tDur = h('span', { text: fmtTime(np.durationS) });
    card.appendChild(bar);
    card.appendChild(h('div.np-time', {}, [tCur, tDur]));

    const startedAt = Date.now() / 1000;
    const tick = () => {
      const cur = store.nowPlaying || {};
      const dur = cur.durationS || 1;
      let pos = cur.positionS || 0;
      if (cur.playing) pos = Math.min(dur, (cur.positionS || 0) + (Date.now() / 1000 - startedAt));
      fill.style.width = Math.min(100, (pos / dur) * 100) + '%';
      tCur.textContent = fmtTime(pos); tDur.textContent = fmtTime(dur);
    };
    this.every(1000, tick); tick();

    const cmd = (c) => act(() => api.musicCommand(c), '操作失败');
    card.appendChild(h('div.np-transport', {}, [
      h('div.tbtn', { html: ic('prev', 22), onclick: () => cmd('prev') }),
      h('div.tbtn.play', { html: ic(np.playing ? 'pause' : 'play', 26), onclick: () => cmd('toggle') }),
      h('div.tbtn', { html: ic('next', 22), onclick: () => cmd('next') }),
    ]));
    return card;
  }
}

// =====================================================================
// SECURITY
// =====================================================================
const SEC_MODES = [
  { id: 'disarm', name: '撤防', ico: 'lock' }, { id: 'home', name: '在家', ico: 'home' },
  { id: 'away', name: '离家', ico: 'door' }, { id: 'sleep', name: '睡眠', ico: 'moon' },
];
export class SecurityView extends View {
  mount(el) { this.attach(el);this.bindRender(['hello','security','family','automations','motion']); this.render(); }
  render() {
    const el = this.el; clear(el);
    el.appendChild(titleBar('安防'));
    const m = masonry([]);

    // mode selector
    const g = h('div.grid.cols2');
    SEC_MODES.forEach(mode => {
      const active = store.securityMode === mode.id;
      g.appendChild(h('div.scene-tile.sec-mode' + (active ? '.active' : ''), {
        onclick: () => { store.securityMode = mode.id; act(() => api.setSecurityMode(mode.id).then(() => toast(mode.name, 'ok')), '设置失败'); this.rerender(); },
      }, [h('div.sec-ic', { html: ic(mode.ico, 24) }), h('div.scene-name', { text: mode.name })]));
    });
    m.appendChild(panel('安防模式', g));

    // family presence
    if (store.family.length) {
      const body = h('div');
      store.family.forEach(f => body.appendChild(h('div.row', {}, [
        h('div.ico-badge', { style: { background: argbToCss(f.avatarColor) }, text: (f.name || '?')[0] }),
        h('div.grow', {}, [h('div.title', { text: f.name }), h('div.sub', { text: (f.role || '') + ' · ' + (f.present ? '在家' : '外出') })]),
        toggle(!!f.present, (next) => act(() => api.setFamilyPresence(f.id, next), '操作失败')),
      ])));
      m.appendChild(panel('家庭成员', body));
    }

    // automations
    if (store.automations.length) {
      const body = h('div');
      store.automations.forEach(a => body.appendChild(h('div.row', {}, [
        h('div.ico-badge' + (a.enabled ? '.on' : ''), { html: ic(autoIcon(a.icon)) }),
        h('div.grow', {}, [h('div.title', { text: a.name }), h('div.sub', { text: a.trigger || a.description || '' })]),
        toggle(!!a.enabled, (next) => act(() => api.setAutomation(a.id, next), '操作失败')),
      ])));
      m.appendChild(panel('自动化', body));
    }

    // recent motion
    if (store.recentMotion.length) {
      const body = h('div');
      store.recentMotion.slice(0, 10).forEach(mv => body.appendChild(h('div.row', {}, [
        h('div.ico-badge', { html: ic(mv.kind === 'doorbell' ? 'bell' : (mv.kind === 'door_open' ? 'door' : 'activity')) }),
        h('div.grow', {}, [h('div.title', { text: (mv.zone || mv.room || '动作') }), h('div.sub', { text: kindName(mv.kind) })]),
        h('div.muted', { style: { fontSize: '12px' }, text: clockTime(mv.timestamp) }),
      ])));
      m.appendChild(panel('近期动静', body));
    }

    el.appendChild(m);
  }
}
function autoIcon(i) { return ({ alarm: 'alarm', motion: 'activity', sunset: 'moon', sunrise: 'sunrise', door: 'door', temp: 'thermo' })[i] || 'robot'; }
function kindName(k) { return ({ motion: '检测到运动', doorbell: '门铃', door_open: '门已打开' })[k] || k; }

// =====================================================================
// NETWORK (WiFi + Bluetooth)
// =====================================================================
export class NetworkView extends View {
  mount(el) {
    this.attach(el);
    this.wifiNets = []; this.btScanList = []; this.btPairedList = [];
    // re-render the whole page (header pills + panel) when status lands;
    // scan lists live on the instance so they survive the rebuild.
    this.sub('wifi', () => this.rerender());
    this.sub('bluetooth', () => this.rerender());
    store.refreshWifi(); store.refreshBluetooth();
    this.render();
  }
  render() {
    const el = this.el; clear(el);
    const w = store.wifi || {}, b = store.bt || {};
    el.appendChild(pageHead('网络', 'Wi-Fi 与蓝牙', [
      { v: w.ssid ? '已连' : '未连', k: 'Wi-Fi', cls: w.ssid ? 'good' : '' },
      { v: b.powered ? '开' : '关', k: '蓝牙', cls: b.powered ? 'good' : '' },
    ]));
    this.wifiCard = h('div');
    this.btCard = h('div');
    el.appendChild(masonry([ panel('Wi-Fi', this.wifiCard), panel('蓝牙', this.btCard) ]));
    this.renderWifi();
    this.renderBt();
  }
  renderWifi() {
    if (!this.wifiCard) return;
    const c = this.wifiCard; clear(c);
    const w = store.wifi || {};
    c.appendChild(h('div.row', { style: { padding: '2px' } }, [
      iconBadge('wifi', w.radio_on),
      h('div.grow', {}, [h('div.title', { text: w.ssid || (w.radio_on ? '未连接' : 'Wi-Fi 已关闭') }),
        h('div.sub', { text: w.ip ? 'IP ' + w.ip : '' })]),
      toggle(!!w.radio_on, (next) => act(() => api.wifiRadio(next).then(() => store.refreshWifi()), '操作失败')),
    ]));
    const actions = h('div.btn-row', { style: { marginTop: '8px' } });
    const scanBtn = h('button.btn.sm', { html: ic('search', 15) + ' 扫描' });
    scanBtn.addEventListener('click', async () => {
      scanBtn.innerHTML = '<span class="spin"></span> 扫描中';
      await act(async () => { const r = await api.wifiScan(); this.wifiNets = r.networks || []; }, '扫描失败');
      scanBtn.textContent = '🔍 扫描'; this.renderWifi();
    });
    actions.appendChild(scanBtn);
    if (w.ssid) actions.appendChild(h('button.btn.sm.danger', { text: '断开', onclick: () => act(() => api.wifiDisconnect().then(() => store.refreshWifi()), '操作失败') }));
    c.appendChild(actions);
    (this.wifiNets || []).forEach(n => {
      c.appendChild(h('div.row', {}, [
        signalBars(n.signal),
        h('div.grow', {}, [h('div.title', { text: (n.secured ? '🔒 ' : '') + n.ssid }), n.active ? h('div.sub', { text: '已连接' }) : null]),
        n.active ? null : h('button.btn.sm', { text: '连接', onclick: () => this.connectWifi(n) }),
      ]));
    });
  }
  connectWifi(n) {
    if (!n.secured) { act(() => api.wifiConnect(n.ssid, '').then(() => store.refreshWifi()), '连接失败'); return; }
    const pw = h('input.field', { type: 'password', placeholder: 'Wi-Fi 密码', autocomplete: 'off' });
    modal({
      title: '连接 ' + n.ssid, body: pw,
      actions: [
        { label: '取消' },
        { label: '连接', primary: true, onClick: (close) => { close(); act(() => api.wifiConnect(n.ssid, pw.value).then(() => { toast('连接中…'); setTimeout(() => store.refreshWifi(), 1500); }), '连接失败'); } },
      ],
    });
    setTimeout(() => pw.focus(), 50);
  }
  renderBt() {
    if (!this.btCard) return;
    const c = this.btCard; clear(c);
    const b = store.bt || {};
    c.appendChild(h('div.row', { style: { padding: '2px' } }, [
      iconBadge('bluetooth', b.powered),
      h('div.grow', {}, [h('div.title', { text: b.name || '蓝牙' }), h('div.sub', { text: b.address || '' })]),
      toggle(!!b.powered, (next) => act(() => api.btPower(next).then(() => store.refreshBluetooth()), '操作失败')),
    ]));
    const actions = h('div.btn-row', { style: { marginTop: '8px' } });
    const scanBtn = h('button.btn.sm', { html: ic('search', 15) + ' 扫描' });
    scanBtn.addEventListener('click', async () => {
      scanBtn.innerHTML = '<span class="spin"></span> 扫描中';
      await act(async () => { const r = await api.btScan(); this.btScanList = r.devices || []; }, '扫描失败');
      scanBtn.textContent = '🔍 扫描'; this.renderBt();
    });
    const pairedBtn = h('button.btn.sm', { text: '已配对' });
    pairedBtn.addEventListener('click', async () => {
      await act(async () => { const r = await api.btPaired(); this.btPairedList = r.devices || []; }, '获取失败');
      this.renderBt();
    });
    actions.append(scanBtn, pairedBtn); c.appendChild(actions);

    const seen = new Set();
    const list = [...(this.btPairedList || []), ...(this.btScanList || [])].filter(d => { if (seen.has(d.mac)) return false; seen.add(d.mac); return true; });
    list.forEach(d => {
      const btns = h('div.btn-row');
      if (d.connected) btns.appendChild(h('button.btn.sm.danger', { text: '断开', onclick: () => act(() => api.btDisconnect(d.mac).then(() => store.refreshBluetooth()), '操作失败') }));
      else if (d.paired) btns.appendChild(h('button.btn.sm', { text: '连接', onclick: () => act(() => api.btConnect(d.mac).then(() => toast('连接中…')), '操作失败') }));
      else btns.appendChild(h('button.btn.sm', { text: '配对', onclick: () => act(() => api.btPair(d.mac).then(() => toast('配对中…')), '操作失败') }));
      c.appendChild(h('div.row', {}, [
        h('div.ico-badge' + (d.connected ? '.on' : ''), { html: ic(d.connected ? 'speaker' : 'bluetooth') }),
        h('div.grow', {}, [h('div.title', { text: d.name || d.mac }), h('div.sub', { text: d.mac + (d.connected ? ' · 已连接' : d.paired ? ' · 已配对' : '') })]),
        btns,
      ]));
    });
  }
}

// =====================================================================
// CAMERA
// =====================================================================
export class CameraView extends View {
  mount(el) { this.attach(el);this.render(); }
  render() {
    const el = this.el; clear(el);
    el.appendChild(titleBar('摄像头'));
    const wrap = h('div.cam-wrap');
    const img = h('img', { alt: '摄像头画面' });
    const showOffline = () => { clear(wrap); wrap.appendChild(h('div.cam-offline', {}, [
      h('div.cam-off-ic', { html: ic('camera', 40) }),
      h('div', { text: '摄像头离线或未启动', style: { marginTop: '10px' } }),
      h('button.btn.sm', { html: ic('refresh', 15) + ' 重试', style: { marginTop: '12px' }, onclick: () => this.render() }),
    ])); };
    img.addEventListener('error', showOffline);
    img.src = CAM_STREAM + '?t=' + Date.now();
    wrap.appendChild(img);
    el.appendChild(wrap);

    const actions = h('div.btn-row', { style: { marginTop: '12px' } });
    actions.appendChild(h('button.btn', { html: ic('snapshot', 16) + ' 快照', onclick: () => window.open(CAM_SNAPSHOT + '?t=' + Date.now(), '_blank') }));
    actions.appendChild(h('button.btn', { html: ic('maximize', 16) + ' 全屏', onclick: () => { if (wrap.requestFullscreen) wrap.requestFullscreen(); } }));
    actions.appendChild(h('button.btn', { html: ic('refresh', 16) + ' 刷新', onclick: () => this.render() }));
    el.appendChild(actions);
    el.appendChild(h('div.muted', { style: { marginTop: '10px', fontSize: '13px' }, text: '实时 MJPEG 流，经云端隧道代理自板载摄像头服务 (:8090)。' }));
  }
}

// =====================================================================
// MORE (sensor / system)
// =====================================================================
export class MoreView extends View {
  mount(el) { this.attach(el);this.bindRender(['ec','conn']); store.refreshEc(); this.render(); }
  render() {
    const el = this.el; clear(el);
    el.appendChild(titleBar('更多'));
    const m = masonry([]);

    // EC200U sensor
    const ec = store.ec || {};
    const ecBody = h('div');
    if (ec.asr) ecBody.appendChild(h('div.row', {}, [iconBadge('mic', true), h('div.grow', {}, [h('div.title', { text: '语音识别' }), h('div.sub', { text: ec.asr })])]));
    const latest = ec.latest || {};
    const keys = Object.keys(latest);
    if (ec.has_data && keys.length) {
      const g = h('div.grid.cols3', { style: { marginTop: ec.asr ? '10px' : '0' } });
      keys.slice(0, 9).forEach(k => g.appendChild(metric(String(latest[k]), k)));
      ecBody.appendChild(g);
    } else if (!ec.asr) {
      ecBody.appendChild(h('div.empty', { text: '暂无传感器数据' }));
    }
    m.appendChild(panel('EC200U 云传感器', ecBody));

    // system
    const sys = h('div');
    sys.appendChild(h('div.row', {}, [h('div.grow', { text: '后端连接' }), h('div', { text: connText(store.conn) })]));
    sys.appendChild(h('div.row', {}, [h('div.grow', { text: '状态版本 revision' }), h('div', { text: String(store.revision) })]));
    sys.appendChild(h('div.row', {}, [h('div.grow', { text: '设备 / 房间' }), h('div', { text: store.allDevices().length + ' / ' + store.rooms.length })]));
    const hb = h('button.btn.sm', { text: '健康检查' });
    hb.addEventListener('click', () => act(async () => { const r = await api.health(); toast('OK · rev ' + (r.revision ?? '?'), 'ok'); }, '后端无响应'));
    sys.appendChild(h('div.row', {}, [h('div.grow', { text: '健康检查' }), hb]));
    m.appendChild(panel('系统', sys));

    el.appendChild(m);
    el.appendChild(h('div.muted', { style: { textAlign: 'center', marginTop: '18px', fontSize: '12px' },
      text: '智能家居远程控制台 · 与板载 Slint 界面实时同步' }));
  }
}
function connText(c) { return ({ open: '已连接', connecting: '连接中…', closed: '已断开' })[c] || c; }

// =====================================================================
// VOICE — live feed of LLM-recognized voice commands -> board control
// =====================================================================
const VOP = { on: '打开', off: '关闭', toggle: '切换', set: '设为', activate: '激活' };
export class VoiceView extends View {
  mount(el) {
    this.attach(el); this.data = null; this.err = null;
    this.render();
    this.refresh();
    this.every(3000, () => this.refresh());
  }
  async refresh() {
    try { this.data = await voiceData(); this.err = null; }
    catch (e) { this.err = e.message || String(e); }
    this.paint();
  }
  render() {
    const el = this.el; clear(el);
    el.appendChild(titleBar('语音助手',
      h('span.chip', { text: '小远 · 语音控制' })));
    this.body = h('div');
    el.appendChild(this.body);
    this.paint();
  }
  paint() {
    if (!this.body) return;
    const b = this.body; clear(b);
    if (this.err) {
      b.appendChild(h('div.card', {}, [
        h('div.row', {}, [iconBadge('mic', false), h('div.grow', {}, [
          h('div.title', { text: '语音服务未连接' }),
          h('div.sub', { text: '/voice 代理不可达：' + this.err })])]),
      ]));
      return;
    }
    const j = this.data || {};
    const board = j.board || [];
    const dlg = j.dialogues || [];
    const okCount = board.filter(x => x.ok === 1).length;

    // status strip
    b.appendChild(h('div.card.tight', {}, [h('div.grid.cols3', {}, [
      metric(String(okCount), '已下发板子', true),
      metric(String(dlg.length), '近期对话'),
      metric(j.auto ? '开' : '关', '自动下发'),
    ])]));

    const m = masonry([]);

    // voice -> board command lane (devices + scenes, with execution receipt)
    const bc = h('div');
    if (!board.length) bc.appendChild(h('div.empty', { text: '暂无语音指令（说「打开客厅主灯」或「我回家了」试试）' }));
    board.forEach(c => {
      const ok = c.ok === 1, fail = c.ok === 0;
      const isScene = c.target === 'scene';
      const title = isScene ? ('场景 · ' + (c.device_name || c.device_id))
        : ((c.room ? c.room + '·' : '') + (c.device_name || c.device_id));
      const act = isScene ? '激活' : (VOP[c.op] || c.op) + (c.value != null ? ' ' + c.value : '');
      const icon = isScene ? 'sparkles' : (ok ? 'power' : (fail ? 'info' : 'mic'));
      // receipt line: ✓ executed + resulting state
      const receipt = ok ? ('✓ 已下发' + (c.result_state ? ' · ' + c.result_state : ''))
        : (fail ? '✗ ' + (c.detail || '失败') : '○ 未执行');
      bc.appendChild(h('div.row', {}, [
        h('div.ico-badge' + (ok ? '.on' : ''), { html: ic(icon) }),
        h('div.grow', {}, [
          h('div.title', {}, [
            isScene ? h('span.chip', { text: '场景', style: { marginRight: '6px', fontSize: '11px', padding: '1px 7px' } }) : null,
            title + '  ' + act,
          ]),
          h('div.sub', { text: '原话：' + (c.user_text || '') }),
        ]),
        h('div', { style: { textAlign: 'right', fontSize: '12px', flex: 'none' } }, [
          h('div', { style: { color: ok ? 'var(--good)' : (fail ? 'var(--bad)' : 'var(--text3)'), fontWeight: '600' }, text: receipt }),
          h('div.muted', { text: clockTime(c.ts) }),
        ]),
      ]));
    });
    m.appendChild(panel('语音指令 → 板子（含执行回执）', bc));

    // dialogue lane
    const dc = h('div');
    if (!dlg.length) dc.appendChild(h('div.empty', { text: '暂无对话' }));
    dlg.slice(0, 30).forEach(t => dc.appendChild(h('div', { style: { padding: '8px 2px', borderTop: '1px solid var(--stroke)' } }, [
      h('div', { text: '🧑 ' + (t.user_text || '（无语音文本）') }),
      t.assistant_text ? h('div.sub', { style: { marginTop: '3px' }, text: '🤖 ' + t.assistant_text }) : null,
      h('div.muted', { style: { fontSize: '11px', marginTop: '3px' }, text: clockTime(t.ts) }),
    ])));
    m.appendChild(panel('对话（用户 ↔ 小远）', dc));

    b.appendChild(m);
  }
}

// =====================================================================
// 感知 — 毫米波走廊雷达 + 人体存在(数据经板子 WS: mmwave_update / presence_update)
// =====================================================================
const MMW_MAXR = 8, MMW_FOV = 60;
const MMW_COVERAGE = [[-60,3.3],[-45,4.7],[-30,5.8],[-15,7.0],[0,7.6],[15,7.0],[30,5.8],[45,4.7],[60,3.3]];

function drawMmwave(cv, targets) {
  const ctx = cv.getContext('2d'); const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  const ox = W / 2, oy = 22;
  const ppm = Math.min((H - 44) / MMW_MAXR, (W / 2 - 22) / (MMW_MAXR * Math.sin(MMW_FOV * Math.PI / 180)));
  const proj = (x, y) => [ox + x * ppm, oy + y * ppm];
  // 距离环
  ctx.strokeStyle = 'rgba(120,150,200,0.16)'; ctx.lineWidth = 1;
  for (let r = 1; r <= 8; r++) {
    ctx.beginPath();
    for (let d = -60; d <= 60; d += 4) { const a = d * Math.PI / 180; const [px, py] = proj(r * Math.sin(a), r * Math.cos(a)); d === -60 ? ctx.moveTo(px, py) : ctx.lineTo(px, py); }
    ctx.stroke();
  }
  // 角度线
  for (let d = -60; d <= 60; d += 20) { const a = d * Math.PI / 180; const [px, py] = proj(8 * Math.sin(a), 8 * Math.cos(a)); ctx.beginPath(); ctx.moveTo(ox, oy); ctx.lineTo(px, py); ctx.stroke(); }
  // 手册有效范围多边形
  ctx.strokeStyle = 'rgba(90,200,250,0.45)'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(ox, oy);
  for (const [ang, r] of MMW_COVERAGE) { const a = ang * Math.PI / 180; const [px, py] = proj(r * Math.sin(a), r * Math.cos(a)); ctx.lineTo(px, py); }
  ctx.closePath(); ctx.stroke();
  // 原点
  ctx.fillStyle = '#5ac8fa'; ctx.beginPath(); ctx.arc(ox, oy, 4, 0, 7); ctx.fill();
  // 目标
  for (const t of (targets || [])) {
    const [px, py] = proj(t.x, t.y);
    ctx.fillStyle = t.inside ? '#34c759' : '#8e8e93';
    ctx.beginPath(); ctx.arc(px, py, 7, 0, 7); ctx.fill();
    ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.stroke();
    ctx.fillStyle = t.inside ? '#eafff0' : '#c8c8cc'; ctx.font = '700 12px system-ui,sans-serif';
    ctx.fillText('#' + t.id, px + 10, py - 8);
  }
}

function presenceCard(s) {
  const label = ({ 1: '运动', 2: '静止', 3: '运动 + 静止' })[s.state] || '无人';
  const bar = (name, cm, e, color) => h('div', { style: { marginTop: '8px' } }, [
    h('div', { style: { display: 'flex', justifyContent: 'space-between', fontSize: '12px', color: 'var(--text2)' } },
      [h('span', { text: name + ' ' + (cm || 0) + ' cm' }), h('span', { text: '能量 ' + (e || 0) })]),
    h('div', { style: { height: '7px', borderRadius: '4px', background: 'var(--pill-off,#e9e9ef)', marginTop: '4px', overflow: 'hidden' } },
      [h('div', { style: { height: '100%', width: Math.min(100, (cm || 0) / 450 * 100) + '%', background: color, borderRadius: '4px' } })]),
  ]);
  return h('div.card', { style: { padding: '16px', marginBottom: '10px' } }, [
    h('div.row', {}, [
      h('div', { style: { width: '42px', height: '42px', borderRadius: '12px', display: 'grid', placeItems: 'center', fontWeight: '700', color: '#fff', background: s.present ? '#34c759' : '#b0b6bf' }, text: s.present ? '有' : '无' }),
      h('div.grow', { style: { marginLeft: '12px' } }, [
        h('div.title', { text: (s.present ? '有人 · ' : '无人') + (s.present ? label : '') }),
        h('div.sub', { text: '传感器 ' + s.id + ' · 0.2~4.5m' }),
      ]),
    ]),
    bar('运动距离', s.mv_cm, s.mv_e, '#f0883e'),
    bar('静止距离', s.st_cm, s.st_e, '#58a6ff'),
  ]);
}

export class SenseView extends View {
  mount(el) { this.attach(el); store.refreshMmwave(); store.refreshPresence(); this.render(); }
  render() {
    const el = this.el; clear(el);
    el.appendChild(pageHead('感知', '毫米波走廊定位 · 人体存在', []));
    const m = masonry([]);
    const statusEl = h('div.sub', { style: { marginBottom: '8px' } });
    const cv = h('canvas', { width: 640, height: 420, style: { width: '100%', display: 'block', borderRadius: '14px', background: '#0d1b2a' } });
    m.appendChild(panel('毫米波雷达 · 走廊人员定位', h('div', {}, [statusEl, cv])));
    const presBox = h('div');
    m.appendChild(panel('人体存在 · E54-24LD12B', presBox));
    el.appendChild(m);
    const drawRadar = () => { const mw = store.mmwave || {}; drawMmwave(cv, mw.targets || []); statusEl.textContent = (mw.online ? '● 在线' : '○ 离线') + ' · ' + ((mw.targets || []).length) + ' 人'; };
    const drawPres = () => { clear(presBox); const p = store.presence || {}; const ss = p.sensors || []; if (!ss.length) { presBox.appendChild(h('div.empty', { text: p.online ? '走廊无人' : '等待传感器数据' })); return; } ss.forEach(s => presBox.appendChild(presenceCard(s))); };
    drawRadar(); drawPres();
    this.sub('mmwave', drawRadar);   // ~20Hz 只重画 canvas,不重建 DOM
    this.sub('presence', drawPres);
  }
}

// =====================================================================
// 点云 — 激光雷达 3D 点云(嵌云端 8095 检测页,nginx /lidar 代理)
// =====================================================================
export class LidarView extends View {
  render() {
    const el = this.el; clear(el);
    el.appendChild(titleBar('激光雷达'));
    const wrap = h('div.cam-wrap');
    wrap.appendChild(h('iframe', { src: '/lidar/', style: { width: '100%', height: '72vh', border: '0', borderRadius: '14px', background: '#000', display: 'block' } }));
    el.appendChild(wrap);
    const actions = h('div.btn-row', { style: { marginTop: '12px' } });
    actions.appendChild(h('button.btn', { html: ic('maximize', 16) + ' 全屏', onclick: () => { if (wrap.requestFullscreen) wrap.requestFullscreen(); } }));
    actions.appendChild(h('button.btn', { html: ic('refresh', 16) + ' 刷新', onclick: () => this.render() }));
    el.appendChild(actions);
    el.appendChild(h('div.muted', { style: { marginTop: '10px', fontSize: '13px' }, text: 'RK3588 边缘检测点云(识别带框),经云端 8095 服务代理。' }));
  }
}

// registry
export const views = {
  home: () => new HomeView(),
  devices: () => new DevicesView(),
  lights: () => new LightsView(),
  xiaomi: () => new XiaomiView(),
  media: () => new MediaView(),
  voice: () => new VoiceView(),
  security: () => new SecurityView(),
  sense: () => new SenseView(),
  lidar: () => new LidarView(),
  network: () => new NetworkView(),
  camera: () => new CameraView(),
  more: () => new MoreView(),
};
