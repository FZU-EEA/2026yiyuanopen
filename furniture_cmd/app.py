#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
家具控制指令抽取 + 历史对话展示服务 (独立, 纯标准库) — 双轨版
两条命令来源:
  [主轨·已执行] 读小智 tool_call (小远真实调用的控制类工具, 接地可信), executed=1
  [辅轨·推测]   DeepSeek 从 ASR 文本抽取的控制意图 (未执行, 仅推测), executed=0
页面分区 + 徽章标注执行态。不修改正在运行的小智服务, 只读它的对外 API。
"""
import os, json, time, hmac, hashlib, sqlite3, threading, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ===================== 配置 =====================
XZ_BASE   = "http://127.0.0.1:8003"
XZ_PREFIX = "/xiaozhi/api/v1"
KEY_ID    = "ext_5e7ebe6c"
SECRET    = "2b75269c6dc7b4e3a96b5449d909159faa7bf1c958c32d21c7d2167eba502d78"

DS_URL    = "https://api.deepseek.com/chat/completions"
DS_KEY    = os.environ.get("DS_KEY", "")
DS_MODEL  = "deepseek-v4-flash"

# ---- 板子(智能家居 FastAPI 后端)控制 ----
# 经云端反向 SSH 隧道指向板子 127.0.0.1:8765;回环访问 -> 后端视为 loopback,
# 绕过 AR_TOKEN 网关,无需鉴权。下发后板子会广播 /api/ws, WebUI 实时同步。
BOARD_API    = os.environ.get("BOARD_API", "http://127.0.0.1:18765")
AUTO_EXECUTE = os.environ.get("AUTO_EXECUTE", "1") == "1"  # 识别到控制指令即下发到板子
DEV_CACHE_TTL = 30.0                                       # 板子设备列表缓存秒数

POLL_INTERVAL = 0.5
HISTORY_OVERLAP = 120.0
WEB_PORT  = 8010
# 只绑回环: WebUI 经 nginx /voice/ 代理(带 Basic Auth)访问, 公网直连 :8010 被关闭
# (避免对话历史/家庭语音内容裸暴露公网)。需要公网直连可设 FURNITURE_BIND=0.0.0.0。
BIND_ADDR = os.environ.get("FURNITURE_BIND", "127.0.0.1")
DB_PATH   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "furniture.db")
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

# 只把这些工具视作「设备/家具控制」(接地、可执行)。web_search/天气/新闻/时间等非控制工具忽略。
CONTROL_TOOLS = {"play_music", "hass_set_state", "hass_play_music", "call_device"}
# hass_set_state 的动作类型 -> 中文命令
HASS_ACTION = {
    "turn_on": "打开", "turn_off": "关闭",
    "brightness_up": "调亮", "brightness_down": "调暗", "brightness_value": "亮度调到{input}",
    "volume_up": "调高音量", "volume_down": "调低音量", "volume_set": "音量调到{input}",
    "set_kelvin": "色温调到{input}", "set_color": "设置颜色",
    "pause": "暂停", "continue": "继续", "volume_mute": "静音切换",
}

EXTRACT_SYS = (
    "你是智能家居语音助手的「家具控制指令抽取器」。\n"
    "输入是用户对语音助手说的一句话。你要判断这句话是否在表达【控制某个家具/家电/设备】的意图"
    "(例如开关灯、调亮度、调温度、开关空调/窗帘/电视/风扇、调音量等)。\n"
    "只输出一个 JSON 对象, 不要任何多余文字:\n"
    '若是控制意图: {"is_command": true, "object": "控制对象", "command": "控制命令"}\n'
    '若不是(闲聊/提问/问候/与设备控制无关): {"is_command": false}\n'
    "要求: object 是被控制的对象(尽量含位置, 如「客厅灯」「卧室空调」), command 是动作(如「打开」「关闭」「亮度调到50%」「温度调到26度」)。"
)

# 接地解析: 给定板子真实【设备清单】+【场景清单】, 把一句话解析成可执行操作(选真实 id)。
RESOLVE_SYS = (
    "你是智能家居「指令解析器」。给你板子上的【真实设备清单】和【场景清单】, 以及【用户的一句话】。\n"
    "一句话可能包含多个指令,把每一个都解析出来。只输出一个 JSON, 不要多余文字:\n"
    '有指令: {"is_command": true, "commands": [ 指令1, 指令2, ... ]}  —— 按说话顺序, 一条动作一个数组元素\n'
    '  设备指令: {"target": "device", "id": "设备id", "op": "on|off|toggle|set|color|effect|volup|voldown", "value": 数字或null, "rgb": [r,g,b]或null, "effect": "名称"或null}\n'
    '  场景指令: {"target": "scene", "id": "场景id"}\n'
    '都不是(闲聊/提问/听不清/无匹配): {"is_command": false}\n'
    "规则:\n"
    "- id 必须严格来自对应清单, 不得编造。\n"
    "- 一句话含多个动作时(如「打开灯带并关掉窗帘」「开插座、电视音量调大」), 每个动作都作为一条放进 commands 数组, 一个都不漏, 按说话顺序。\n"
    "- 场景用于整屋情景: 「我回家了/到家了」→回家, 「我走了/出门了」→离家, 「睡觉了/晚安」→睡眠, 「看电影」→影院 等; 优先在场景清单里找最贴切的。\n"
    "- 单个设备的开关/调节用 device: op=on 开, off 关, toggle 切换, set 设为某数值(亮度/温度/开度); set 时 value 落在该设备 min~max 内。\n"
    "- 多色台灯(type=colorlamp)额外支持: op=color 配 rgb=[r,g,b](0-255,颜色词转RGB,如红[255,0,0]/绿[0,255,0]/蓝[0,0,255]/暖白[255,180,80]/紫[160,32,240]); op=effect 配 effect(呼吸=breath,彩虹/循环/渐变=rainbow_cycle,流水/跑马灯/追逐=rainbow_chase,常亮/静态=static,关灯效=off); op=set 配 value(0-100亮度)。\n"
    "- 米家智能插座(type=miplug): op=on/off/toggle 控制通断。\n"
    "- 小米电视/显示器(type=mitv): op=on/off 开关机; 音量用 op=volup(调大)/voldown(调小),可带 value=按几下(默认3);电视音量是遥控按键加减、没有绝对值。\n"
    "- 结合房间消歧(如「客厅的灯」对应客厅那盏 light)。"
)

# ===================== DB =====================
_db_lock = threading.Lock()
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with _db_lock, db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS dialogues(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ukey TEXT UNIQUE, session_id TEXT, device_id TEXT, ts REAL,
            user_text TEXT, assistant_text TEXT, processed INTEGER DEFAULT 0,
            processed_board INTEGER DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS commands(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dkey TEXT UNIQUE,               -- 去重键: tool:<hash> / asr:<ukey>
            src TEXT,                       -- 'tool' | 'asr'
            executed INTEGER DEFAULT 0,     -- 1=已执行(工具) 0=推测(ASR)
            ts REAL, device_id TEXT,
            obj TEXT, command TEXT, raw_user TEXT, tool_name TEXT)""")
        # 接地后真正下发到板子的指令(设备或场景)
        c.execute("""CREATE TABLE IF NOT EXISTS board_cmds(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ukey TEXT UNIQUE, ts REAL, user_text TEXT,
            target TEXT,                    -- 'device' | 'scene'
            device_id TEXT, device_name TEXT, room TEXT,
            op TEXT, value REAL,
            ok INTEGER,                     -- 1=成功 0=失败 NULL=未执行
            detail TEXT, result_state TEXT)""")
        # 老库平滑升级: 补 processed_board 列
        cols = [r[1] for r in c.execute("PRAGMA table_info(dialogues)").fetchall()]
        if "processed_board" not in cols:
            c.execute("ALTER TABLE dialogues ADD COLUMN processed_board INTEGER DEFAULT 0")
            # 一次性: 历史对话不回放, 标记为已处理; 只对部署后的新语音指令下发
            c.execute("UPDATE dialogues SET processed_board=1")
        # 老 board_cmds 补 target / result_state 列
        bcols = [r[1] for r in c.execute("PRAGMA table_info(board_cmds)").fetchall()]
        if "target" not in bcols:
            c.execute("ALTER TABLE board_cmds ADD COLUMN target TEXT DEFAULT 'device'")
        if "result_state" not in bcols:
            c.execute("ALTER TABLE board_cmds ADD COLUMN result_state TEXT DEFAULT ''")
        c.execute("CREATE INDEX IF NOT EXISTS idx_dlg_ts ON dialogues(ts)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_cmd_ts ON commands(ts)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_brd_ts ON board_cmds(ts)")

# ===================== 小智 API (HMAC) =====================
def sign_get(path):
    ts = str(int(time.time()))
    sts = "%s\nGET\n%s\n%s" % (ts, path, EMPTY_SHA)
    sig = hmac.new(SECRET.encode(), sts.encode(), hashlib.sha256).hexdigest()
    return {"X-Api-Key": KEY_ID, "X-Timestamp": ts, "X-Signature": sig}

def api_get(path, query=""):
    req = urllib.request.Request(XZ_BASE + path + query, headers=sign_get(path))
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))

# ===================== DeepSeek 抽取 =====================
def _ds_parse(req):
    """调 DeepSeek 并解析返回的 JSON;空/坏响应重试一次,仍失败返回 None(不抛异常、不崩 poller)。"""
    for _ in range(2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
            content = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
            if content.startswith("```"):
                content = content.strip("`"); content = content[content.find("{"):content.rfind("}") + 1]
            if content:
                return json.loads(content)
        except Exception:
            pass
    return None


def extract_command(user_text):
    body = json.dumps({
        "model": DS_MODEL,
        "messages": [
            {"role": "system", "content": EXTRACT_SYS},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0, "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(DS_URL, data=body, method="POST", headers={
        "Authorization": "Bearer " + DS_KEY, "Content-Type": "application/json"})
    obj = _ds_parse(req)
    if obj and obj.get("is_command"):
        return {"object": str(obj.get("object", "")).strip(),
                "command": str(obj.get("command", "")).strip()}
    return None

# ===================== 板子(设备 + 场景)控制 =====================
_dev_cache = {"ts": 0.0, "devices": [], "by_id": {}, "scenes": [], "by_scene": {}}

def board_devices(force=False):
    """拉取板子设备+场景清单(带缓存)。返回设备列表 [{id,name,type,room,on,value,min,max,unit}]; 场景另存缓存。"""
    now = time.time()
    if not force and _dev_cache["devices"] and now - _dev_cache["ts"] < DEV_CACHE_TTL:
        return _dev_cache["devices"]
    req = urllib.request.Request(BOARD_API + "/api/state")
    with urllib.request.urlopen(req, timeout=8) as r:
        s = json.loads(r.read().decode("utf-8"))
    devs = []
    for room in s.get("rooms", []):
        for d in room.get("devices", []):
            devs.append({"id": d["id"], "name": d.get("name", ""), "type": d.get("type", ""),
                         "room": room.get("name", ""), "on": bool(d.get("on")),
                         "value": d.get("value"), "min": d.get("min"), "max": d.get("max"),
                         "unit": d.get("unit", "")})
    try:  # 多色台灯挂在独立 /api/lamps,合并进目录让语音能接地
        with urllib.request.urlopen(urllib.request.Request(BOARD_API + "/api/lamps"), timeout=8) as _lr:
            _lj = json.loads(_lr.read().decode("utf-8"))
        for _lp in _lj.get("lamps", []):
            _suf = _lp.get("suffix", ""); _st = _lp.get("state", {})
            if not _suf:
                continue
            devs.append({"id": "lamp:" + _suf, "name": "多色台灯", "type": "colorlamp",
                         "room": "书房", "on": bool(_st.get("power")),
                         "value": int(round((_st.get("brightness") or 0) * 100)),
                         "min": 0, "max": 100, "unit": "%"})
    except Exception:
        pass
    try:  # 米家设备挂在独立 /api/xiaomi,把可控的合并进目录
        with urllib.request.urlopen(urllib.request.Request(BOARD_API + "/api/xiaomi/devices"), timeout=8) as _xr:
            _xj = json.loads(_xr.read().decode("utf-8"))
        for _x in _xj.get("devices", []):
            if not _x.get("controllable"):
                continue
            _did = _x.get("did", "")
            _knd = "mitv" if _x.get("type") == "tv" else "miplug"
            devs.append({"id": "mi:" + _did, "name": _x.get("name", "米家设备"), "type": _knd,
                         "room": "", "on": bool(_x.get("on")),
                         "value": None, "min": None, "max": None, "unit": ""})
    except Exception:
        pass
    scenes = [{"id": sc["id"], "name": sc.get("name", "")} for sc in s.get("scenes", [])]
    _dev_cache.update(ts=now, devices=devs, by_id={d["id"]: d for d in devs},
                      scenes=scenes, by_scene={sc["id"]: sc for sc in scenes})
    return devs

def resolve_command(user_text):
    """用 DeepSeek + 真实设备/场景清单接地一句话。返回:
       {"target":"device","id","op","value","reason"} | {"target":"scene","id","reason"} | None"""
    devs = board_devices()
    dev_cat = [{"id": d["id"], "name": d["name"], "room": d["room"], "type": d["type"],
                "on": d["on"], "min": d["min"], "max": d["max"], "unit": d["unit"]} for d in devs]
    scn_cat = [{"id": s["id"], "name": s["name"]} for s in _dev_cache["scenes"]]
    body = json.dumps({
        "model": DS_MODEL,
        "messages": [
            {"role": "system", "content": RESOLVE_SYS},
            {"role": "user", "content": "设备清单:\n" + json.dumps(dev_cat, ensure_ascii=False)
                                        + "\n场景清单:\n" + json.dumps(scn_cat, ensure_ascii=False)
                                        + "\n\n用户的话: " + user_text},
        ],
        "temperature": 0, "max_tokens": 512,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(DS_URL, data=body, method="POST", headers={
        "Authorization": "Bearer " + DS_KEY, "Content-Type": "application/json"})
    o = _ds_parse(req)
    if not o or not o.get("is_command"):
        return []
    raw = o.get("commands")
    if not isinstance(raw, list):
        raw = [o]   # 兼容旧格式(单条指令在顶层)
    out = []
    for cc in raw:
        if not isinstance(cc, dict):
            continue
        target = str(cc.get("target", "device")).strip().lower()
        rid = str(cc.get("id", "")).strip()
        if target == "scene":
            if rid in _dev_cache["by_scene"]:
                out.append({"target": "scene", "id": rid, "reason": cc.get("reason", "")})
            continue
        if rid not in _dev_cache["by_id"]:
            continue
        op = str(cc.get("op", "")).strip().lower()
        if op not in ("on", "off", "toggle", "set", "color", "effect", "volup", "voldown"):
            op = "toggle"
        out.append({"target": "device", "id": rid, "op": op, "value": cc.get("value"),
                    "rgb": cc.get("rgb"), "effect": cc.get("effect"), "reason": cc.get("reason", "")})
    return out

def _board_call(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BOARD_API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.status, r.read().decode("utf-8")

def _dev_state_text(device_id):
    """执行后回执: 抓板子最新状态, 转成「开 80%」这样的人话。"""
    try:
        for x in board_devices(force=True):
            if x["id"] == device_id:
                on = "开" if x["on"] else "关"
                lo, hi, unit = x.get("min"), x.get("max"), x.get("unit") or ""
                if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and hi > lo:
                    return "%s · %s%s" % (on, int(round(x.get("value") or 0)), unit)
                return on
    except Exception:
        pass
    return ""

def _exec_xiaomi(did, op, value, res):
    """米家: 插座/电视开关走 prop power; 电视音量走 action 遥控键。"""
    if op in ("volup", "voldown"):
        key = "key_vol_up" if op == "volup" else "key_vol_down"
        n = int(value) if isinstance(value, (int, float)) and value else 3
        n = max(1, min(15, n))
        for _ in range(n):
            _board_call("POST", "/api/xiaomi/%s/action" % did, {"action": key})
        return True, "mi %s x%d" % (key, n), ("音量+" if op == "volup" else "音量-")
    want = True if op == "on" else (False if op == "off" else None)
    if want is None:
        cur = _dev_cache["by_id"].get("mi:" + did, {}).get("on")
        want = not bool(cur)
    _board_call("POST", "/api/xiaomi/%s/prop" % did, {"prop": "power", "value": bool(want)})
    return True, "mi power %s" % want, ("开" if want else "关")


def _exec_lamp(suf, op, value, res):
    """多色台灯 -> /api/lamps/{suffix}/{power,color,effect,brightness}。"""
    if op == "color" and res.get("rgb"):
        rgb = [max(0, min(255, int(x))) for x in list(res["rgb"])[:3]]
        _board_call("POST", "/api/lamps/%s/color" % suf, {"rgb": rgb})
        return True, "lamp color %s" % rgb, "已变色"
    if op == "effect" and res.get("effect"):
        eff = str(res["effect"]).strip()
        _board_call("POST", "/api/lamps/%s/effect" % suf, {"effect": eff})
        return True, "lamp effect %s" % eff, eff
    if op == "set" and value is not None:
        v = max(0.0, min(1.0, float(value) / 100.0))
        _board_call("POST", "/api/lamps/%s/brightness" % suf, {"value": v})
        return True, "lamp bright %s" % value, "亮度%d%%" % int(value)
    want = True if op == "on" else (False if op == "off" else None)
    if want is None:
        want = True
        for _x in board_devices(force=True):
            if _x["id"] == "lamp:" + suf:
                want = not _x["on"]; break
    _board_call("POST", "/api/lamps/%s/power" % suf, {"on": bool(want)})
    return True, "lamp power %s" % want, ("开" if want else "关")


def execute_command(res):
    """执行 res(设备或场景)。返回 (ok, detail, result_state)。"""
    try:
        if res["target"] == "scene":
            _board_call("POST", "/api/scenes/%s/activate" % res["id"])
            return True, "scene activated", "已激活"
        device_id, op, value = res["id"], res["op"], res.get("value")
        if device_id.startswith("lamp:"):
            return _exec_lamp(device_id.split(":", 1)[1], op, value, res)
        if device_id.startswith("mi:"):
            return _exec_xiaomi(device_id.split(":", 1)[1], op, value, res)
        d = _dev_cache["by_id"].get(device_id)
        if op == "set" and value is not None:
            lo = d.get("min") if d else None; hi = d.get("max") if d else None
            v = float(value)
            if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and hi > lo:
                v = max(lo, min(hi, v))
            _board_call("PUT", "/api/devices/%s/value" % device_id, {"value": v, "turn_on_if_needed": True})
            return True, "set value=%s" % v, _dev_state_text(device_id)
        # on/off/toggle -> 用 toggle 实现, 先取最新 on 状态避免空翻
        cur = None
        try:
            for x in board_devices(force=True):
                if x["id"] == device_id:
                    cur = x["on"]; break
        except Exception:
            cur = d["on"] if d else None
        if op == "on" and cur is True:
            return True, "already on", _dev_state_text(device_id)
        if op == "off" and cur is False:
            return True, "already off", _dev_state_text(device_id)
        _board_call("POST", "/api/devices/%s/toggle" % device_id)
        return True, "toggled (%s)" % op, _dev_state_text(device_id)
    except urllib.error.HTTPError as e:
        return False, "HTTP %s" % e.code, ""
    except Exception as e:
        return False, str(e), ""

def process_board_exec():
    """对未处理对话: 接地解析 -> (可选)下发板子 -> 记入 board_cmds。"""
    fresh = time.time() - 600.0   # 只下发最近 10 分钟内的语音指令, 避免回放陈旧命令
    with _db_lock, db() as c:
        todo = c.execute("SELECT ukey,device_id,ts,user_text FROM dialogues"
                         " WHERE processed_board=0 AND user_text!='' AND ts > ?"
                         " ORDER BY ts LIMIT 10", (fresh,)).fetchall()
        # 太旧的未处理对话直接标记掉, 不执行
        c.execute("UPDATE dialogues SET processed_board=1 WHERE processed_board=0 AND ts <= ?", (fresh,))
    for row in todo:
        try:
            cmds = resolve_command(row["user_text"])
        except Exception as e:
            _state["last_err"] = "resolve: %s" % e
            time.sleep(1.0)
            continue  # 不标记 processed, 下轮重试
        for _i, res in enumerate(cmds):
            if res["target"] == "scene":
                sc = _dev_cache["by_scene"].get(res["id"], {})
                tid, name, room, op, value = res["id"], sc.get("name", ""), "场景", "activate", None
            else:
                dev = _dev_cache["by_id"].get(res["id"], {})
                tid, name, room, op, value = res["id"], dev.get("name", ""), dev.get("room", ""), res["op"], res.get("value")
            ok, detail, result_state = (None, "未执行(AUTO_EXECUTE=0)", "")
            if AUTO_EXECUTE:
                ok, detail, result_state = execute_command(res)
            with _db_lock, db() as c:
                cur = c.execute("INSERT OR IGNORE INTO board_cmds"
                                "(ukey,ts,user_text,target,device_id,device_name,room,op,value,ok,detail,result_state)"
                                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                                ("brd:" + row["ukey"] + ":" + str(_i), row["ts"], row["user_text"], res["target"], tid,
                                 name, room, op, (None if value is None else float(value)),
                                 (1 if ok else (0 if ok is False else None)), detail, result_state))
                if cur.rowcount and ok:
                    _state["n_board"] = _state.get("n_board", 0) + 1
        with _db_lock, db() as c:
            c.execute("UPDATE dialogues SET processed_board=1 WHERE ukey=?", (row["ukey"],))

# ===================== 工具调用 -> 命令 映射 =====================
def _as_dict(args):
    if isinstance(args, dict): return args
    if isinstance(args, str):
        try: return json.loads(args)
        except Exception: return {}
    return {}

def map_tool(tool_name, args):
    """把一个控制类 tool_call 映射成 (对象, 命令); 非控制工具返回 None。"""
    a = _as_dict(args)
    if tool_name in ("play_music", "hass_play_music"):
        song = a.get("song_name") or a.get("name") or ""
        if song in ("", "random", "随机"):
            return ("音乐播放器", "随机播放")
        return ("音乐播放器", "播放 " + str(song))
    if tool_name == "hass_set_state":
        state = a.get("state") if isinstance(a.get("state"), dict) else a
        atype = str(state.get("type", "")).strip()
        inp = state.get("input")
        cmd = HASS_ACTION.get(atype, atype or "控制")
        if "{input}" in cmd:
            cmd = cmd.replace("{input}", str(inp))
        obj = (a.get("entity_id") or a.get("name") or state.get("entity_id")
               or state.get("name") or "设备")
        return (str(obj), cmd)
    if tool_name == "call_device":
        return (str(a.get("device") or a.get("name") or "设备"),
                str(a.get("action") or a.get("command") or "控制"))
    return None

# ===================== 轮询 =====================
_state = {"last_ts": 0.0, "last_poll": 0.0, "last_err": "",
          "n_tool": 0, "n_asr": 0, "n_board": 0}

def ingest_dialogues():
    since = max(0.0, _state["last_ts"] - HISTORY_OVERLAP)
    res = api_get(XZ_PREFIX + "/dialogue", "?limit=500&since=%d" % int(since))
    rows = []
    for s in res.get("sessions", []):
        sid = s.get("session_id", ""); dev = s.get("device_id", "")
        for t in s.get("turns", []):
            ts = float(t.get("ts", 0) or 0)
            user = (t.get("asr") or t.get("query") or "").strip()
            asst = (t.get("answer") or "").strip()
            if not user and not asst:
                continue
            ukey = "%s|%.3f|%s" % (sid, ts, hashlib.md5(user.encode()).hexdigest()[:8])
            rows.append((ukey, sid, dev, ts, user, asst))
            if ts > _state["last_ts"]:
                _state["last_ts"] = ts
    if rows:
        with _db_lock, db() as c:
            for r in rows:
                c.execute("INSERT OR IGNORE INTO dialogues"
                          "(ukey,session_id,device_id,ts,user_text,assistant_text)"
                          " VALUES(?,?,?,?,?,?)", r)

def ingest_tool_calls():
    """主轨: 读小智真实 tool_call, 控制类的入库为 已执行。"""
    res = api_get(XZ_PREFIX + "/llm", "?limit=400&include=tool")
    for it in res.get("items", []):
        if it.get("kind") != "tool_call":
            continue
        name = it.get("tool_name", "")
        if name not in CONTROL_TOOLS:
            continue
        args = it.get("tool_arguments")
        mapped = map_tool(name, args)
        if not mapped:
            continue
        obj, cmd = mapped
        ts = float(it.get("ts", 0) or 0)
        dev = it.get("device_id", "") or ""
        sig = hashlib.md5(("%s|%s|%s" % (ts, name, json.dumps(_as_dict(args), sort_keys=True, ensure_ascii=False))).encode()).hexdigest()[:12]
        dkey = "tool:" + sig
        with _db_lock, db() as c:
            cur = c.execute("INSERT OR IGNORE INTO commands"
                            "(dkey,src,executed,ts,device_id,obj,command,raw_user,tool_name)"
                            " VALUES(?,?,1,?,?,?,?,?,?)",
                            (dkey, "tool", ts, dev, obj, cmd, it.get("content", ""), name))
            if cur.rowcount:
                _state["n_tool"] += 1

def process_asr_extraction():
    """辅轨: 对未处理对话做 DeepSeek 抽取, 命中则入库为 推测·未执行。"""
    with _db_lock, db() as c:
        todo = c.execute("SELECT ukey,device_id,ts,user_text FROM dialogues"
                         " WHERE processed=0 AND user_text!='' ORDER BY ts LIMIT 20").fetchall()
    for row in todo:
        try:
            cmd = extract_command(row["user_text"])
        except Exception as e:
            _state["last_err"] = "llm: %s" % e
            time.sleep(1.0)
            continue
        with _db_lock, db() as c:
            if cmd and (cmd["object"] or cmd["command"]):
                cur = c.execute("INSERT OR IGNORE INTO commands"
                                "(dkey,src,executed,ts,device_id,obj,command,raw_user,tool_name)"
                                " VALUES(?,?,0,?,?,?,?,?,NULL)",
                                ("asr:" + row["ukey"], "asr", row["ts"], row["device_id"],
                                 cmd["object"], cmd["command"], row["user_text"]))
                if cur.rowcount:
                    _state["n_asr"] += 1
            c.execute("UPDATE dialogues SET processed=1 WHERE ukey=?", (row["ukey"],))

def poller():
    while True:
        try:
            ingest_dialogues()
            ingest_tool_calls()
            _state["last_poll"] = time.time(); _state["last_err"] = ""
        except Exception as e:
            _state["last_err"] = "ingest: %s" % e
        try:
            process_board_exec()     # 接地解析 + 下发板子(优先执行, 先控设备, 不等 extract)
        except Exception as e:
            _state["last_err"] = "board: %s" % e
        try:
            process_asr_extraction()   # 抽取历史(放后面, 不阻塞下发)
        except Exception as e:
            _state["last_err"] = "asr: %s" % e
        time.sleep(POLL_INTERVAL)

# ===================== Web =====================
PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>家具控制 · 对话与命令</title>
<style>
:root{--bg:#0e1116;--card:#171c24;--line:#252c37;--mut:#8b97a7;--ac:#4f9cf9;--ok:#39d98a;--warn:#f0a23c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#e6edf3;
font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
header{padding:14px 20px;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:14px;flex-wrap:wrap}
h1{font-size:17px;margin:0}.stat{color:var(--mut);font-size:12px}
.wrap{display:grid;grid-template-columns:1.25fr 1fr;gap:16px;padding:16px;max-width:1320px;margin:0 auto}
@media(max-width:880px){.wrap{grid-template-columns:1fr}}
.col h2{font-size:13px;color:var(--mut);text-transform:uppercase;letter-spacing:.5px;margin:0 0 10px}
.turn{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:10px}
.turn .u{color:#e6edf3}.turn .a{color:#a9b6c6;margin-top:4px}
.turn .meta{color:var(--mut);font-size:11px;margin-top:6px;display:flex;gap:10px}
.tag{display:inline-block;border-radius:6px;padding:1px 7px;font-size:11px}
.tag.ok{background:#16331f;color:var(--ok);border:1px solid #2c4630}
.tag.guess{background:#33280f;color:var(--warn);border:1px solid #4a3a17}
.tag.board{background:#10243f;color:var(--ac);border:1px solid #1d3a5f}
.cmd.board{border-left:3px solid var(--ac)} .cmd.fail{border-left:3px solid #f56b6b}
.cmd .ok2{color:var(--ok);font-weight:600}.cmd .bad2{color:#f56b6b;font-weight:600}
.grp{font-size:12px;color:var(--mut);margin:14px 0 8px;display:flex;align-items:center;gap:8px}
.grp .ln{flex:1;height:1px;background:var(--line)}
.cmd{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-bottom:9px}
.cmd.exec{border-left:3px solid var(--ok)} .cmd.guess{border-left:3px solid var(--warn)}
.cmd .l{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.obj{font-weight:600;color:#fff}.arrow{color:var(--mut)}.act{color:var(--ac);font-weight:600}
.cmd .raw{color:var(--mut);font-size:12px;margin-top:5px}.cmd .meta{color:var(--mut);font-size:11px;margin-top:4px}
.empty{color:var(--mut);padding:14px;text-align:center;font-size:12px}
b.dot{width:8px;height:8px;border-radius:50%;display:inline-block;background:var(--ok)}
b.dot.bad{background:#f56b6b}
</style></head><body>
<header><h1>🏠 家具控制 · 对话与命令</h1>
<span class="stat"><b class="dot" id="dot"></b> <span id="status">连接中…</span></span></header>
<div class="wrap">
<div class="col"><h2>历史对话（用户 ↔ 小远）</h2><div id="dlg"></div></div>
<div class="col"><h2>抽取出的控制命令</h2>
  <div class="grp"><span class="tag board">⚡ 已下发板子</span>语音接地后真正控制板子 · 实时同步到 WebUI<span class="ln"></span></div>
  <div id="cmdBoard"></div>
  <div class="grp"><span class="tag ok">✅ 小远工具</span>小远真实工具调用（音乐/HA 等）<span class="ln"></span></div>
  <div id="cmdExec"></div>
  <div class="grp"><span class="tag guess">🔶 推测</span>ASR 抽取 · 未执行（仅参考）<span class="ln"></span></div>
  <div id="cmdGuess"></div>
</div></div>
<script>
function esc(s){return (s||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function tfmt(ts){if(!ts)return'';return new Date(ts*1000).toLocaleString('zh-CN',{hour12:false})}
function cmdCard(m){
  var cls=m.executed?'exec':'guess';
  return '<div class="cmd '+cls+'"><div class="l"><span class="obj">'+esc(m.obj||'?')+
   '</span><span class="arrow">＋</span><span class="act">'+esc(m.command||'?')+'</span>'+
   (m.tool_name?'<span class="tag ok">'+esc(m.tool_name)+'</span>':'')+'</div>'+
   '<div class="raw">'+(m.executed?'小远调用':'原话')+'：'+esc(m.raw_user)+'</div>'+
   '<div class="meta">'+tfmt(m.ts)+(m.device_id?' · '+esc(m.device_id):'')+'</div></div>';
}
var OPNAME={on:'打开',off:'关闭',toggle:'切换',set:'设为'};
function boardCard(m){
  var ok=m.ok===1, fail=m.ok===0;
  var badge=ok?'<span class="ok2">✓ 已下发</span>':(fail?'<span class="bad2">✗ '+esc(m.detail||'失败')+'</span>':'<span style="color:var(--mut)">○ 未执行</span>');
  var act=(OPNAME[m.op]||m.op)+(m.value!=null?(' '+m.value):'');
  return '<div class="cmd board'+(fail?' fail':'')+'"><div class="l">'+
   '<span class="obj">'+esc((m.room?m.room+'·':'')+(m.device_name||m.device_id))+'</span>'+
   '<span class="arrow">＋</span><span class="act">'+esc(act)+'</span>'+badge+'</div>'+
   '<div class="raw">原话：'+esc(m.user_text)+'</div>'+
   '<div class="meta">'+tfmt(m.ts)+' · '+esc(m.device_id)+'</div></div>';
}
async function tick(){
 try{
  var j=await (await fetch('/api/data')).json();
  document.getElementById('dot').className='dot'+(j.ok?'':' bad');
  var ex=j.commands.filter(m=>m.executed), gs=j.commands.filter(m=>!m.executed);
  var bd=j.board||[];
  document.getElementById('status').textContent=
    '对话 '+j.dialogues.length+' · ⚡下发板子 '+bd.filter(m=>m.ok===1).length+
    ' · 小远工具 '+ex.length+' · 推测 '+gs.length+
    ' · 自动下发:'+(j.auto?'开':'关')+(j.last_err?(' · 异常:'+j.last_err):'')+' · '+tfmt(j.now);
  document.getElementById('cmdBoard').innerHTML=bd.map(boardCard).join('')||'<div class="empty">暂无下发命令（说一句「打开客厅主灯」试试）</div>';
  document.getElementById('dlg').innerHTML=j.dialogues.map(function(t){
    var has=t.has_cmd?'<span class="tag '+(t.cmd_exec?'ok':'guess')+'">'+(t.cmd_exec?'已执行':'推测')+'</span>':'';
    return '<div class="turn"><div class="u">🧑 '+esc(t.user_text||'（无语音文本）')+'</div>'+
     (t.assistant_text?'<div class="a">🤖 '+esc(t.assistant_text)+'</div>':'')+
     '<div class="meta">'+has+'<span>'+tfmt(t.ts)+'</span><span>'+esc(t.device_id||'')+'</span></div></div>';
  }).join('')||'<div class="empty">暂无对话</div>';
  document.getElementById('cmdExec').innerHTML=ex.map(cmdCard).join('')||'<div class="empty">暂无已执行命令（设备端尚未触发控制类工具调用）</div>';
  document.getElementById('cmdGuess').innerHTML=gs.map(cmdCard).join('')||'<div class="empty">暂无推测命令</div>';
 }catch(e){document.getElementById('status').textContent='前端异常:'+e}
}
tick();setInterval(tick,3000);
</script></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def do_GET(self):
        if self.path.startswith("/api/data"):
            with _db_lock, db() as c:
                dlg = c.execute(
                    "SELECT d.*, "
                    "(SELECT COUNT(*) FROM commands x WHERE x.dkey='asr:'||d.ukey OR x.raw_user=d.user_text) hc, "
                    "(SELECT MAX(x.executed) FROM commands x WHERE x.dkey='asr:'||d.ukey OR x.raw_user=d.user_text) hx "
                    "FROM dialogues d ORDER BY d.ts DESC LIMIT 80").fetchall()
                cmd = c.execute("SELECT * FROM commands ORDER BY executed DESC, ts DESC LIMIT 120").fetchall()
                brd = c.execute("SELECT * FROM board_cmds ORDER BY ts DESC LIMIT 80").fetchall()
            out = {"ok": not _state["last_err"], "now": time.time(), "last_err": _state["last_err"],
                   "auto": AUTO_EXECUTE, "n_board": _state.get("n_board", 0),
                   "dialogues": [{"ts": r["ts"], "user_text": r["user_text"],
                                  "assistant_text": r["assistant_text"], "device_id": r["device_id"],
                                  "has_cmd": bool(r["hc"]), "cmd_exec": bool(r["hx"])} for r in dlg],
                   "commands": [{"ts": r["ts"], "obj": r["obj"], "command": r["command"],
                                 "raw_user": r["raw_user"], "device_id": r["device_id"],
                                 "executed": bool(r["executed"]), "src": r["src"],
                                 "tool_name": r["tool_name"]} for r in cmd],
                   "board": [{"ts": r["ts"], "user_text": r["user_text"], "device_id": r["device_id"],
                              "device_name": r["device_name"], "room": r["room"], "op": r["op"],
                              "value": r["value"], "ok": r["ok"], "detail": r["detail"],
                              "target": (r["target"] if "target" in r.keys() else "device"),
                              "result_state": (r["result_state"] if "result_state" in r.keys() else "")} for r in brd]}
            self._send(200, json.dumps(out, ensure_ascii=False)); return
        if self.path == "/" or self.path.startswith("/index"):
            self._send(200, PAGE, "text/html; charset=utf-8"); return
        self._send(404, "{}")

def main():
    init_db()
    threading.Thread(target=poller, daemon=True).start()
    srv = ThreadingHTTPServer((BIND_ADDR, WEB_PORT), H)
    print("furniture_cmd serving on %s:%d  AUTO_EXECUTE=%s" % (BIND_ADDR, WEB_PORT, AUTO_EXECUTE), flush=True)
    srv.serve_forever()

def selftest(text, do_exec):
    """命令行验证: 接地解析(设备/场景) + (可选)下发板子。 用法: app.py --test "我回家了" [--exec]"""
    print("board:", BOARD_API)
    devs = board_devices(force=True)
    print("设备 %d 个, 场景 %d 个" % (len(devs), len(_dev_cache["scenes"])))
    res = resolve_command(text)
    print("解析:", json.dumps(res, ensure_ascii=False))
    if res and do_exec:
        ok, detail, result_state = execute_command(res)
        print("下发:", ok, "|", detail, "| 回执:", result_state)

if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == "--test":
        selftest(sys.argv[2], "--exec" in sys.argv)
    else:
        main()
