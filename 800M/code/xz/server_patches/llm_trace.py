"""
LLM trace bus — collects per-session LLM thinking / output / tool events
and exposes them via HTTP (history JSON + Server-Sent Events stream).

Deploy to: core/utils/llm_trace.py on xiaozhi-server.
"""
import asyncio
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Tuple


class LLMTraceBus:
    def __init__(self, history_size: int = 2000):
        self._lock = threading.Lock()
        self._history: deque = deque(maxlen=history_size)
        self._subscribers: List[Tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def register_session(self, session_id: str, device_id: str = "", client_id: str = ""):
        if not session_id:
            return
        with self._lock:
            meta = self._sessions.get(session_id) or {}
            meta.update({
                "session_id": session_id,
                "device_id": device_id or meta.get("device_id", ""),
                "client_id": client_id or meta.get("client_id", ""),
                "last_seen": time.time(),
            })
            self._sessions[session_id] = meta

    def get_sessions(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._sessions.values())

    def record(self, kind: str, session_id: str, content: str = "", **extra):
        device_id = ""
        with self._lock:
            meta = self._sessions.get(session_id)
            if meta is not None:
                meta["last_seen"] = time.time()
                device_id = meta.get("device_id", "")
        ev: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "ts": time.time(),
            "kind": kind,
            "session_id": session_id,
            "device_id": device_id,
            "content": content,
        }
        ev.update(extra)
        with self._lock:
            self._history.append(ev)
            subs = list(self._subscribers)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_safe_put, q, ev)
            except Exception:
                pass

    def get_history(self, limit: int = 100, session_id: Optional[str] = None,
                    device_id: Optional[str] = None, since: Optional[float] = None,
                    kinds: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        with self._lock:
            snapshot = list(self._history)
        kinds_set = set(kinds) if kinds else None
        items: List[Dict[str, Any]] = []
        for ev in reversed(snapshot):
            if session_id and ev.get("session_id") != session_id:
                continue
            if device_id and ev.get("device_id") != device_id:
                continue
            if since is not None and ev.get("ts", 0) <= since:
                continue
            if kinds_set and ev.get("kind") not in kinds_set:
                continue
            items.append(ev)
            if len(items) >= limit:
                break
        items.reverse()
        return items

    async def subscribe(self) -> Tuple[asyncio.Queue, asyncio.AbstractEventLoop]:
        loop = asyncio.get_event_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        with self._lock:
            self._subscribers.append((loop, q))
        return q, loop

    def unsubscribe(self, q: asyncio.Queue):
        with self._lock:
            self._subscribers = [
                (loop, qq) for (loop, qq) in self._subscribers if qq is not q
            ]


def _safe_put(q: asyncio.Queue, ev: Dict[str, Any]):
    try:
        q.put_nowait(ev)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
        except Exception:
            pass
        try:
            q.put_nowait(ev)
        except Exception:
            pass


_bus: Optional[LLMTraceBus] = None
_bus_lock = threading.Lock()


def get_llm_trace_bus() -> LLMTraceBus:
    global _bus
    if _bus is None:
        with _bus_lock:
            if _bus is None:
                _bus = LLMTraceBus()
    return _bus
