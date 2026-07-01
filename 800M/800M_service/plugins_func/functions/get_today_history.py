import requests
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 免费、无需 key：历史上的今天。数据源 https://60s.viki.moe
HISTORY_API = "https://60s.viki.moe/v2/today_in_history"

GET_TODAY_HISTORY_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_today_history",
        "description": (
            "获取「历史上的今天」发生过的重大事件。当用户问「历史上的今天」「今天历史上发生了什么」"
            "「今天是什么纪念日」等时调用。"
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


@register_function("get_today_history", GET_TODAY_HISTORY_FUNCTION_DESC, ToolType.WAIT)
def get_today_history(conn: "ConnectionHandler"):
    try:
        d = requests.get(HISTORY_API, timeout=10).json().get("data", {})
    except Exception as e:
        logger.bind(tag=TAG).error(f"获取历史上的今天失败: {e}")
        return ActionResponse(Action.REQLLM, "暂时获取不到历史上的今天，请稍后再试", None)

    items = d.get("items") or d.get("list") or []
    if not items:
        return ActionResponse(Action.REQLLM, "暂时没有拿到历史上的今天的数据", None)

    lines = []
    for it in items[:8]:
        if isinstance(it, dict):
            year = it.get("year", "")
            title = it.get("title") or it.get("event") or it.get("content") or ""
            lines.append(f"{year}年：{title}".lstrip("年：") if not year else f"{year}年：{title}")
        else:
            lines.append(str(it))
    text = (
        f"历史上的今天（{d.get('date', '')}）发生过这些事：\n"
        + "\n".join(lines)
        + "\n\n请挑选其中 2~3 件较有意思的，用口语化的方式讲给用户听。"
    )
    return ActionResponse(Action.REQLLM, text, None)
