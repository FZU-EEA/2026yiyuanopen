// ============================================================
// Tiny DOM + formatting helpers shared across views.
// No framework — just terse element creation and a few widgets.
// ============================================================

import { ic, devIconName } from './icons.js';
export { ic } from './icons.js';

// h('div.card#id', {onclick}, [children]) style helper.
export function h(tag, props, children) {
  let tagName = 'div', id = null, cls = [];
  const m = tag.match(/^([a-zA-Z0-9]+)?((?:[.#][^.#]+)*)$/);
  if (m) {
    if (m[1]) tagName = m[1];
    const parts = m[2] || '';
    parts.split(/(?=[.#])/).forEach(p => {
      if (p.startsWith('#')) id = p.slice(1);
      else if (p.startsWith('.')) cls.push(p.slice(1));
    });
  } else tagName = tag;
  const e = document.createElement(tagName);
  if (id) e.id = id;
  if (cls.length) e.className = cls.join(' ');
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = (e.className ? e.className + ' ' : '') + v;
      else if (k === 'html') e.innerHTML = v;
      else if (k === 'text') e.textContent = v;
      else if (k === 'style' && typeof v === 'object') {
        for (const [sk, sv] of Object.entries(v)) {
          if (sk.startsWith('--')) e.style.setProperty(sk, sv);  // CSS custom props need setProperty
          else e.style[sk] = sv;
        }
      }
      else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k === 'value') e.value = v;
      else if (k === 'checked') e.checked = !!v;
      else if (k === 'disabled') e.disabled = !!v;
      else e.setAttribute(k, v);
    }
  }
  append(e, children);
  return e;
}

function append(e, c) {
  if (c == null || c === false) return;
  if (Array.isArray(c)) { c.forEach(x => append(e, x)); return; }
  if (c instanceof Node) { e.appendChild(c); return; }
  e.appendChild(document.createTextNode(String(c)));
}

export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }

// ---- toast ----
let toastHost;
export function toast(msg, kind) {
  toastHost = toastHost || document.getElementById('toast-host');
  if (!toastHost) return;
  const t = h('div.toast' + (kind ? '.' + kind : ''), { text: msg });
  toastHost.appendChild(t);
  setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .3s'; }, kind === 'err' ? 3400 : 1800);
  setTimeout(() => t.remove(), kind === 'err' ? 3800 : 2200);
}

// Run an async action with optimistic toast on error.
export async function act(fn, errMsg) {
  try { await fn(); }
  catch (e) { console.error(e); toast((errMsg || '操作失败') + '：' + (e.message || e), 'err'); }
}

// ---- modal ----
export function modal({ title, body, actions }) {
  const back = h('div.modal-back');
  const box = h('div.modal');
  const close = () => back.remove();
  box.appendChild(h('h3', { text: title }));
  if (body) box.appendChild(body);
  const acts = h('div.modal-actions');
  (actions || []).forEach(a => {
    acts.appendChild(h('button.btn' + (a.primary ? '.primary' : '') + (a.danger ? '.danger' : ''),
      { text: a.label, onclick: () => { if (a.onClick) a.onClick(close); else close(); } }));
  });
  box.appendChild(acts);
  back.appendChild(box);
  back.addEventListener('click', e => { if (e.target === back) close(); });
  document.body.appendChild(back);
  return close;
}

// ---- widgets ----
// Toggle switch. onToggle(next) called with the desired new state.
export function toggle(on, onToggle, small) {
  const wrap = h('label.switch' + (small ? '.sm' : '') + (on ? '.on' : ''));
  const input = h('input', { type: 'checkbox', checked: on });
  const track = h('span.track');
  const knob = h('span.knob');
  wrap.append(input, track, knob);
  input.addEventListener('change', () => {
    wrap.classList.add('pending');
    onToggle(input.checked);
  });
  return wrap;
}

// Debounced slider. onCommit(value) on release/settle; onLive(value) while dragging.
export function slider({ min = 0, max = 100, step = 1, value = 0, onCommit, onLive }) {
  const s = h('input.slider', { type: 'range', min, max, step, value });
  const setFill = () => { const pct = ((s.value - min) / (max - min)) * 100; s.style.setProperty('--fill', pct + '%'); };
  setFill();
  let t;
  s.addEventListener('input', () => { setFill(); if (onLive) onLive(+s.value); if (onCommit) { clearTimeout(t); t = setTimeout(() => onCommit(+s.value), 220); } });
  s.addEventListener('change', () => { if (onCommit) { clearTimeout(t); onCommit(+s.value); } });
  s._setValue = (v) => { s.value = v; setFill(); };
  return s;
}

// ---- formatting / color ----
// Backend packs colors as 0xAARRGGBB ints.
export function argbToCss(n) {
  if (typeof n !== 'number') return '#888';
  const a = ((n >>> 24) & 0xff) / 255;
  const r = (n >> 16) & 0xff, g = (n >> 8) & 0xff, b = n & 0xff;
  return `rgba(${r},${g},${b},${a === 0 ? 1 : a})`;
}
export function rgbArrToCss(rgb) {
  if (!Array.isArray(rgb) || rgb.length < 3) return '#888';
  return `rgb(${rgb[0]|0},${rgb[1]|0},${rgb[2]|0})`;
}
export function rgbArrToHex(rgb) {
  if (!Array.isArray(rgb) || rgb.length < 3) return '#888888';
  return '#' + rgb.slice(0, 3).map(x => Math.max(0, Math.min(255, x | 0)).toString(16).padStart(2, '0')).join('');
}
export function hexToRgbArr(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return [255, 255, 255];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 0xff, (n >> 8) & 0xff, n & 0xff];
}

export function fmtTime(sec) {
  if (!sec || sec < 0) return '0:00';
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}
export function ago(unixSec) {
  const d = Date.now() / 1000 - unixSec;
  if (d < 60) return '刚刚';
  if (d < 3600) return Math.floor(d / 60) + ' 分钟前';
  if (d < 86400) return Math.floor(d / 3600) + ' 小时前';
  return Math.floor(d / 86400) + ' 天前';
}
export function clockTime(unixSec) {
  const dt = new Date(unixSec * 1000);
  return `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
}

// Device-type -> SVG line icon (html string).
export function devIcon(type, size = 20) { return ic(devIconName(type), size); }

// ---- data viz (inline SVG, no deps) ----

// Smooth area sparkline from [{t,v}...]. Returns an svg html string.
// Uses a soft accent gradient fill + rounded line, Apple-Health style.
export function sparkArea(points, { w = 560, h = 120, color = '#0a6cff', id = 'sg' } = {}) {
  const pts = (points || []).filter(p => p && typeof p.v === 'number');
  if (pts.length < 2) return '';
  const vs = pts.map(p => p.v);
  const min = Math.min(...vs), max = Math.max(...vs);
  const span = (max - min) || 1;
  const px = i => (i / (pts.length - 1)) * (w - 8) + 4;
  const py = v => h - 14 - ((v - min) / span) * (h - 30);
  // Catmull-Rom -> bezier for a smooth line
  let d = `M ${px(0)} ${py(vs[0])}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = vs[Math.max(0, i - 1)], p1 = vs[i], p2 = vs[i + 1], p3 = vs[Math.min(pts.length - 1, i + 2)];
    const c1x = px(i) + (px(i + 1) - px(Math.max(0, i - 1))) / 6, c1y = py(p1) + (py(p2) - py(p0)) / 6;
    const c2x = px(i + 1) - (px(Math.min(pts.length - 1, i + 2)) - px(i)) / 6, c2y = py(p2) - (py(p3) - py(p1)) / 6;
    d += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${px(i + 1).toFixed(1)} ${py(p2).toFixed(1)}`;
  }
  const area = d + ` L ${px(pts.length - 1)} ${h - 2} L ${px(0)} ${h - 2} Z`;
  const last = pts[pts.length - 1];
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" class="spark" style="width:100%;height:${h}px;display:block">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="${color}" stop-opacity=".22"/>
      <stop offset="1" stop-color="${color}" stop-opacity="0"/>
    </linearGradient></defs>
    <path d="${area}" fill="url(#${id})"/>
    <path d="${d}" fill="none" stroke="${color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="${px(pts.length - 1)}" cy="${py(last.v)}" r="4" fill="${color}" stroke="#fff" stroke-width="2"/>
  </svg>`;
}

// Circular progress ring (0..100). Color auto by score unless given.
export function ringSVG(pct, { size = 40, stroke = 4, color } = {}) {
  const p = Math.max(0, Math.min(100, pct || 0));
  const c = color || (p >= 80 ? '#059669' : p >= 60 ? '#d97706' : '#dc2626');
  const r = (size - stroke) / 2, circ = 2 * Math.PI * r;
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" class="ring">
    <circle cx="${size/2}" cy="${size/2}" r="${r}" fill="none" stroke="rgba(18,28,45,.08)" stroke-width="${stroke}"/>
    <circle cx="${size/2}" cy="${size/2}" r="${r}" fill="none" stroke="${c}" stroke-width="${stroke}"
      stroke-linecap="round" stroke-dasharray="${(circ * p / 100).toFixed(1)} ${circ.toFixed(1)}"
      transform="rotate(-90 ${size/2} ${size/2})" class="ring-arc"/>
    <text x="50%" y="54%" dominant-baseline="middle" text-anchor="middle"
      font-size="${size * 0.30}" font-weight="700" fill="${c}">${Math.round(p)}</text>
  </svg>`;
}

export function signalBars(pct) {
  const lit = Math.round((Math.max(0, Math.min(100, pct || 0)) / 100) * 4);
  const bars = h('span.signal-bars');
  for (let i = 1; i <= 4; i++) bars.appendChild(h('i' + (i <= lit ? '.on' : ''), { style: { height: (i * 3 + 2) + 'px' } }));
  return bars;
}
