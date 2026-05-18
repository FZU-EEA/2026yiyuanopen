"""
HTTP handler for LLM trace bus.

Routes (registered in core/http_server.py):
  GET  /xiaozhi/llm/history?limit=&session=&device=&since=&kinds=
  GET  /xiaozhi/llm/sessions
  GET  /xiaozhi/llm/stream?session=&device=&kinds=&replay=

Deploy to: core/api/llm_trace_handler.py on xiaozhi-server.
"""
import asyncio
import json

from aiohttp import web

from core.api.base_handler import BaseHandler
from core.utils.llm_trace import get_llm_trace_bus


def _safe_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class LLMTraceHandler(BaseHandler):
    async def handle_history(self, request):
        bus = get_llm_trace_bus()
        params = request.rel_url.query
        limit = max(1, min(_safe_int(params.get("limit"), 100), 2000))
        kinds_raw = params.get("kinds")
        kinds_list = [k.strip() for k in kinds_raw.split(",") if k.strip()] if kinds_raw else None
        since_raw = params.get("since")
        since = _safe_float(since_raw, None) if since_raw else None
        items = bus.get_history(
            limit=limit,
            session_id=params.get("session") or None,
            device_id=params.get("device") or None,
            since=since,
            kinds=kinds_list,
        )
        resp = web.json_response({"items": items, "count": len(items)})
        self._add_cors_headers(resp)
        return resp

    async def handle_sessions(self, request):
        bus = get_llm_trace_bus()
        sessions = bus.get_sessions()
        sessions.sort(key=lambda s: s.get("last_seen", 0), reverse=True)
        resp = web.json_response({"sessions": sessions, "count": len(sessions)})
        self._add_cors_headers(resp)
        return resp

    async def handle_stream(self, request):
        bus = get_llm_trace_bus()
        params = request.rel_url.query
        filt_session = params.get("session") or None
        filt_device = params.get("device") or None
        kinds_raw = params.get("kinds")
        kinds_set = set(k.strip() for k in kinds_raw.split(",") if k.strip()) if kinds_raw else None
        replay = max(0, min(_safe_int(params.get("replay"), 50), 500))

        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream; charset=utf-8",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
        self._add_cors_headers(resp)
        await resp.prepare(request)

        if replay > 0:
            try:
                recent = bus.get_history(
                    limit=replay,
                    session_id=filt_session,
                    device_id=filt_device,
                    kinds=list(kinds_set) if kinds_set else None,
                )
                for ev in recent:
                    await resp.write(
                        f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                    )
            except Exception:
                pass

        q, _ = await bus.subscribe()
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
                    continue
                if filt_session and ev.get("session_id") != filt_session:
                    continue
                if filt_device and ev.get("device_id") != filt_device:
                    continue
                if kinds_set and ev.get("kind") not in kinds_set:
                    continue
                payload = json.dumps(ev, ensure_ascii=False)
                await resp.write(f"data: {payload}\n\n".encode("utf-8"))
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        except Exception as e:
            self.logger.bind(tag=__name__).warning(f"llm trace stream closed: {e}")
        finally:
            bus.unsubscribe(q)
        return resp
