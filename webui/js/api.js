// ============================================================
// REST client. Same-origin: all paths are relative so this works
// behind the nginx reverse proxy without knowing any IP/port.
// Endpoints + methods mirror the board's FastAPI backend EXACTLY
// (see _backend_ref/main.py). Note PUT vs POST carefully.
// ============================================================

const BASE = '/api';

async function req(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(BASE + path, opts);
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch (_) {}
    throw new Error('HTTP ' + res.status + (detail ? ' · ' + detail : '') + ' @ ' + path);
  }
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) return res.json();
  return res.text();
}

export const api = {
  // ---- core ----
  getState:        ()                 => req('GET',  '/state'),
  getTelemetry:    ()                 => req('GET',  '/telemetry'),
  getActivity:     ()                 => req('GET',  '/activity'),
  health:          ()                 => req('GET',  '/health'),

  // ---- devices ----  (toggle = POST, set value = PUT)
  toggleDevice:    (id)               => req('POST', `/devices/${encodeURIComponent(id)}/toggle`),
  setDeviceValue:  (id, value, on)    => req('PUT',  `/devices/${encodeURIComponent(id)}/value`,
                                            { value, turn_on_if_needed: on !== false }),

  // ---- scenes / automations ----
  activateScene:   (id)               => req('POST', `/scenes/${encodeURIComponent(id)}/activate`),
  setAutomation:   (id, enabled)      => req('PUT',  `/automations/${encodeURIComponent(id)}/enabled`, { enabled }),

  // ---- music ----
  getMusic:        ()                 => req('GET',  '/music'),
  musicCommand:    (command)          => req('POST', '/music/command', { command }),

  // ---- security / family / timers ----
  setSecurityMode: (mode)             => req('PUT',  '/security/mode', { mode }),
  setFamilyPresence:(id, present)     => req('PUT',  `/family/${encodeURIComponent(id)}/presence`, { present }),
  createTimer:     (device_id, action, seconds_from_now, label) =>
                                          req('POST', '/timers', { device_id, action, seconds_from_now, label: label || '' }),
  cancelTimer:     (id)               => req('DELETE', `/timers/${encodeURIComponent(id)}`),

  // ---- DSLamp / MQTT lights ----  (all POST; rgb is [r,g,b] 0-255, brightness 0..1)
  listLamps:       ()                 => req('GET',  '/lamps'),
  getMmwave:       ()                 => req('GET',  '/radar/mmwave'),
  getPresence:     ()                 => req('GET',  '/presence'),
  lampPower:       (sfx, on)          => req('POST', `/lamps/${encodeURIComponent(sfx)}/power`, { on }),
  lampBrightness:  (sfx, value)       => req('POST', `/lamps/${encodeURIComponent(sfx)}/brightness`, { value }),
  lampColor:       (sfx, rgb)         => req('POST', `/lamps/${encodeURIComponent(sfx)}/color`, { rgb }),
  lampEffect:      (sfx, effect)      => req('POST', `/lamps/${encodeURIComponent(sfx)}/effect`, { effect }),
  lampStrip:       (sfx, patch)       => req('POST', `/lamps/${encodeURIComponent(sfx)}/strip`, patch),

  // ---- Xiaomi / MIoT ----
  listXiaomi:      ()                 => req('GET',  '/xiaomi/devices'),
  xiaomiProp:      (did, prop, value) => req('POST', `/xiaomi/${encodeURIComponent(did)}/prop`, { prop, value }),
  xiaomiAction:    (did, action)      => req('POST', `/xiaomi/${encodeURIComponent(did)}/action`, { action }),

  // ---- WiFi ----
  wifiStatus:      ()                 => req('GET',  '/wifi/status'),
  wifiScan:        ()                 => req('GET',  '/wifi/scan'),
  wifiConnect:     (ssid, password)   => req('POST', '/wifi/connect', { ssid, password: password || '' }),
  wifiDisconnect:  ()                 => req('POST', '/wifi/disconnect'),
  wifiRadio:       (on)               => req('POST', '/wifi/radio', { on }),

  // ---- Bluetooth ----
  btStatus:        ()                 => req('GET',  '/bluetooth/status'),
  btScan:          ()                 => req('GET',  '/bluetooth/scan'),
  btPaired:        ()                 => req('GET',  '/bluetooth/paired'),
  btPower:         (on)               => req('POST', '/bluetooth/power', { on }),
  btPair:          (mac)              => req('POST', `/bluetooth/${encodeURIComponent(mac)}/pair`),
  btConnect:       (mac)              => req('POST', `/bluetooth/${encodeURIComponent(mac)}/connect`),
  btDisconnect:    (mac)              => req('POST', `/bluetooth/${encodeURIComponent(mac)}/disconnect`),

  // ---- EC200U cloud sensor ----
  sensorEc200u:    ()                 => req('GET',  '/sensor/ec200u'),
};

// Camera (separate MJPEG server, proxied at /cam by nginx).
export const CAM_STREAM = '/cam/stream';
export const CAM_SNAPSHOT = '/cam/snapshot';
export const CAM_HEALTH = '/cam/health';

// Voice-assistant command feed (furniture-cmd :8010, proxied at /voice by nginx).
// Shows the LLM-recognized voice commands and what got pushed to the board.
export async function voiceData() {
  const res = await fetch('/voice/api/data', { cache: 'no-store' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return res.json();
}
