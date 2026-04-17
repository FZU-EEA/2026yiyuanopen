# ============================================================
# Board bridge: cloud <-> Pi5 smart-home-backend
# Appended to upload_server.py before `if __name__`
# ============================================================
import queue as _qmod
import threading as _thr
import uuid as _uuid

_board_cmd_queue = _qmod.Queue()         # pending commands waiting to be pulled
_board_results = {}                      # cmd_id -> result dict
_board_results_events = {}               # cmd_id -> threading.Event
_board_state = {"ts": 0.0, "rooms": [], "scenes": [], "weather": None, "now_playing": None}
_board_state_lock = _thr.Lock()
_board_last_seen = [0.0]                 # mutable ref for thread-safe last-seen ts


def _board_is_online():
    return (time.time() - _board_last_seen[0]) < 10.0


@app.route("/api/board/state", methods=["GET", "POST"])
def board_state():
    if request.method == "POST":
        try:
            data = request.get_json(force=True, silent=True) or {}
        except Exception:
            data = {}
        with _board_state_lock:
            _board_state.update(data)
            _board_state["ts"] = time.time()
        _board_last_seen[0] = time.time()
        return jsonify(ok=True)
    # GET
    with _board_state_lock:
        snapshot = dict(_board_state)
    snapshot["online"] = _board_is_online()
    snapshot["last_seen"] = _board_last_seen[0]
    return jsonify(**snapshot)


@app.route("/api/board/cmd", methods=["POST"])
def board_cmd_enqueue():
    """Browser calls this. Enqueues a command, waits for result (~12s)."""
    data = request.get_json(force=True, silent=True) or {}
    method = (data.get("method") or "GET").upper()
    path = data.get("path") or "/"
    body = data.get("body")
    params = data.get("params")
    cmd_id = _uuid.uuid4().hex
    ev = _thr.Event()
    _board_results_events[cmd_id] = ev
    _board_cmd_queue.put({
        "id": cmd_id,
        "method": method,
        "path": path,
        "body": body,
        "params": params,
        "created": time.time(),
    })
    if not ev.wait(timeout=12.0):
        _board_results_events.pop(cmd_id, None)
        return jsonify(ok=False, error="timeout", cmd_id=cmd_id), 504
    result = _board_results.pop(cmd_id, {})
    _board_results_events.pop(cmd_id, None)
    return jsonify(ok=True, cmd_id=cmd_id, **result)


@app.route("/api/board/pending", methods=["GET"])
def board_pending():
    """Pi5 bridge long-polls this. Returns next cmd or 204 empty."""
    _board_last_seen[0] = time.time()
    try:
        cmd = _board_cmd_queue.get(timeout=25.0)
        return jsonify(**cmd), 200
    except _qmod.Empty:
        return ("", 204)


@app.route("/api/board/result/<cmd_id>", methods=["POST"])
def board_result(cmd_id):
    """Pi5 bridge POSTs result here."""
    _board_last_seen[0] = time.time()
    data = request.get_json(force=True, silent=True) or {}
    _board_results[cmd_id] = data
    ev = _board_results_events.get(cmd_id)
    if ev:
        ev.set()
    return jsonify(ok=True)


@app.route("/control", methods=["GET"])
def control_page():
    return render_template("control.html")
