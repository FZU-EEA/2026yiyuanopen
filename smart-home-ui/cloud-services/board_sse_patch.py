# ============================================================
# SSE (Server-Sent Events) for instant board→browser push
# Appended to upload_server.py before `if __name__`
# ============================================================
import queue as _sse_qmod

_sse_clients = []  # list of queue.Queue, one per connected browser
_sse_lock = _thr.Lock()


def _sse_broadcast(event_type="state"):
    """Fan out an event to all connected SSE clients. Non-blocking."""
    with _sse_lock:
        dead = []
        for q in _sse_clients:
            try:
                q.put_nowait(event_type)
            except Exception:
                dead.append(q)
        for q in dead:
            _sse_clients.remove(q)


# Wrap the existing /api/board/state POST handler so we fire SSE
# on every state push from the Pi5 bridge.
_orig_board_state_handler = app.view_functions.get("board_state")


@app.route("/api/board/events")
def board_events():
    """Long-lived SSE stream. Browser opens with EventSource('/api/board/events'),
    gets pushed 'state' events whenever the bridge updates state."""
    def gen():
        q = _sse_qmod.Queue()
        with _sse_lock:
            _sse_clients.append(q)
        try:
            # Initial hello + hint that fresh state is available
            yield f"event: state\ndata: init\n\n"
            last_ping = time.time()
            while True:
                try:
                    ev = q.get(timeout=15.0)
                    yield f"event: {ev}\ndata: {int(time.time() * 1000)}\n\n"
                except _sse_qmod.Empty:
                    # keep-alive comment so NAT / proxy doesn't close us
                    yield ": ping\n\n"
                    last_ping = time.time()
        except GeneratorExit:
            pass
        finally:
            with _sse_lock:
                if q in _sse_clients:
                    _sse_clients.remove(q)

    return Response(gen(), mimetype="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",  # disable nginx buffering
                        "Connection": "keep-alive",
                    })


# Monkey-patch the POST /api/board/state handler to also emit an SSE
# event on every update.
def _board_state_with_sse():
    if request.method == "POST":
        try:
            data = request.get_json(force=True, silent=True) or {}
        except Exception:
            data = {}
        with _board_state_lock:
            _board_state.update(data)
            _board_state["ts"] = time.time()
        _board_last_seen[0] = time.time()
        _sse_broadcast("state")  # <<< new: fan out to browsers
        return jsonify(ok=True)
    # GET — same as before
    with _board_state_lock:
        snapshot = dict(_board_state)
    snapshot["online"] = _board_is_online()
    snapshot["last_seen"] = _board_last_seen[0]
    return jsonify(**snapshot)


app.view_functions["board_state"] = _board_state_with_sse
