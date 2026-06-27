import asyncio
from aiohttp import web
from config.logger import setup_logging
from core.api.ota_handler import OTAHandler
from core.api.vision_handler import VisionHandler
from core.api.llm_trace_handler import LLMTraceHandler
from core.api.vad_tuner_handler import VADTunerHandler

TAG = __name__


class SimpleHttpServer:
    def __init__(self, config: dict):
        self.config = config
        self.logger = setup_logging()
        self.ota_handler = OTAHandler(config)
        self.vision_handler = VisionHandler(config)
        self.llm_trace_handler = LLMTraceHandler(config)
        self.vad_tuner_handler = VADTunerHandler(config)

    def _get_websocket_url(self, local_ip: str, port: int) -> str:
        """获取websocket地址

        Args:
            local_ip: 本地IP地址
            port: 端口号

        Returns:
            str: websocket地址
        """
        server_config = self.config["server"]
        websocket_config = server_config.get("websocket")

        if websocket_config and "你" not in websocket_config:
            return websocket_config
        else:
            return f"ws://{local_ip}:{port}/xiaozhi/v1/"

    async def start(self):
        try:
            server_config = self.config["server"]
            read_config_from_api = self.config.get("read_config_from_api", False)
            host = server_config.get("ip", "0.0.0.0")
            port = int(server_config.get("http_port", 8003))

            if port:
                app = web.Application()

                if not read_config_from_api:
                    # 如果没有开启智控台，只是单模块运行，就需要再添加简单OTA接口，用于下发websocket接口
                    app.add_routes(
                        [
                            web.get("/xiaozhi/ota/", self.ota_handler.handle_get),
                            web.post("/xiaozhi/ota/", self.ota_handler.handle_post),
                            web.options(
                                "/xiaozhi/ota/", self.ota_handler.handle_options
                            ),
                            # 下载接口，仅提供 data/bin/*.bin 下载
                            web.get(
                                "/xiaozhi/ota/download/{filename}",
                                self.ota_handler.handle_download,
                            ),
                            web.options(
                                "/xiaozhi/ota/download/{filename}",
                                self.ota_handler.handle_options,
                            ),
                        ]
                    )
                # 添加路由
                app.add_routes(
                    [
                        web.get("/mcp/vision/explain", self.vision_handler.handle_get),
                        web.post(
                            "/mcp/vision/explain", self.vision_handler.handle_post
                        ),
                        web.options(
                            "/mcp/vision/explain", self.vision_handler.handle_options
                        ),
                    ]
                )

                # LLM 思考过程 / 输出 trace 接口
                app.add_routes(
                    [
                        web.get("/xiaozhi/llm/history", self.llm_trace_handler.handle_history),
                        web.options("/xiaozhi/llm/history", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/llm/sessions", self.llm_trace_handler.handle_sessions),
                        web.options("/xiaozhi/llm/sessions", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/llm/stream", self.llm_trace_handler.handle_stream),
                        web.options("/xiaozhi/llm/stream", self.llm_trace_handler.handle_options),
                    ]
                )

                # 外部 API v1: ASR(用户指令) / LLM(思考+回答)，HMAC 私钥鉴权
                app.add_routes(
                    [
                        web.get("/xiaozhi/api/v1/health", self.llm_trace_handler.handle_health),
                        web.options("/xiaozhi/api/v1/health", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/api/v1/sessions", self.llm_trace_handler.handle_sessions),
                        web.options("/xiaozhi/api/v1/sessions", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/api/v1/asr", self.llm_trace_handler.handle_asr),
                        web.options("/xiaozhi/api/v1/asr", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/api/v1/llm", self.llm_trace_handler.handle_llm),
                        web.options("/xiaozhi/api/v1/llm", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/api/v1/dialogue", self.llm_trace_handler.handle_dialogue),
                        web.options("/xiaozhi/api/v1/dialogue", self.llm_trace_handler.handle_options),
                        web.get("/xiaozhi/api/v1/stream", self.llm_trace_handler.handle_stream),
                        web.options("/xiaozhi/api/v1/stream", self.llm_trace_handler.handle_options),
                    ]
                )

                # 调试总览（整合页：对话/设备事件/VAD/KWS 全在一页）
                app.add_routes(
                    [
                        web.get("/debug", self.vad_tuner_handler.handle_dash),
                    ]
                )

                # VAD 调音台（/vad/tuner 也指向整合页）
                app.add_routes(
                    [
                        web.get("/vad/tuner", self.vad_tuner_handler.handle_dash),
                        web.get("/vad/legacy", self.vad_tuner_handler.handle_page),
                        web.get("/vad/stream", self.vad_tuner_handler.handle_stream),
                        web.get("/vad/params", self.vad_tuner_handler.handle_params),
                        web.post("/vad/params", self.vad_tuner_handler.handle_params),
                        web.post("/vad/save", self.vad_tuner_handler.handle_save),
                        web.options("/vad/params", self.vad_tuner_handler.handle_options),
                        web.options("/vad/save", self.vad_tuner_handler.handle_options),
                    ]
                )

                # KWS 唤醒词调音台
                app.add_routes(
                    [
                        web.get("/kws/tuner", self.vad_tuner_handler.handle_dash),
                        web.get("/kws/legacy", self.vad_tuner_handler.handle_kws_page),
                        web.get("/kws/stream", self.vad_tuner_handler.handle_kws_stream),
                        web.get("/kws/threshold", self.vad_tuner_handler.handle_kws_threshold),
                        web.post("/kws/threshold", self.vad_tuner_handler.handle_kws_threshold),
                        web.post("/kws/event", self.vad_tuner_handler.handle_kws_event),
                        web.options("/kws/threshold", self.vad_tuner_handler.handle_options),
                        web.options("/kws/event", self.vad_tuner_handler.handle_options),
                    ]
                )

                # 运行服务
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, host, port)
                await site.start()

                # 保持服务运行
                while True:
                    await asyncio.sleep(3600)  # 每隔 1 小时检查一次
        except Exception as e:
            self.logger.bind(tag=TAG).error(f"HTTP服务器启动失败: {e}")
            import traceback

            self.logger.bind(tag=TAG).error(f"错误堆栈: {traceback.format_exc()}")
            raise
