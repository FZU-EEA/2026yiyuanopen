import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from status_bus import StatusBus

def _without_ts(d): return {k: v for k, v in d.items() if k != "ts"}

def test_status_bus_merge_and_subscribe():
    b = StatusBus()
    received = []
    b.subscribe(lambda d: received.append(dict(d)))
    b.update({"wifi": {"state": "connecting"}})
    b.update({"wifi": {"state": "connected", "ssid": "X"}})
    b.update({"mqtt": {"state": "connecting"}})
    assert _without_ts(received[0]) == {"wifi": {"state": "connecting"}}
    assert _without_ts(received[1]) == {"wifi": {"state": "connected", "ssid": "X"}}
    assert _without_ts(received[2]) == {"wifi": {"state": "connected", "ssid": "X"}, "mqtt": {"state": "connecting"}}

def test_status_bus_snapshot():
    b = StatusBus()
    b.update({"wifi": {"state": "connected"}})
    snap = b.snapshot()
    assert _without_ts(snap) == {"wifi": {"state": "connected"}}
    snap["wifi"]["state"] = "modified"   # 外部改不应影响内部
    assert b.snapshot()["wifi"]["state"] == "connected"
