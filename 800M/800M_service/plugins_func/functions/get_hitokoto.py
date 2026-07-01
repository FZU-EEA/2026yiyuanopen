import requests
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 免费、无需 key：一言(hitokoto)。数据源 https://hitokoto.cn
HITOKOTO_API = "https://v1.hitokoto.cn/"

GET_HITOKOTO_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_hitokoto",
        "description": (
            "获取一句随机的名言/格言/句子（一言 hitokoto）。当用户说「来句名言」「说句话」「来碗鸡汤」"
            "「随便说点什么」「来句一言」「鼓励我一下」等时调用。"
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


@register_function("get_hitokoto", GET_HITOKOTO_FUNCTION_DESC, ToolType.WAIT)
def get_hitokoto(conn: "ConnectionHandler"):
    try:
        r = requests.get(HITOKOTO_API, timeout=8).json()
    except Exception as e:
        logger.bind(tag=TAG).error(f"获取一言失败: {e}")
        return ActionResponse(Action.REQLLM, "暂时获取不到句子，请稍后再试", None)

    sentence = (r.get("hitokoto") or "").strip()
    src = (r.get("from") or "").strip()
    if not sentence:
        return ActionResponse(Action.REQLLM, "暂时没有拿到句子", None)
    text = sentence + (f"  —— 出自《{src}》" if src else "")
    return ActionResponse(Action.REQLLM, text, None)
