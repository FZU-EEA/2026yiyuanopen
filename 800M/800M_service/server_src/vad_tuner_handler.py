"""VAD 调音台 HTTP 接口：实时帧流(SSE) + 参数热更新 + 写回配置 + 单文件网页。"""
import re
import json
import asyncio
from aiohttp import web
from config.logger import setup_logging
from config.config_loader import get_project_dir
from core.utils.vad_trace import bus

TAG = __name__
logger = setup_logging()

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
}


class VADTunerHandler:
    def __init__(self, config):
        self.config = config
        # 载入持久化的 KWS 阈值（避免服务端重启后把设备阈值打回 0.6）
        try:
            with open(get_project_dir() + "data/.kws_thr") as f:
                bus.set_kws_threshold(f.read().strip())
        except Exception:
            pass

    async def handle_options(self, request):
        return web.Response(status=204, headers=CORS)

    async def handle_params(self, request):
        if request.method == "POST":
            try:
                data = await request.json()
            except Exception:
                data = {}
            p = bus.set_params(
                data.get("threshold"),
                data.get("threshold_low"),
                data.get("min_silence_duration_ms"),
            )
            logger.bind(tag=TAG).info(f"VAD 参数热更新 -> {p}")
            return web.json_response(p, headers=CORS)
        return web.json_response(bus.params, headers=CORS)

    async def handle_save(self, request):
        """把当前参数写回 data/.config.yaml 的 VAD.SileroVAD。"""
        p = bus.params
        path = get_project_dir() + "data/.config.yaml"
        try:
            with open(path, "r", encoding="utf-8") as f:
                src = f.read()
            for key, val in (
                ("threshold", p["threshold"]),
                ("threshold_low", p["threshold_low"]),
                ("min_silence_duration_ms", p["min_silence_duration_ms"]),
            ):
                src = re.sub(
                    r"(?m)^(\s*)%s:\s*.*$" % key,
                    lambda m, v=val: "%s%s: %s" % (m.group(1), key, v),
                    src,
                    count=1,
                )
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            logger.bind(tag=TAG).info(f"VAD 参数写回 {path}: {p}")
            return web.json_response({"ok": True, "params": p, "path": path}, headers=CORS)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, headers=CORS)

    async def handle_stream(self, request):
        resp = web.StreamResponse(
            headers={
                **CORS,
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            }
        )
        await resp.prepare(request)
        loop = asyncio.get_event_loop()
        q = bus.subscribe(loop)
        try:
            await resp.write(
                ("event: params\ndata: %s\n\n" % json.dumps(bus.params)).encode("utf-8")
            )
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                    await resp.write(
                        ("data: %s\n\n" % json.dumps(ev, ensure_ascii=False)).encode("utf-8")
                    )
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
        except (asyncio.CancelledError, ConnectionResetError, ConnectionError):
            pass
        finally:
            bus.unsubscribe(loop, q)
        return resp

    async def handle_page(self, request):
        return web.Response(text=HTML, content_type="text/html", charset="utf-8", headers=CORS)

    # ================= KWS 调音台 =================
    async def handle_kws_threshold(self, request):
        if request.method == "POST":
            try:
                data = await request.json()
            except Exception:
                data = {}
            v = bus.set_kws_threshold(data.get("threshold"))
            try:
                with open(get_project_dir() + "data/.kws_thr", "w") as f:
                    f.write(str(v))
            except Exception:
                pass
            logger.bind(tag=TAG).info(f"KWS 阈值设为 {v}")
            return web.json_response({"threshold": v}, headers=CORS)
        return web.json_response({"threshold": bus.kws_threshold}, headers=CORS)

    async def handle_kws_event(self, request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        bus.record_wake({"type": "wake", "idx": data.get("idx"), "thr": bus.kws_threshold})
        return web.json_response({"ok": True}, headers=CORS)

    async def handle_kws_stream(self, request):
        resp = web.StreamResponse(
            headers={
                **CORS,
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            }
        )
        await resp.prepare(request)
        loop = asyncio.get_event_loop()
        q = bus.subscribe_kws(loop)
        try:
            await resp.write(
                ("event: thr\ndata: %s\n\n" % json.dumps({"threshold": bus.kws_threshold})).encode("utf-8")
            )
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                    await resp.write(("data: %s\n\n" % json.dumps(ev, ensure_ascii=False)).encode("utf-8"))
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
        except (asyncio.CancelledError, ConnectionResetError, ConnectionError):
            pass
        finally:
            bus.unsubscribe_kws(loop, q)
        return resp

    async def handle_kws_page(self, request):
        return web.Response(text=KWS_HTML, content_type="text/html", charset="utf-8", headers=CORS)

    async def handle_dash(self, request):
        return web.Response(text=DASH_HTML, content_type="text/html", charset="utf-8", headers=CORS)


HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>800M VAD 调音台</title>
<style>
:root{--bg:#0f1320;--panel:#171c2e;--ink:#e7ecf5;--mut:#8a93a6;--thr:#ff5c6c;--low:#ffb454;--spk:#39d98a;--acc:#5b8cff}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:1040px;margin:0 auto;padding:16px}
h1{font-size:18px;margin:0 0 4px}.sub{color:var(--mut);font-size:12px;margin-bottom:12px}
.row{display:flex;gap:12px;flex-wrap:wrap}
.card{background:var(--panel);border:1px solid #232a40;border-radius:12px;padding:14px;margin-bottom:12px}
.badges{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.badge{padding:4px 10px;border-radius:20px;font-weight:600;font-size:13px;background:#222a42}
.badge.spk{background:rgba(57,217,138,.18);color:var(--spk)}
.badge.sil{background:rgba(255,180,84,.18);color:var(--low)}
.badge.idle{background:#222a42;color:var(--mut)}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#444;margin-right:6px}
.dot.on{background:var(--spk);box-shadow:0 0 8px var(--spk)}
canvas{width:100%;height:240px;display:block;background:#0b0e18;border-radius:8px}
.legend{display:flex;gap:16px;font-size:12px;color:var(--mut);margin-top:6px;flex-wrap:wrap}
.legend i{display:inline-block;width:18px;height:3px;vertical-align:middle;margin-right:5px;border-radius:2px}
.ctl{margin:10px 0}
.ctl label{display:flex;justify-content:space-between;font-size:13px;margin-bottom:4px}
.ctl .v{color:var(--acc);font-weight:700}
input[type=range]{width:100%;accent-color:var(--acc)}
.hint{font-size:11px;color:var(--mut);margin-top:2px}
.btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
button{background:#222a42;color:var(--ink);border:1px solid #2c3550;border-radius:8px;padding:8px 12px;cursor:pointer;font-size:13px}
button.pri{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}
button.warn{background:rgba(255,92,108,.15);border-color:#5a2a32;color:var(--thr)}
button:active{transform:translateY(1px)}
.lvl{height:10px;background:#0b0e18;border-radius:6px;overflow:hidden;margin-top:6px}
.lvl>div{height:100%;width:0;background:linear-gradient(90deg,#39d98a,#ffb454,#ff5c6c);transition:width .05s}
.asr{max-height:130px;overflow:auto;font-size:13px}
.asr div{padding:4px 0;border-bottom:1px dashed #232a40}
.col{flex:1;min-width:300px}
.flag{font-size:12px}
small.k{color:var(--mut)}
</style></head><body><div class="wrap">
<h1>800M VAD 调音台 <span id="conn" class="badge idle"><span class="dot"></span>连接中…</span></h1>
<div class="sub">对着 800M 说话（喊「小远小远」唤醒）。改参数 → 点「应用」即时生效、无需重启；满意 → 「写回配置」永久保存。</div>

<div class="card">
  <div class="badges">
    <span id="state" class="badge idle">● 待命</span>
    <span class="badge">静音等待 <b id="siltxt">0</b>/<span id="msv">700</span>ms</span>
    <span class="badge">触发次数 <b id="trig">0</b></span>
    <span class="badge">误触发(短促) <b id="glitch">0</b></span>
  </div>
  <div style="margin-top:6px"><small class="k">麦克风电平</small><div class="lvl"><div id="lvlbar"></div></div></div>
</div>

<div class="card">
  <canvas id="cv" width="2000" height="240"></canvas>
  <div class="legend">
    <span><i style="background:#5b8cff"></i>VAD概率</span>
    <span><i style="background:#ff5c6c"></i>threshold(说话)</span>
    <span><i style="background:#ffb454"></i>threshold_low(滞回)</span>
    <span><i style="background:#39d98a"></i>判定说话中</span>
    <span><i style="background:#fff"></i>↑句末触发ASR</span>
  </div>
</div>

<div class="row">
  <div class="card col">
    <div class="ctl">
      <label>threshold 说话判定阈值 <span class="v"><span id="thrv">0.50</span></span></label>
      <input id="thr" type="range" min="0.1" max="0.95" step="0.01" value="0.5">
      <div class="hint">高=更抗噪/抗回声(漏判轻声)；低=更灵敏(易被噪声/回声误触发)</div>
    </div>
    <div class="ctl">
      <label>threshold_low 滞回下限 <span class="v"><span id="lowv">0.30</span></span></label>
      <input id="low" type="range" min="0.05" max="0.9" step="0.01" value="0.3">
      <div class="hint">低于此值才判"不说话"。低=说话中不易掉出(防字间断裂)</div>
    </div>
    <div class="ctl">
      <label>min_silence_duration_ms 句末静音 <span class="v"><span id="msvv">700</span>ms</span></label>
      <input id="msl" type="range" min="100" max="1500" step="10" value="700">
      <div class="hint">停顿多久算"说完"。低=响应快(可能切断换气)；高=不切碎(响应钝)</div>
    </div>
    <div class="btns">
      <button class="pri" id="apply">应用（即时生效）</button>
      <button id="reset">恢复默认</button>
      <button class="warn" id="save">写回配置（永久）</button>
    </div>
    <div class="hint" id="msg" style="margin-top:8px"></div>
  </div>
  <div class="card col">
    <div style="font-weight:600;margin-bottom:6px">最近识别（判断断句对不对）</div>
    <div class="asr" id="asr"><div style="color:var(--mut)">说话后这里出现 ASR 结果…</div></div>
  </div>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
const cv=$('cv'),cx=cv.getContext('2d');
let W=cv.width,H=cv.height,frames=[],events=[],MAX=600;
let params={threshold:.5,threshold_low:.3,min_silence_duration_ms:700};
let lastSpeak=false,lastStop=false,trig=0,glitch=0,speakStart=0;

function draw(){
  cx.clearRect(0,0,W,H);
  const yp=p=>H-8-(H-16)*p, n=frames.length, step=W/MAX;
  // 滞回带
  cx.fillStyle='rgba(255,180,84,.08)';
  cx.fillRect(0,yp(params.threshold),W,yp(params.threshold_low)-yp(params.threshold));
  // 阈值线
  for(const[v,c]of[[params.threshold,'#ff5c6c'],[params.threshold_low,'#ffb454']]){
    cx.strokeStyle=c;cx.lineWidth=2;cx.setLineDash([6,5]);cx.beginPath();
    cx.moveTo(0,yp(v));cx.lineTo(W,yp(v));cx.stroke();cx.setLineDash([]);
  }
  // speaking 带
  cx.fillStyle='rgba(57,217,138,.14)';
  for(let i=0;i<n;i++){if(frames[i].speaking){cx.fillRect(i*step,0,step+1,H);}}
  // 概率折线
  cx.strokeStyle='#5b8cff';cx.lineWidth=2;cx.beginPath();
  for(let i=0;i<n;i++){const x=i*step,y=yp(frames[i].prob);i?cx.lineTo(x,y):cx.moveTo(x,y);}
  cx.stroke();
  // 句末触发竖线
  cx.strokeStyle='#fff';cx.lineWidth=2;
  for(const e of events){if(e.i>=frames.length-MAX){const x=(e.i-(frames.length-n))*step;cx.beginPath();cx.moveTo(x,0);cx.lineTo(x,H);cx.stroke();}}
}
function push(f){
  frames.push(f);if(frames.length>MAX)frames.shift();
  // 状态
  const st=$('state');
  if(f.speaking){st.className='badge spk';st.textContent='● 说话中…';if(!lastSpeak)speakStart=performance.now();}
  else if(f.silence_ms>0&&lastSpeak===false&&f.speaking===false){}
  if(!f.speaking&&f.silence_ms>0){st.className='badge sil';st.textContent='● 等句末停顿…';}
  if(!f.speaking&&f.silence_ms===0){st.className='badge idle';st.textContent='● 待命';}
  $('siltxt').textContent=Math.round(f.silence_ms||0);
  // 电平
  $('lvlbar').style.width=Math.min(100,(f.rms||0)*350)+'%';
  // 句末触发（stop 上升沿）
  if(f.stop&&!lastStop){trig++;$('trig').textContent=trig;events.push({i:frames.length-1});if(events.length>40)events.shift();
    const dur=performance.now()-speakStart;if(dur<350){glitch++;$('glitch').textContent=glitch;}}
  lastStop=f.stop;lastSpeak=f.speaking;
  draw();
}
function setParams(p){params=p;$('thr').value=p.threshold;$('low').value=p.threshold_low;$('msl').value=p.min_silence_duration_ms;
  $('thrv').textContent=(+p.threshold).toFixed(2);$('lowv').textContent=(+p.threshold_low).toFixed(2);$('msvv').textContent=p.min_silence_duration_ms;$('msv').textContent=p.min_silence_duration_ms;}
['thr','low','msl'].forEach(id=>$(id).addEventListener('input',()=>{
  $('thrv').textContent=(+$('thr').value).toFixed(2);$('lowv').textContent=(+$('low').value).toFixed(2);$('msvv').textContent=$('msl').value;$('msv').textContent=$('msl').value;}));
async function apply(){const b={threshold:+$('thr').value,threshold_low:+$('low').value,min_silence_duration_ms:+$('msl').value};
  const r=await fetch('/vad/params',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});
  params=await r.json();msg('已应用（即时生效）');}
$('apply').onclick=apply;
$('reset').onclick=()=>{setParams({threshold:.5,threshold_low:.3,min_silence_duration_ms:700});apply();};
$('save').onclick=async()=>{await apply();const r=await fetch('/vad/save',{method:'POST'});const j=await r.json();msg(j.ok?'已写回 data/.config.yaml（重启后仍生效）':'写回失败:'+j.error);};
function msg(t){$('msg').textContent=t;setTimeout(()=>{if($('msg').textContent===t)$('msg').textContent='';},4000);}
// VAD 帧流
function connVad(){const es=new EventSource('/vad/stream');
  es.addEventListener('params',e=>setParams(JSON.parse(e.data)));
  es.onopen=()=>{$('conn').className='badge spk';$('conn').innerHTML='<span class="dot on"></span>已连接';};
  es.onerror=()=>{$('conn').className='badge idle';$('conn').innerHTML='<span class="dot"></span>重连中…';};
  es.onmessage=e=>{try{push(JSON.parse(e.data));}catch(_){}};}
// ASR 文本（复用已有 LLM trace 流）
function connAsr(){try{const es=new EventSource('/xiaozhi/llm/stream?kinds=query&replay=3');
  es.onmessage=e=>{try{const ev=JSON.parse(e.data);if(ev.kind==='query'&&ev.content){const d=document.createElement('div');d.textContent='🗣 '+ev.content;const box=$('asr');if(box.firstChild&&box.firstChild.style)box.innerHTML='';box.prepend(d);}}catch(_){}};
  }catch(_){}}
connVad();connAsr();
addEventListener('resize',draw);
</script></body></html>"""


KWS_HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>800M 服务端唤醒监控</title>
<style>
:root{--bg:#0f1320;--panel:#171c2e;--ink:#e7ecf5;--mut:#8a93a6;--spk:#39d98a;--slp:#5b8cff;--warn:#ffb454;--err:#ff5c6c}
*{box-sizing:border-box}body{margin:0;font:14px/1.6 -apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:820px;margin:0 auto;padding:16px}
h1{font-size:18px;margin:0 0 4px}.sub{color:var(--mut);font-size:12px;margin-bottom:12px}
.card{background:var(--panel);border:1px solid #232a40;border-radius:12px;padding:16px;margin-bottom:12px}
.badge{padding:4px 10px;border-radius:20px;font-size:13px;background:#222a42}.badge.on{background:rgba(57,217,138,.18);color:var(--spk)}
.state{height:96px;border-radius:12px;display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:800;background:#0b0e18}
.state.awake{background:rgba(57,217,138,.16);color:var(--spk)}.state.sleep{color:var(--slp)}
.row{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px}.row>div{flex:1;min-width:120px}
.big{font-size:30px;font-weight:800}
.log{max-height:300px;overflow:auto;font-size:13px;font-family:ui-monospace,Consolas,monospace}
.log div{padding:4px 0;border-bottom:1px dashed #232a40}
.t{color:var(--mut);margin-right:8px}
.tag{display:inline-block;min-width:84px}
.wake{color:var(--spk);font-weight:700}.ignore{color:var(--mut)}.proc{color:var(--warn)}.conn{color:var(--slp)}.disc{color:var(--err)}
small.k{color:var(--mut)}
</style></head><body><div class="wrap">
<h1>800M 服务端唤醒监控 <span id="conn" class="badge">连接中…</span></h1>
<div class="sub">设备已改为<b>常驻流式上传</b>，唤醒由<b>服务器从语音识别"小远小远"</b>判断（片上 OVKWS 阈值已弃用，本页不再调阈值）。说"再见/不聊了"回休眠，静默约 25s 也自动回休眠。</div>

<div class="card">
  <div class="state sleep" id="state">💤 休眠中（等"小远小远"）</div>
  <div class="row">
    <div><small class="k">唤醒次数</small><div class="big" id="wcnt">0</div></div>
    <div><small class="k">休眠时忽略</small><div class="big" id="icnt">0</div></div>
    <div><small class="k">设备重连次数</small><div class="big" id="ccnt">0</div></div>
  </div>
</div>

<div class="card">
  <div style="font-weight:600;margin-bottom:6px">实时：服务器听到了什么 + 怎么决策</div>
  <div class="log" id="log"><div style="color:var(--mut)">对着板子说话，这里实时显示 ASR 识别 + 唤醒/休眠决策…</div></div>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
let w=0,ig=0,cc=0;
function add(cls,tag,txt){
  const box=$('log');if(box.firstChild&&box.firstChild.style&&box.firstChild.style.color)box.innerHTML='';
  const d=document.createElement('div');
  d.innerHTML='<span class="t">'+new Date().toLocaleTimeString()+'</span><span class="tag '+cls+'">'+tag+'</span>'+(txt||'');
  box.prepend(d);while(box.children.length>200)box.removeChild(box.lastChild);
}
function setState(awake){const s=$('state');if(awake){s.className='state awake';s.textContent='🟢 已唤醒（正常对话中）';}else{s.className='state sleep';s.textContent='💤 休眠中（等"小远小远"）';}}
function conn(){const es=new EventSource('/kws/stream');
  es.onopen=()=>{$('conn').className='badge on';$('conn').textContent='已连接';};
  es.onerror=()=>{$('conn').className='badge';$('conn').textContent='重连中…';};
  es.onmessage=e=>{let ev;try{ev=JSON.parse(e.data);}catch(_){return;}
    if(ev.type==='asr'){
      if(ev.decision==='wake'){w++;$('wcnt').textContent=w;setState(true);add('wake','🔔 唤醒',ev.text);}
      else if(ev.decision==='sleep_ignore'){ig++;$('icnt').textContent=ig;add('ignore','💤 休眠忽略',ev.text);}
      else if(ev.decision==='awake_process'){add('proc','💬 已醒·送LLM',ev.text);}
    }else if(ev.type==='conn'){
      if(ev.event==='connect'){cc++;$('ccnt').textContent=cc;add('conn','🔌 设备连接','');}
      else{add('disc','❌ 设备断开','');setState(false);}
    }else if(ev.type==='sleep'){setState(false);add('ignore','😴 回到休眠','静默超时');}
  };}
conn();
</script></body></html>"""


DASH_HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>800M 调试总览</title>
<style>
:root{--bg:#0f1320;--panel:#171c2e;--ink:#e7ecf5;--mut:#8a93a6;--thr:#ff5c6c;--low:#ffb454;--spk:#39d98a;--acc:#5b8cff;--usr:#5b8cff;--bot:#39d98a;--think:#8a93a6;--tool:#ffb454}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:1180px;margin:0 auto;padding:14px}
h1{font-size:18px;margin:0 0 4px}.sub{color:var(--mut);font-size:12px;margin-bottom:12px}
.badge{padding:3px 9px;border-radius:20px;font-weight:600;font-size:12px;background:#222a42;color:var(--mut)}
.badge.on{background:rgba(57,217,138,.18);color:var(--spk)}.badge.off{background:rgba(255,92,108,.16);color:var(--thr)}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#444;margin-right:5px}.dot.on{background:var(--spk);box-shadow:0 0 8px var(--spk)}
.card{background:var(--panel);border:1px solid #232a40;border-radius:12px;padding:14px;margin-bottom:12px}
.h{font-weight:600;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:760px){.grid{grid-template-columns:1fr}}
.stats{display:flex;gap:10px;flex-wrap:wrap}
.stat{flex:1;min-width:120px;background:#0b0e18;border-radius:10px;padding:10px 12px}
.stat small{color:var(--mut);font-size:11px}.stat .big{font-size:26px;font-weight:800;line-height:1.1}
.chat{height:340px;overflow:auto;display:flex;flex-direction:column;gap:7px;padding-right:4px}
.msg{max-width:88%;padding:7px 11px;border-radius:12px;font-size:13px;white-space:pre-wrap;word-break:break-word}
.msg.u{align-self:flex-end;background:rgba(91,140,255,.16);border:1px solid #2c3a63}
.msg.b{align-self:flex-start;background:rgba(57,217,138,.13);border:1px solid #285a44}
.msg.tk{align-self:flex-start;background:#10141f;border:1px dashed #2a3350;color:var(--think);font-size:12px}
.msg.tl{align-self:flex-start;background:rgba(255,180,84,.12);border:1px solid #5a4a28;color:var(--low);font-size:12px;font-family:ui-monospace,Consolas,monospace}
.msg .rl{font-size:10px;color:var(--mut);margin-bottom:2px}
.log{height:340px;overflow:auto;font-size:13px;font-family:ui-monospace,Consolas,monospace}
.log div{padding:4px 0;border-bottom:1px dashed #232a40}
.t{color:var(--mut);margin-right:8px}.tag{display:inline-block;min-width:80px}
.wake{color:var(--spk);font-weight:700}.ignore{color:var(--mut)}.proc{color:var(--low)}.conn{color:var(--acc);font-weight:700}.disc{color:var(--thr)}
canvas{width:100%;height:190px;display:block;background:#0b0e18;border-radius:8px}
.legend{display:flex;gap:14px;font-size:11px;color:var(--mut);margin-top:6px;flex-wrap:wrap}
.legend i{display:inline-block;width:16px;height:3px;vertical-align:middle;margin-right:4px;border-radius:2px}
.ctl{margin:9px 0}.ctl label{display:flex;justify-content:space-between;font-size:13px;margin-bottom:4px}.ctl .v{color:var(--acc);font-weight:700}
input[type=range]{width:100%;accent-color:var(--acc)}
.hint{font-size:11px;color:var(--mut);margin-top:2px}
.btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
button{background:#222a42;color:var(--ink);border:1px solid #2c3550;border-radius:8px;padding:7px 12px;cursor:pointer;font-size:13px}
button.pri{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}
button.warn{background:rgba(255,92,108,.15);border-color:#5a2a32;color:var(--thr)}
button.mini{padding:2px 8px;font-size:11px}
button:active{transform:translateY(1px)}
.lvl{height:8px;background:#0b0e18;border-radius:6px;overflow:hidden;margin-top:6px}.lvl>div{height:100%;width:0;background:linear-gradient(90deg,#39d98a,#ffb454,#ff5c6c);transition:width .05s}
.mut{color:var(--mut)}
</style></head><body><div class="wrap">
<h1>800M 调试总览
  <span id="sse" class="badge"><span class="dot"></span>连接中…</span>
  <span id="dev" class="badge">设备 ?</span>
</h1>
<div class="sub">一页看全：设备唤醒/连接 · 对话(STT→LLM→TTS) · VAD 实时波形 · VAD/KWS 阈值热调。对着 800M 说「小远小远」。</div>

<div class="card"><div class="stats">
  <div class="stat"><small>设备状态</small><div class="big" id="devbig">—</div></div>
  <div class="stat"><small>唤醒/连接</small><div class="big" id="ccnt">0</div></div>
  <div class="stat"><small>对话轮次</small><div class="big" id="tcnt">0</div></div>
  <div class="stat"><small>VAD 状态</small><div class="big" id="vstate" style="font-size:18px;padding-top:6px">待命</div></div>
  <div class="stat"><small>麦克风电平</small><div class="lvl" style="margin-top:14px"><div id="lvlbar"></div></div></div>
</div></div>

<div class="grid">
  <div class="card">
    <div class="h">对话流 (STT→LLM→TTS) <button class="mini" id="clrChat">清空</button></div>
    <div class="chat" id="chat"><div class="mut">说「小远小远」唤醒后，这里出现 用户→思考→回答…</div></div>
  </div>
  <div class="card">
    <div class="h">设备 / 唤醒 / 连接 事件 <button class="mini" id="clrEv">清空</button></div>
    <div class="log" id="evlog"><div class="mut">设备连接(=唤醒)/断开/休眠事件…</div></div>
  </div>
</div>

<div class="card">
  <div class="h">VAD 实时波形（服务端断句）</div>
  <canvas id="cv" width="2000" height="190"></canvas>
  <div class="legend">
    <span><i style="background:#5b8cff"></i>VAD概率</span>
    <span><i style="background:#ff5c6c"></i>threshold</span>
    <span><i style="background:#ffb454"></i>threshold_low</span>
    <span><i style="background:#39d98a"></i>说话中</span>
    <span><i style="background:#fff"></i>↑句末触发</span>
    <span>触发 <b id="trig">0</b> · 误触(短促) <b id="glitch">0</b></span>
  </div>
</div>

<div class="grid">
  <div class="card">
    <div class="h">VAD 阈值（服务端，即时生效）</div>
    <div class="ctl"><label>threshold 说话判定 <span class="v" id="thrv">0.50</span></label>
      <input id="thr" type="range" min="0.1" max="0.95" step="0.01" value="0.5">
      <div class="hint">高=抗噪/抗回声(漏轻声)；低=灵敏(易被噪声误触)</div></div>
    <div class="ctl"><label>threshold_low 滞回下限 <span class="v" id="lowv">0.30</span></label>
      <input id="low" type="range" min="0.05" max="0.9" step="0.01" value="0.3">
      <div class="hint">低于此值才判"不说话"。低=字间不易断裂</div></div>
    <div class="ctl"><label>min_silence_duration_ms 句末静音 <span class="v"><span id="msvv">700</span>ms</span></label>
      <input id="msl" type="range" min="100" max="1500" step="10" value="700">
      <div class="hint">停顿多久算说完。低=响应快(可能切断换气)；高=不切碎</div></div>
    <div class="btns"><button class="pri" id="apply">应用</button><button id="reset">默认</button><button class="warn" id="save">写回配置</button></div>
    <div class="hint" id="msg" style="margin-top:6px"></div>
  </div>
  <div class="card">
    <div class="h">KWS 阈值（设备端 OVKWS 唤醒灵敏度）</div>
    <div class="ctl"><label>kws threshold <span class="v" id="kwv">0.60</span></label>
      <input id="kw" type="range" min="0.1" max="0.95" step="0.01" value="0.6">
      <div class="hint">低=更易唤醒(易误唤)；高=更难唤醒(漏唤)。改后设备约 5s 拉取热生效，无需重启。</div></div>
    <div class="btns"><button class="pri" id="kwapply">应用到设备</button></div>
    <div class="hint" id="kwmsg" style="margin-top:6px"></div>
    <div class="hint" style="margin-top:10px">说明：本机唤醒模式下，设备本地判「小远小远」才连服务器；此阈值即片上 OVKWS 灵敏度。服务端唤醒模式下此项无效。</div>
  </div>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
const now=()=>new Date().toLocaleTimeString();
/* ---------- 对话流 ---------- */
let curTk=null,tcnt=0,lastUser='';
function bubble(cls,role,txt){const box=$('chat');if(box.firstChild&&box.firstChild.className==='mut')box.innerHTML='';
  const d=document.createElement('div');d.className='msg '+cls;if(role)d.innerHTML='<div class="rl">'+role+'</div>';d.appendChild(document.createTextNode(txt));
  box.appendChild(d);box.scrollTop=box.scrollHeight;return d;}
function onLlm(ev){const k=ev.kind,c=ev.content||'';
  if(k==='asr'||k==='query'){if(c&&c!==lastUser){lastUser=c;bubble('u','🗣 用户',c);curTk=null;}}
  else if(k==='reasoning'){if(!curTk)curTk=bubble('tk','🤔 思考','');curTk.appendChild(document.createTextNode(c));$('chat').scrollTop=$('chat').scrollHeight;}
  else if(k==='tool_call'){bubble('tl','🔧 工具',(ev.tool_name||'')+' '+(ev.tool_arguments||''));curTk=null;}
  else if(k==='final'){bubble('b','🔊 小远 (TTS)',c);curTk=null;tcnt++;$('tcnt').textContent=tcnt;lastUser='';}}
function connLlm(){const es=new EventSource('/xiaozhi/llm/stream?kinds=asr,query,reasoning,tool_call,final&replay=15');
  es.onmessage=e=>{try{onLlm(JSON.parse(e.data));}catch(_){}};}
$('clrChat').onclick=()=>{$('chat').innerHTML='<div class="mut">已清空</div>';curTk=null;};
/* ---------- 设备/唤醒/连接事件 ---------- */
let cc=0;
function setDev(online){const b=$('dev');if(online){b.className='badge on';b.textContent='设备 在线(对话中)';$('devbig').textContent='🟢 在线';$('devbig').style.color='var(--spk)';}
  else{b.className='badge off';b.textContent='设备 本地监听';$('devbig').textContent='⚪ 监听';$('devbig').style.color='var(--mut)';}}
function evlog(cls,tag,txt){const box=$('evlog');if(box.firstChild&&box.firstChild.className==='mut')box.innerHTML='';
  const d=document.createElement('div');d.innerHTML='<span class="t">'+now()+'</span><span class="tag '+cls+'">'+tag+'</span>'+(txt||'');
  box.prepend(d);while(box.children.length>200)box.removeChild(box.lastChild);}
function connKws(){const es=new EventSource('/kws/stream');
  es.onopen=()=>{$('sse').className='badge on';$('sse').innerHTML='<span class="dot on"></span>已连接';};
  es.onerror=()=>{$('sse').className='badge';$('sse').innerHTML='<span class="dot"></span>重连中…';};
  es.onmessage=e=>{let ev;try{ev=JSON.parse(e.data);}catch(_){return;}
    if(ev.type==='conn'){if(ev.event==='connect'){cc++;$('ccnt').textContent=cc;evlog('conn','🔔 唤醒/连接','设备连上(本机唤醒=刚喊了唤醒词)');setDev(true);}
      else{evlog('disc','❌ 设备断开','会话结束→回本地监听');setDev(false);}}
    else if(ev.type==='asr'){if(ev.decision==='wake')evlog('wake','🔔 唤醒',ev.text);else if(ev.decision==='sleep_ignore')evlog('ignore','💤 休眠忽略',ev.text);else if(ev.decision==='awake_process')evlog('proc','💬 已醒·送LLM',ev.text);}
    else if(ev.type==='wake')evlog('wake','🔔 片上唤醒','idx='+ev.idx);
    else if(ev.type==='sleep'){evlog('ignore','😴 回到休眠','静默超时');setDev(false);}};}
$('clrEv').onclick=()=>{$('evlog').innerHTML='<div class="mut">已清空</div>';};
/* ---------- VAD 波形 ---------- */
const cv=$('cv'),cx=cv.getContext('2d');let W=cv.width,H=cv.height,frames=[],vevents=[],MAX=600;
let params={threshold:.5,threshold_low:.3,min_silence_duration_ms:700};
let lastSpeak=false,lastStop=false,trig=0,glitch=0,speakStart=0;
function draw(){cx.clearRect(0,0,W,H);const yp=p=>H-6-(H-12)*p,n=frames.length,step=W/MAX;
  cx.fillStyle='rgba(255,180,84,.08)';cx.fillRect(0,yp(params.threshold),W,yp(params.threshold_low)-yp(params.threshold));
  for(const[v,c]of[[params.threshold,'#ff5c6c'],[params.threshold_low,'#ffb454']]){cx.strokeStyle=c;cx.lineWidth=1.5;cx.setLineDash([6,5]);cx.beginPath();cx.moveTo(0,yp(v));cx.lineTo(W,yp(v));cx.stroke();cx.setLineDash([]);}
  cx.fillStyle='rgba(57,217,138,.14)';for(let i=0;i<n;i++){if(frames[i].speaking)cx.fillRect(i*step,0,step+1,H);}
  cx.strokeStyle='#5b8cff';cx.lineWidth=2;cx.beginPath();for(let i=0;i<n;i++){const x=i*step,y=yp(frames[i].prob);i?cx.lineTo(x,y):cx.moveTo(x,y);}cx.stroke();
  cx.strokeStyle='#fff';cx.lineWidth=1.5;for(const e of vevents){if(e.i>=frames.length-MAX){const x=(e.i-(frames.length-n))*step;cx.beginPath();cx.moveTo(x,0);cx.lineTo(x,H);cx.stroke();}}}
function push(f){frames.push(f);if(frames.length>MAX)frames.shift();
  const vs=$('vstate');if(f.speaking){vs.textContent='说话中';vs.style.color='var(--spk)';if(!lastSpeak)speakStart=performance.now();}
  else if(f.silence_ms>0){vs.textContent='等句末';vs.style.color='var(--low)';}else{vs.textContent='待命';vs.style.color='var(--mut)';}
  $('lvlbar').style.width=Math.min(100,(f.rms||0)*350)+'%';
  if(f.stop&&!lastStop){trig++;$('trig').textContent=trig;vevents.push({i:frames.length-1});if(vevents.length>40)vevents.shift();const dur=performance.now()-speakStart;if(dur<350){glitch++;$('glitch').textContent=glitch;}}
  lastStop=f.stop;lastSpeak=f.speaking;draw();}
function setParams(p){params=p;$('thr').value=p.threshold;$('low').value=p.threshold_low;$('msl').value=p.min_silence_duration_ms;
  $('thrv').textContent=(+p.threshold).toFixed(2);$('lowv').textContent=(+p.threshold_low).toFixed(2);$('msvv').textContent=p.min_silence_duration_ms;}
['thr','low','msl'].forEach(id=>$(id).addEventListener('input',()=>{$('thrv').textContent=(+$('thr').value).toFixed(2);$('lowv').textContent=(+$('low').value).toFixed(2);$('msvv').textContent=$('msl').value;}));
async function applyVad(){const b={threshold:+$('thr').value,threshold_low:+$('low').value,min_silence_duration_ms:+$('msl').value};
  const r=await fetch('/vad/params',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});params=await r.json();vmsg('已应用（即时生效）');}
$('apply').onclick=applyVad;
$('reset').onclick=()=>{setParams({threshold:.5,threshold_low:.3,min_silence_duration_ms:700});applyVad();};
$('save').onclick=async()=>{await applyVad();const r=await fetch('/vad/save',{method:'POST'});const j=await r.json();vmsg(j.ok?'已写回 data/.config.yaml（重启仍生效）':'写回失败:'+j.error);};
function vmsg(t){$('msg').textContent=t;setTimeout(()=>{if($('msg').textContent===t)$('msg').textContent='';},4000);}
function connVad(){const es=new EventSource('/vad/stream');
  es.addEventListener('params',e=>setParams(JSON.parse(e.data)));
  es.onmessage=e=>{try{push(JSON.parse(e.data));}catch(_){}};}
/* ---------- KWS 阈值 ---------- */
$('kw').addEventListener('input',()=>$('kwv').textContent=(+$('kw').value).toFixed(2));
async function initKw(){try{const r=await fetch('/kws/threshold');const j=await r.json();$('kw').value=j.threshold;$('kwv').textContent=(+j.threshold).toFixed(2);}catch(_){}}
$('kwapply').onclick=async()=>{const r=await fetch('/kws/threshold',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({threshold:+$('kw').value})});const j=await r.json();$('kwmsg').textContent='已下发 '+(+j.threshold).toFixed(2)+'，设备约 5s 后热生效';setTimeout(()=>$('kwmsg').textContent='',5000);};
/* ---------- start ---------- */
setDev(false);connKws();connLlm();connVad();initKw();addEventListener('resize',draw);
</script></body></html>"""
