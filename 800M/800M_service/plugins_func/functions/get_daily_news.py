import requests
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 免费、无需 key：60秒读懂世界(每日新闻摘要)。数据源 https://60s.viki.moe
NEWS_API = "https://60s.viki.moe/v2/60s"

GET_DAILY_NEWS_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_daily_news",
        "description": (
            "获取今天的新闻摘要/热点（60秒读懂世界）。当用户问「今天有什么新闻」「读条新闻」「最近发生了什么」"
            "「60秒读懂世界」「今天的热点」等时调用。返回当天若干条新闻和一句每日微语。"
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


@register_function("get_daily_news", GET_DAILY_NEWS_FUNCTION_DESC, ToolType.WAIT)
def get_daily_news(conn: "ConnectionHandler"):
    try:
        d = requests.get(NEWS_API, timeout=10).json().get("data", {})
    except Exception as e:
        logger.bind(tag=TAG).error(f"获取每日新闻失败: {e}")
        return ActionResponse(Action.REQLLM, "暂时获取不到今天的新闻，请稍后再试", None)

    news = d.get("news") or []
    if not news:
        return ActionResponse(Action.REQLLM, "暂时没有拿到今天的新闻", None)

    # 给 8 条让 LLM 自行挑重点口播；语音场景不宜一次念太多。
    lines = "\n".join(f"{i + 1}. {n}" for i, n in enumerate(news[:8]))
    text = f"今天是 {d.get('date', '')}，以下是今日要闻：\n{lines}"
    if d.get("tip"):
        text += f"\n\n每日微语：{d['tip']}"
    text += "\n\n请用自然、口语化的方式为用户播报其中最重要的几条（3~5 条即可），不用全部念完。"
    return ActionResponse(Action.REQLLM, text, None)
