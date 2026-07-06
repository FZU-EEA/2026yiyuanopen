// ============================================================
// App bootstrap: builds the nav (desktop sidebar + mobile tab bar
// from one source), routes tabs, drives the connection indicators.
// ============================================================

import { store } from './store.js';
import { views } from './views.js';
import { ic } from './icons.js';
import { voiceData } from './api.js';
import { toast } from './ui.js';

// Single source of truth for navigation.
const TABS = [
  { id: 'home',     label: '首页',   icon: 'home' },
  { id: 'devices',  label: '设备',   icon: 'bulb' },
  { id: 'lights',   label: '灯带',   icon: 'sparkles' },
  { id: 'xiaomi',   label: '米家',   icon: 'phone' },
  { id: 'media',    label: '音乐',   icon: 'music' },
  { id: 'voice',    label: '语音',   icon: 'mic' },
  { id: 'security', label: '安防',   icon: 'shield' },
  { id: 'sense',    label: '感知',   icon: 'activity' },
  { id: 'lidar',    label: '点云',   icon: 'grid' },
  { id: 'network',  label: '网络',   icon: 'wifi' },
  { id: 'camera',   label: '摄像头', icon: 'camera' },
  { id: 'more',     label: '更多',   icon: 'settings' },
];
const TAB_IDS = TABS.map(t => t.id);

const viewEl   = document.getElementById('view');
const sidenav  = document.getElementById('sidenav');
const tabbar   = document.getElementById('tabbar');

// build nav into both containers
for (const t of TABS) {
  const side = document.createElement('button');
  side.className = 'navitem'; side.dataset.tab = t.id;
  side.innerHTML = `<span class="nav-ico">${ic(t.icon, 20)}</span><span class="nav-lbl">${t.label}</span>`;
  sidenav.appendChild(side);

  const tab = document.createElement('button');
  tab.className = 'tab'; tab.dataset.tab = t.id;
  tab.innerHTML = `<span class="tab-ico">${ic(t.icon, 22)}</span><span class="tab-lbl">${t.label}</span>`;
  tabbar.appendChild(tab);
}

let current = null, currentTab = null;

function showTab(tab) {
  if (!views[tab]) tab = 'home';
  if (tab === currentTab) return;
  if (current) { try { current.unmount(); } catch (e) { console.error(e); } current = null; }
  currentTab = tab;

  // highlight in both navs
  document.querySelectorAll('.navitem, .tab').forEach(b =>
    b.classList.toggle('active', b.dataset.tab === tab));

  current = views[tab]();
  current.mount(viewEl);
  viewEl.scrollTop = 0;
  if (location.hash !== '#' + tab) history.replaceState(null, '', '#' + tab);
}

// nav clicks (event delegation on body covers both navs)
document.body.addEventListener('click', (e) => {
  const btn = e.target.closest('.navitem, .tab');
  if (btn && btn.dataset.tab) showTab(btn.dataset.tab);
});

// hash routing (deep links / back button)
window.addEventListener('hashchange', () => {
  const tab = location.hash.replace('#', '');
  if (TAB_IDS.includes(tab)) showTab(tab);
});

// connection indicators (top bar + sidebar foot share the same logic)
const connEls = [document.getElementById('conn-top'), document.getElementById('conn-side')].filter(Boolean);
function paintConn(state) {
  const txt = state === 'open' ? '已连接' : state === 'connecting' ? '连接中…' : '已断开';
  for (const el of connEls) {
    el.classList.remove('ok', 'down', 'wait');
    el.classList.add(state === 'open' ? 'ok' : state === 'connecting' ? 'wait' : 'down');
    const t = el.querySelector('.conn-text'); if (t) t.textContent = txt;
  }
}
store.on('conn', paintConn);
paintConn(store.conn);

// boot
const initial = TAB_IDS.includes(location.hash.replace('#', '')) ? location.hash.replace('#', '') : 'home';
showTab(initial);
store.connect();

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') store.connect();
});
window.addEventListener('online', () => store.connect());

// ---- global voice-command receipt toast ----
// Polls the voice feed app-wide so a "🎙️ 客厅·主灯 已打开" receipt pops on
// any tab the moment a spoken command lands on the board. First poll only
// sets a baseline (no backlog spam).
const VRX = { on: '已打开', off: '已关闭', toggle: '已切换', set: '已设置', activate: '已激活' };
let _voiceTs = 0, _voiceInit = false;
async function pollVoiceReceipts() {
  if (document.visibilityState !== 'visible') return;
  let j;
  try { j = await voiceData(); } catch (e) { return; }   // voice service offline → ignore
  const cmds = (j.board || []).filter(c => c.ok === 1).slice().sort((a, b) => a.ts - b.ts);
  if (!_voiceInit) {
    _voiceTs = cmds.length ? cmds[cmds.length - 1].ts : Date.now() / 1000;
    _voiceInit = true; return;
  }
  for (const c of cmds) {
    if (c.ts <= _voiceTs) continue;
    _voiceTs = c.ts;
    const what = c.target === 'scene'
      ? `场景 ${c.device_name || ''} 已激活`
      : `${c.room ? c.room + ' ' : ''}${c.device_name || ''} ${VRX[c.op] || c.op}${c.result_state ? ' · ' + c.result_state : ''}`;
    toast('🎙️ ' + what.trim(), 'ok');
  }
}
setInterval(pollVoiceReceipts, 6000);
pollVoiceReceipts();
