"""
Idempotent patcher: wires the LLM trace bus + HTTP endpoints into
xiaozhi-esp32-server.

Modifies:
  core/connection.py    — record query / chunk / tool_call / final events
  core/http_server.py   — register /xiaozhi/llm/{history,sessions,stream} routes

Assumes core/utils/llm_trace.py and core/api/llm_trace_handler.py are
already in place (deployed separately).

Run from the xiaozhi-server directory or supply ROOT env var.
"""
import os
import sys

ROOT = os.environ.get(
    "XZ_ROOT",
    "/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server",
)


def patch(path: str, edits):
    """Apply a list of (description, old, new) edits idempotently."""
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    original = src
    for desc, old, new, sentinel in edits:
        if sentinel in src:
            print(f"  - {desc}: already applied, skipping")
            continue
        if old not in src:
            print(f"  ! {desc}: anchor NOT FOUND — refusing to patch")
            sys.exit(2)
        src = src.replace(old, new, 1)
        print(f"  + {desc}: applied")
    if src != original:
        with open(path + ".bak", "w", encoding="utf-8") as f:
            f.write(original)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"  wrote {path} (backup at {path}.bak)")
    else:
        print(f"  {path}: no changes")


def main():
    conn_path = os.path.join(ROOT, "core/connection.py")
    http_path = os.path.join(ROOT, "core/http_server.py")
    for p in (conn_path, http_path):
        if not os.path.exists(p):
            print(f"missing: {p}")
            sys.exit(2)

    print(f"patching {conn_path}")
    patch(conn_path, [
        (
            "import llm_trace bus",
            "from config.manage_api_client import",
            "from core.utils.llm_trace import get_llm_trace_bus\n"
            "from config.manage_api_client import",
            "from core.utils.llm_trace import get_llm_trace_bus",
        ),
        (
            "record query event at chat() entry",
            '        if query is not None:\n'
            '            self.logger.bind(tag=TAG).info(f"大模型收到用户消息: {query}")',
            '        if query is not None:\n'
            '            self.logger.bind(tag=TAG).info(f"大模型收到用户消息: {query}")\n'
            '\n'
            '        # llm trace bus\n'
            '        _trace_bus = get_llm_trace_bus()\n'
            '        if depth == 0 and query is not None:\n'
            '            _trace_bus.register_session(\n'
            '                self.session_id,\n'
            '                getattr(self, "device_id", "") or "",\n'
            '                getattr(self, "client_id", "") or "",\n'
            '            )\n'
            '            _trace_bus.record("query", self.session_id, query)',
            '_trace_bus.record("query"',
        ),
        (
            "record chunk events during stream",
            '                    if not tool_call_flag:\n'
            '                        response_message.append(content)\n'
            '                        self.tts.tts_text_queue.put(',
            '                    if not tool_call_flag:\n'
            '                        response_message.append(content)\n'
            '                        _trace_bus.record("chunk", self.session_id, content)\n'
            '                        self.tts.tts_text_queue.put(',
            '_trace_bus.record("chunk"',
        ),
        (
            "record tool_call events",
            '                for tool_call_data in tool_calls_list:\n'
            '                    self.logger.bind(tag=TAG).debug(\n'
            '                        f"function_name={tool_call_data[\'name\']}, function_id={tool_call_data[\'id\']}, function_arguments={tool_call_data[\'arguments\']}"\n'
            '                    )',
            '                for tool_call_data in tool_calls_list:\n'
            '                    self.logger.bind(tag=TAG).debug(\n'
            '                        f"function_name={tool_call_data[\'name\']}, function_id={tool_call_data[\'id\']}, function_arguments={tool_call_data[\'arguments\']}"\n'
            '                    )\n'
            '                    _trace_bus.record(\n'
            '                        "tool_call", self.session_id, "",\n'
            '                        tool_name=tool_call_data[\'name\'],\n'
            '                        tool_arguments=tool_call_data.get(\'arguments\', \'\'),\n'
            '                        tool_call_id=tool_call_data.get(\'id\', \'\'),\n'
            '                    )',
            '_trace_bus.record(\n                        "tool_call"',
        ),
        (
            "record final assistant message",
            '        # 存储对话内容\n'
            '        if len(response_message) > 0:\n'
            '            text_buff = "".join(response_message)\n'
            '            self.tts.store_tts_text(current_sentence_id, text_buff)\n'
            '            self.dialogue.put(Message(role="assistant", content=text_buff))',
            '        # 存储对话内容\n'
            '        if len(response_message) > 0:\n'
            '            text_buff = "".join(response_message)\n'
            '            self.tts.store_tts_text(current_sentence_id, text_buff)\n'
            '            _trace_bus.record("final", self.session_id, text_buff, depth=depth)\n'
            '            self.dialogue.put(Message(role="assistant", content=text_buff))',
            '_trace_bus.record("final"',
        ),
    ])

    print(f"patching {http_path}")
    patch(http_path, [
        (
            "import LLMTraceHandler",
            "from core.api.vision_handler import VisionHandler",
            "from core.api.vision_handler import VisionHandler\n"
            "from core.api.llm_trace_handler import LLMTraceHandler",
            "from core.api.llm_trace_handler import LLMTraceHandler",
        ),
        (
            "instantiate LLMTraceHandler",
            "self.vision_handler = VisionHandler(config)",
            "self.vision_handler = VisionHandler(config)\n"
            "        self.llm_trace_handler = LLMTraceHandler(config)",
            "self.llm_trace_handler = LLMTraceHandler(config)",
        ),
        (
            "register llm trace routes",
            '                        web.options(\n'
            '                            "/mcp/vision/explain", self.vision_handler.handle_options\n'
            '                        ),\n'
            '                    ]\n'
            '                )',
            '                        web.options(\n'
            '                            "/mcp/vision/explain", self.vision_handler.handle_options\n'
            '                        ),\n'
            '                    ]\n'
            '                )\n'
            '\n'
            '                # LLM 思考过程 / 输出 trace 接口\n'
            '                app.add_routes(\n'
            '                    [\n'
            '                        web.get("/xiaozhi/llm/history", self.llm_trace_handler.handle_history),\n'
            '                        web.options("/xiaozhi/llm/history", self.llm_trace_handler.handle_options),\n'
            '                        web.get("/xiaozhi/llm/sessions", self.llm_trace_handler.handle_sessions),\n'
            '                        web.options("/xiaozhi/llm/sessions", self.llm_trace_handler.handle_options),\n'
            '                        web.get("/xiaozhi/llm/stream", self.llm_trace_handler.handle_stream),\n'
            '                        web.options("/xiaozhi/llm/stream", self.llm_trace_handler.handle_options),\n'
            '                    ]\n'
            '                )',
            '/xiaozhi/llm/history',
        ),
    ])

    print("done.")


if __name__ == "__main__":
    main()
