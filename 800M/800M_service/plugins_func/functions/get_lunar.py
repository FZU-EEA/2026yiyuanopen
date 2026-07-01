import datetime
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 本地计算，无需联网 / 无需 key：农历 / 黄历 / 节气 / 宜忌（cnlunar 库）
GET_LUNAR_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_lunar",
        "description": (
            "查询农历/黄历信息。当用户问『今天农历几号』『今天黄历』『今天宜忌（宜做什么忌做什么）』"
            "『今天是什么生肖/节气/干支』，或问某个公历日期对应的农历时调用。"
            "可选参数 date 为公历日期（格式 YYYY-MM-DD），不提供则默认查询今天。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "公历日期，格式 YYYY-MM-DD，例如 2026-10-01；不提供则查询今天",
                }
            },
            "required": [],
        },
    },
}


def _today_bj():
    # 服务器时区可能是 UTC，统一按北京时间(UTC+8)取当天，避免跨零点算错日期
    return datetime.datetime.utcnow() + datetime.timedelta(hours=8)


@register_function("get_lunar", GET_LUNAR_FUNCTION_DESC, ToolType.WAIT)
def get_lunar(conn: "ConnectionHandler", date: str = None):
    try:
        import cnlunar
    except Exception as e:
        logger.bind(tag=TAG).error(f"cnlunar 未安装: {e}")
        return ActionResponse(Action.REQLLM, "农历功能暂不可用（服务端缺少 cnlunar 库）", None)

    if date:
        try:
            dt = datetime.datetime.strptime(date.strip(), "%Y-%m-%d")
        except Exception:
            return ActionResponse(Action.REQLLM, "日期格式应为 YYYY-MM-DD，例如 2026-10-01", None)
    else:
        dt = _today_bj()

    try:
        a = cnlunar.Lunar(dt, godType="8char")
    except Exception as e:
        logger.bind(tag=TAG).error(f"农历计算失败: {e}")
        return ActionResponse(Action.REQLLM, "暂时算不出农历，请稍后再试", None)

    good = "、".join(a.goodThing[:6]) if getattr(a, "goodThing", None) else ""
    bad = "、".join(a.badThing[:6]) if getattr(a, "badThing", None) else ""
    term = a.todaySolarTerms if getattr(a, "todaySolarTerms", "无") not in ("", "无") else ""

    lines = [
        f"公历：{dt.year}年{dt.month}月{dt.day}日 {a.weekDayCn}",
        f"农历：{a.lunarYearCn}年（{a.year8Char}{a.chineseYearZodiac}年）{a.lunarMonthCn}{a.lunarDayCn}",
        f"干支：{a.year8Char}年 {a.month8Char}月 {a.day8Char}日",
    ]
    if term:
        lines.append(f"节气：{term}")
    try:
        lines.append(f"下一节气：{a.nextSolarTerm}（{a.nextSolarTermDate[0]}月{a.nextSolarTermDate[1]}日）")
    except Exception:
        pass
    if good:
        lines.append(f"宜：{good}")
    if bad:
        lines.append(f"忌：{bad}")

    text = "\n".join(lines) + "\n\n请用自然口语把上面的农历信息简洁地讲给用户，不要逐条念。"
    return ActionResponse(Action.REQLLM, text, None)
