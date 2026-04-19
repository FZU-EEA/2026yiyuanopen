"""EC800M 语音助手实时监控面板
GET /             -> HTML dashboard
GET /api/status   -> 代理到 voice server
GET /api/rec/<id>.mp3 -> 代理录音 MP3 回放
"""
import http.server
import json
import socketserver
import urllib.request
import urllib.error
import ssl

VOICE_URL = "https://www.u25204.nyat.app:33879"
PORT = 8080

_ssl_ctx = ssl.create_default_context()

INDEX_HTML = """<!doctype html>
<html lang="zh"><head>
<meta charset="utf-8">
<title>EC800M 语音助手监控</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
* { box-sizing: border-box; }
body { font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; margin: 0; padding: 20px; background: #0f1419; color: #e6e6e6; }
h1 { margin: 0 0 8px; font-size: 22px; }
.sub { color: #888; font-size: 13px; margin-bottom: 20px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-bottom: 24px; }
.card { background: #1a2129; padding: 14px; border-radius: 8px; border: 1px solid #283040; }
.card .k { font-size: 12px; color: #888; margin-bottom: 4px; }
.card .v { font-size: 18px; font-weight: 600; color: #7dd3fc; word-break: break-all; }
.card .v small { font-size: 11px; color: #888; font-weight: normal; }
h2 { font-size: 16px; margin: 24px 0 10px; color: #a0a0a0; font-weight: 500; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; padding: 8px; background: #1a2129; color: #888; font-weight: 500; border-bottom: 1px solid #283040; }
td { padding: 10px 8px; border-bottom: 1px solid #1a2129; vertical-align: top; }
tr:hover td { background: #161c24; }
.time { color: #888; white-space: nowrap; }
.user { color: #7dd3fc; max-width: 260px; }
.reply { color: #bef264; max-width: 380px; }
.ms { font-family: ui-monospace, monospace; color: #aaa; text-align: right; white-space: nowrap; }
.ms.slow { color: #fca5a5; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #22c55e; margin-right: 6px; animation: pulse 2s infinite; }
.dot.down { background: #ef4444; animation: none; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
#err { background: #2d1418; color: #fca5a5; padding: 10px; border-radius: 6px; margin-bottom: 16px; display: none; }
.tag { display: inline-block; padding: 2px 6px; font-size: 11px; background: #283040; border-radius: 3px; margin-left: 4px; color: #aaa; }
.play-btn { background: #1e3a5f; border: 1px solid #3b82f6; color: #93c5fd; padding: 3px 8px; font-size: 11px; border-radius: 4px; cursor: pointer; font-family: inherit; }
.play-btn:hover { background: #2e4a7f; }
.play-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.chart-container { background: #1a2129; border: 1px solid #283040; border-radius: 8px; padding: 16px; margin-bottom: 24px; height: 300px; position: relative; }
</style></head><body>
<h1><span class="dot" id="status-dot"></span><span id="status-text">连接中...</span></h1>
<div class="sub">数据每 5 秒自动刷新 · 最后更新: <span id="last-update">-</span></div>
<div id="err"></div>
<div class="grid">
  <div class="card"><div class="k">运行时长</div><div class="v" id="uptime">-</div></div>
  <div class="card"><div class="k">ASR 模型</div><div class="v" id="asr-model">-</div></div>
  <div class="card"><div class="k">LLM 模型</div><div class="v" id="llm-model">-</div></div>
  <div class="card"><div class="k">TTS</div><div class="v" id="tts-model">-</div></div>
  <div class="card"><div class="k">网络搜索</div><div class="v" id="web-search">-</div></div>
  <div class="card"><div class="k">对话总数</div><div class="v" id="total">-</div></div>
  <div class="card"><div class="k">会话数 / 消息</div><div class="v" id="sessions">-</div></div>
  <div class="card"><div class="k">麦克风增益</div><div class="v" id="gain">-</div></div>
  <div class="card"><div class="k">最近 ASR p50/p95</div><div class="v" id="asr-p">-</div></div>
  <div class="card"><div class="k">最近 LLM p50/p95</div><div class="v" id="llm-p">-</div></div>
  <div class="card"><div class="k">最近 TTS p50/p95</div><div class="v" id="tts-p">-</div></div>
  <div class="card"><div class="k">最近总延迟 p50/p95</div><div class="v" id="tot-p">-</div></div>
</div>

<h2>延迟趋势（毫秒，最近 20 次）</h2>
<div class="chart-container"><canvas id="latency-chart"></canvas></div>

<h2>最近对话（最新在上 · 点 ▶ 回放 AI 音频）</h2>
<table id="chats-table">
  <thead><tr>
    <th>时间</th><th>会话</th><th>情感</th><th>用户说</th><th>AI 回复</th>
    <th>播放</th><th>ASR</th><th>LLM</th><th>TTS</th><th>合计</th>
  </tr></thead>
  <tbody id="chats-body">
    <tr><td colspan="10" style="text-align:center;color:#666;padding:40px">等待数据...</td></tr>
  </tbody>
</table>
<audio id="player" style="display:none"></audio>

<script>
function fmtTime(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString("zh-CN", { hour12: false });
}
function fmtUptime(s) {
  if (s < 60) return s + "s";
  if (s < 3600) return Math.floor(s/60) + "m " + (s%60) + "s";
  if (s < 86400) return Math.floor(s/3600) + "h " + Math.floor((s%3600)/60) + "m";
  return Math.floor(s/86400) + "d " + Math.floor((s%86400)/3600) + "h";
}
function fmtMs(ms) {
  const s = (ms / 1000).toFixed(2) + "s";
  const cls = ms > 5000 ? "ms slow" : "ms";
  return `<td class="${cls}">${s}</td>`;
}
function pct(arr, p) {
  if (!arr.length) return 0;
  const s = [...arr].sort((a,b)=>a-b);
  const i = Math.floor(s.length * p);
  return s[Math.min(i, s.length-1)];
}
function fmtP(arr) {
  if (!arr.length) return "-";
  return (pct(arr,0.5)/1000).toFixed(1) + "s / " + (pct(arr,0.95)/1000).toFixed(1) + "s";
}
function esc(s) {
  return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
}

const player = document.getElementById("player");
function playRecording(id) {
  player.src = "/api/rec/" + encodeURIComponent(id) + ".mp3";
  player.play().catch(e => alert("播放失败: " + e.message));
}

// Chart.js setup
let chart = null;
function ensureChart() {
  if (chart) return chart;
  const ctx = document.getElementById("latency-chart").getContext("2d");
  chart = new Chart(ctx, {
    type: "line",
    data: { labels: [], datasets: [
      { label: "ASR", data: [], borderColor: "#60a5fa", backgroundColor: "rgba(96,165,250,0.1)", tension: 0.3, pointRadius: 2 },
      { label: "LLM", data: [], borderColor: "#f59e0b", backgroundColor: "rgba(245,158,11,0.1)", tension: 0.3, pointRadius: 2 },
      { label: "TTS", data: [], borderColor: "#a78bfa", backgroundColor: "rgba(167,139,250,0.1)", tension: 0.3, pointRadius: 2 },
      { label: "Total", data: [], borderColor: "#f87171", backgroundColor: "rgba(248,113,113,0.1)", tension: 0.3, pointRadius: 2, borderDash: [5,5] },
    ]},
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: "#aaa" } },
        tooltip: { callbacks: { label: (c) => c.dataset.label + ": " + (c.parsed.y/1000).toFixed(2) + "s" } },
      },
      scales: {
        x: { ticks: { color: "#888" }, grid: { color: "#1a2129" } },
        y: { ticks: { color: "#888", callback: v => (v/1000).toFixed(1)+"s" }, grid: { color: "#1a2129" }, beginAtZero: true },
      },
    },
  });
  return chart;
}

function updateChart(chats) {
  const c = ensureChart();
  const rev = [...chats].reverse();   // oldest → newest for time axis
  c.data.labels = rev.map(x => fmtTime(x.ts));
  c.data.datasets[0].data = rev.map(x => x.asr_ms);
  c.data.datasets[1].data = rev.map(x => x.llm_ms);
  c.data.datasets[2].data = rev.map(x => x.tts_ms);
  c.data.datasets[3].data = rev.map(x => x.total_ms);
  c.update("none");
}

async function refresh() {
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    document.getElementById("status-dot").classList.remove("down");
    document.getElementById("status-text").textContent = "在线";
    document.getElementById("err").style.display = "none";
    document.getElementById("uptime").innerHTML = fmtUptime(d.uptime_s);
    document.getElementById("asr-model").textContent = d.model.asr;
    document.getElementById("llm-model").textContent = d.model.llm;
    document.getElementById("tts-model").textContent = d.model.tts;
    document.getElementById("web-search").innerHTML = d.model.web_search
      ? '<span style="color:#4ade80">✓ 开启</span>'
      : '<span style="color:#888">关闭</span>';
    document.getElementById("total").textContent = d.total_chats;
    const ses = d.active_sessions || {};
    const sesCount = ses.sessions !== undefined ? ses.sessions : 0;
    const msgCount = ses.total_messages !== undefined ? ses.total_messages : 0;
    document.getElementById("sessions").innerHTML = sesCount + ` <small>${msgCount} msgs</small>` +
      (d.stream_sessions ? ` <small>+${d.stream_sessions} str</small>` : "");
    document.getElementById("gain").textContent = d.model.pcm_gain + "x";

    const chats = d.recent_chats || [];
    document.getElementById("asr-p").textContent = fmtP(chats.map(c=>c.asr_ms));
    document.getElementById("llm-p").textContent = fmtP(chats.map(c=>c.llm_ms));
    document.getElementById("tts-p").textContent = fmtP(chats.map(c=>c.tts_ms));
    document.getElementById("tot-p").textContent = fmtP(chats.map(c=>c.total_ms));

    updateChart(chats);

    const body = document.getElementById("chats-body");
    if (!chats.length) {
      body.innerHTML = '<tr><td colspan="10" style="text-align:center;color:#666;padding:40px">暂无对话记录</td></tr>';
    } else {
      const emoji = {neutral:"😐", happy:"😊", angry:"😾", sad:"😿", cute:"🐾", serious:"🧐"};
      body.innerHTML = chats.map(c => `
        <tr>
          <td class="time">${fmtTime(c.ts)}</td>
          <td><span class="tag">${esc(c.session_id)}</span></td>
          <td>${emoji[c.emotion]||"😐"} <span class="tag">${esc(c.emotion||"neutral")}</span></td>
          <td class="user">${esc(c.user)}</td>
          <td class="reply">${esc(c.reply)}</td>
          <td>${c.mp3_size ? `<button class="play-btn" onclick="playRecording('${esc(c.id)}')">▶ ${Math.round(c.mp3_size/1024)}KB</button>` : '-'}</td>
          ${fmtMs(c.asr_ms)}${fmtMs(c.llm_ms)}${fmtMs(c.tts_ms)}${fmtMs(c.total_ms)}
        </tr>`).join("");
    }
    document.getElementById("last-update").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  } catch (e) {
    document.getElementById("status-dot").classList.add("down");
    document.getElementById("status-text").textContent = "离线";
    const err = document.getElementById("err");
    err.textContent = "无法连接: " + e.message;
    err.style.display = "block";
  }
}
refresh();
setInterval(refresh, 5000);
</script>
</body></html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(INDEX_HTML.encode("utf-8"))
            return
        if self.path == "/api/status":
            self._proxy("/status", "application/json; charset=utf-8")
            return
        if self.path.startswith("/api/rec/") and self.path.endswith(".mp3"):
            # /api/rec/{id}.mp3 -> /recordings/{id}.mp3
            rec_id = self.path[len("/api/rec/"):-len(".mp3")]
            # Allow only safe IDs (hex/alphanumeric)
            if not rec_id or not all(c.isalnum() or c == "-" or c == "_" for c in rec_id):
                self.send_response(400); self.end_headers(); return
            self._proxy(f"/recordings/{rec_id}.mp3", "audio/mpeg")
            return
        self.send_response(404)
        self.end_headers()

    def _proxy(self, upstream_path: str, ct: str):
        try:
            req = urllib.request.Request(
                VOICE_URL + upstream_path,
                headers={"User-Agent": "voice-monitor/1.0"},
            )
            with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx) as r:
                data = r.read()
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.end_headers()
        except Exception as e:
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())


if __name__ == "__main__":
    with socketserver.ThreadingTCPServer(("0.0.0.0", PORT), Handler) as httpd:
        print(f"Voice monitor listening on http://0.0.0.0:{PORT}")
        httpd.serve_forever()
