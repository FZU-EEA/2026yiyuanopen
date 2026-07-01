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
