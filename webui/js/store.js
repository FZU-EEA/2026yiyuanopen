// ============================================================
// Central state store + WebSocket sync engine.
//
// The board's FastAPI backend broadcasts every state change to all
// /api/ws subscribers — the on-board Slint UI is one subscriber, this
// WebUI is another. So once we apply each frame to local state, the
// board UI and this UI stay mirror-synced automatically.
//
// Frames are serialized model_dump_json(by_alias=True) => camelCase
// keys (valueLabel, nowPlaying, roomId, powerW...), EXCEPT fields that
// have no pydantic alias, which stay snake_case: notably `room_id` in
// device_update and `scene_id` in scene_activated.
//
// Driver frames (lamps_update / xiaomi_update / wifi_status_update /
// bluetooth_status_update / ec_metrics_update / asr_update) carry a
// `type` field and we react by re-fetching that REST slice — exactly
// what the board's own client does.
// ============================================================

import { api } from './api.js';

function wsURL() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${location.host}/api/ws`;
}

class Emitter {
  constructor() { this._h = new Map(); }
  on(ev, cb) {
    if (!this._h.has(ev)) this._h.set(ev, new Set());
    this._h.get(ev).add(cb);
    return () => this.off(ev, cb);
  }
  off(ev, cb) { const s = this._h.get(ev); if (s) s.delete(cb); }
  emit(ev, payload) {
    const s = this._h.get(ev);
    if (s) for (const cb of [...s]) { try { cb(payload); } catch (e) { console.error('listener', ev, e); } }
  }
}

class Store extends Emitter {
  constructor() {
    super();
    // connection
    this.conn = 'connecting'; // 'connecting' | 'open' | 'closed'
    this.ws = null;
    this._backoff = 600;
    this._reconnectTimer = null;
    this._hydrated = false;

    // primary snapshot slices (filled from hello / /api/state)
    this.rooms = [];
    this.scenes = [];
    this.telemetry = { rooms: [], weather: null };
    this.automations = [];
    this.favorites = [];
    this.nowPlaying = null;
    this.recentActivity = [];
    this.timeSeries = [];
    this.cost = null;
    this.deviceUsage = [];
    this.timers = [];
    this.securityMode = 'disarm';
    this.family = [];
    this.todos = [];
    this.recentMotion = [];
    this.revision = 0;
    this.activeSceneId = null; // backend Scene has no `active`; we track locally

    // phase-8 slices (fetched lazily over REST)
    this.lamps = { broker: '', status: '', lamps: [] };
    this.xiaomi = { devices: [] };
    this.wifi = { radio_on: false, ssid: '', ip: '' };
    this.wifiNetworks = [];
    this.bt = { powered: false, name: '', address: '' };
    this.btDevices = [];     // scan results
    this.btPairedDevices = [];
    this.ec = { has_data: false, latest: {}, asr: '' };
    this.mmwave = { online: false, targets: [] };
    this.presence = { online: false, sensors: [] };
  }

  // ---------- lookups ----------
  device(id) {
    for (const r of this.rooms) {
      const d = (r.devices || []).find(x => x.id === id);
      if (d) return d;
    }
    return null;
  }
  roomOf(id) {
    for (const r of this.rooms) if ((r.devices || []).some(x => x.id === id)) return r;
    return null;
  }
  allDevices() { return this.rooms.flatMap(r => (r.devices || []).map(d => ({ ...d, _room: r }))); }

  // ---------- WebSocket lifecycle ----------
  connect() {
    if (this.ws && (this.ws.readyState === 0 || this.ws.readyState === 1)) return;
    this._setConn('connecting');
    let ws;
    try { ws = new WebSocket(wsURL()); }
    catch (e) { this._scheduleReconnect(); return; }
    this.ws = ws;

    ws.onopen = () => {
      this._backoff = 600;
      this._setConn('open');
      // hello frame arrives right away with the full snapshot; also
      // refresh the phase-8 slices that aren't in the snapshot.
      this.refreshLamps(); this.refreshXiaomi();
      this.refreshWifi();  this.refreshBluetooth(); this.refreshEc();
      this.refreshMmwave(); this.refreshPresence();
    };
    ws.onmessage = (e) => { this._onFrame(e.data); };
    ws.onclose = () => { this._setConn('closed'); this._scheduleReconnect(); };
    ws.onerror = () => { try { ws.close(); } catch (_) {} };
  }

  _scheduleReconnect() {
    if (this._reconnectTimer) return;
    const delay = this._backoff;
    this._backoff = Math.min(this._backoff * 1.8, 10000);
    this._reconnectTimer = setTimeout(() => {
      this._reconnectTimer = null;
      this.connect();
    }, delay);
  }

  _setConn(state) {
    if (this.conn === state) return;
    this.conn = state;
    this.emit('conn', state);
  }

  // ---------- frame dispatch ----------
  _onFrame(raw) {
    let f;
    try { f = JSON.parse(raw); } catch (_) { return; }
    const kind = f.kind || f.type;
    switch (kind) {
      case 'hello':            this._hydrate(f.snapshot); break;
      case 'device_update':    this._applyDevice(f.room_id, f.device); break;
      case 'scene_activated':  this.activeSceneId = f.scene_id; this.emit('scenes'); break;
      case 'telemetry_update':
        this.telemetry = f.telemetry || this.telemetry;
        // The backend dropped time_series_point frames ("45% duplication"
        // per state.py) — clients must derive chart points from each
        // telemetry tick instead, mirroring the on-board UI.
        this._foldTelemetryIntoSeries();
        this.emit('telemetry');
        break;
      case 'automation_update':this._applyAutomation(f.automation); break;
      case 'activity_append':  if (f.event) { this.recentActivity = [f.event, ...this.recentActivity].slice(0, 60); this.emit('activity'); } break;
      case 'music_update':     this.nowPlaying = f.nowPlaying || f.now_playing || this.nowPlaying; this.emit('music'); break;
      case 'cost_update':      this.cost = f.cost || this.cost; this.emit('cost'); break;
      case 'device_usage_update': this.deviceUsage = f.usage || this.deviceUsage; this.emit('usage'); break;
      case 'security_mode_changed': this.securityMode = f.mode || this.securityMode; this.emit('security'); break;
      case 'timer_update':     this.timers = f.timers || this.timers; this.emit('timers'); break;
      case 'motion_event':     if (f.event) { this.recentMotion = [f.event, ...this.recentMotion].slice(0, 40); this.emit('motion'); } break;
      case 'todo_update':      this.todos = f.todos || this.todos; this.emit('todos'); break;
      case 'family_update':    this.family = f.family || this.family; this.emit('family'); break;
      case 'time_series_point': this._applyTimeSeriesPoint(f); break;
      // ---- driver frames: react by re-fetching the slice ----
      case 'lamps_update':          this.refreshLamps(); break;
      case 'xiaomi_update':         this.refreshXiaomi(); break;
      case 'wifi_status_update':    this.refreshWifi(); break;
      case 'bluetooth_status_update': this.refreshBluetooth(); break;
      case 'mmwave_update':
        this.mmwave = { online: f.status === 'online', targets: f.targets || [] };
        this.emit('mmwave'); break;
      case 'presence_update':
        this.presence = { online: f.status === 'online', sensors: f.sensors || [] };
        this.emit('presence'); break;
      case 'ec_metrics_update':     this.refreshEc(); break;
      case 'asr_update':
        if (typeof f.text === 'string') { this.ec = { ...this.ec, asr: f.text }; this.emit('ec'); }
        else { this.refreshEc(); }
        break;
      default: /* ignore unknown kinds */ break;
    }
  }

  _hydrate(s) {
    if (!s) return;
    this.rooms = s.rooms || [];
    this.scenes = s.scenes || [];
    this.telemetry = s.telemetry || { rooms: [], weather: null };
    this.automations = s.automations || [];
    this.favorites = s.favorites || [];
    this.nowPlaying = s.nowPlaying || null;
    this.recentActivity = s.recentActivity || [];
    this.timeSeries = s.timeSeries || [];
    this.cost = s.cost || null;
    this.deviceUsage = s.deviceUsage || [];
    this.timers = s.timers || [];
    this.securityMode = s.securityMode || 'disarm';
    this.family = s.family || [];
    this.todos = s.todos || [];
    this.recentMotion = s.recentMotion || [];
    this.revision = s.revision || 0;
    this._hydrated = true;
    // broad re-render
    this.emit('hello');
    for (const ev of ['rooms','devices','scenes','telemetry','automations','favorites',
                      'music','activity','cost','usage','security','timers','motion','family','todos'])
      this.emit(ev);
  }

  _applyDevice(roomId, dev) {
    if (!dev) return;
    let room = roomId ? this.rooms.find(r => r.id === roomId) : this.roomOf(dev.id);
    if (!room) room = this.roomOf(dev.id);
    if (room) {
      const arr = room.devices || (room.devices = []);
      const i = arr.findIndex(d => d.id === dev.id);
      if (i >= 0) arr[i] = dev; else arr.push(dev);
    }
    this.emit('devices', dev);
    this.emit('device:' + dev.id, dev);
  }

  _applyAutomation(a) {
    if (!a) return;
    const i = this.automations.findIndex(x => x.id === a.id);
    if (i >= 0) this.automations[i] = a; else this.automations.push(a);
    this.emit('automations');
  }

  _seriesFor(rid) {
    let ts = this.timeSeries.find(x => x.roomId === rid);
    if (!ts) { ts = { roomId: rid, powerW: [], pm25: [] }; this.timeSeries.push(ts); }
    return ts;
  }

  // Insert/overwrite one slot, mirroring the backend's ring buffer:
  // same slot start -> overwrite, new slot -> append, cap 144 (24h).
  _slotUpsert(arr, t, v) {
    if (typeof v !== 'number' || typeof t !== 'number') return;
    const last = arr[arr.length - 1];
    // Same slot — or our clock is behind the snapshot's (skew): update
    // the most recent slot in place so the live value always moves.
    if (last && t <= last.t) { last.v = v; return; }
    arr.push({ t, v });
    if (arr.length > 144) arr.shift();
  }

  // Legacy frame (older backends). Current backend doesn't emit it.
  _applyTimeSeriesPoint(f) {
    const rid = f.roomId || f.room_id;
    if (!rid) return;
    const ts = this._seriesFor(rid);
    this._slotUpsert(ts.powerW, f.t, f.powerW);
    this._slotUpsert(ts.pm25, f.t, f.pm25);
    this.emit('timeseries', rid);
  }

  // Derive chart points from each telemetry tick (5 s): quantize wall
  // time to the same 600 s slots the backend uses; the live slot keeps
  // getting overwritten until the next window opens, exactly like the
  // server-side _TimeSeriesBuffer.
  _foldTelemetryIntoSeries() {
    const rooms = (this.telemetry && this.telemetry.rooms) || [];
    if (!rooms.length) return;
    const SLOT = 600;
    const t = Math.floor(Date.now() / 1000 / SLOT) * SLOT;
    for (const r of rooms) {
      if (!r.roomId) continue;
      const ts = this._seriesFor(r.roomId);
      this._slotUpsert(ts.powerW, t, r.powerW);
      this._slotUpsert(ts.pm25, t, r.pm25);
    }
    this.emit('timeseries');
  }

  // ---------- REST refreshers for phase-8 slices ----------
  async refreshLamps()   { try { this.lamps = await api.listLamps(); this.emit('lamps'); } catch (e) { /* offline */ } }
  async refreshMmwave()  { try { const r = await api.getMmwave(); this.mmwave = { online: r.status === 'online', targets: r.targets || [] }; this.emit('mmwave'); } catch (e) {} }
  async refreshPresence(){ try { const r = await api.getPresence(); this.presence = { online: r.status === 'online', sensors: r.sensors || [] }; this.emit('presence'); } catch (e) {} }
  async refreshXiaomi()  { try { this.xiaomi = await api.listXiaomi(); this.emit('xiaomi'); } catch (e) {} }
  async refreshWifi()    { try { this.wifi = await api.wifiStatus(); this.emit('wifi'); } catch (e) {} }
  async refreshBluetooth(){ try { this.bt = await api.btStatus(); this.emit('bluetooth'); } catch (e) {} }
  async refreshEc()      { try { this.ec = await api.sensorEc200u(); this.emit('ec'); } catch (e) {} }
}

export const store = new Store();
