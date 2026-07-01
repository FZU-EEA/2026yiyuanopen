import requests
from urllib.parse import quote
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from core.utils.util import get_ip_info
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 免费、无需 API key 的天气源：wttr.in (worldweatheronline 数据)。
# 原 QWeather 共享 key 已失效(400/401)且依赖网页抓取，改用 wttr.in j1 接口。
GET_WEATHER_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": (
            "获取某个地点的天气，用户应提供一个位置，比如用户说杭州天气，参数为：杭州。"
            "如果用户说的是省份，默认用省会城市。如果用户说的不是省份或城市而是一个地名，默认用该地所在省份的省会城市。"
            "重要：本地未来7天天气已在上下文中提供，用户未指明其他城市时绝对不要调用此工具。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "location": {
                    "type": "string",
                    "description": "地点名，例如杭州。可选参数，如果不提供则不传",
                },
                "lang": {
                    "type": "string",
                    "description": "返回用户使用的语言code，例如zh_CN/zh_HK/en_US/ja_JP等，默认zh_CN",
                },
            },
            "required": ["lang"],
        },
    },
}

HEADERS = {"User-Agent": "curl/8"}  # wttr.in 对 curl UA 返回紧凑数据，体积小

# WWO(worldweatheronline) weatherCode -> 中文。wttr.in 的 lang_zh 不可靠，按 code 映射更稳。
WWO_ZH = {
    "113": "晴", "116": "多云", "119": "阴", "122": "阴", "143": "薄雾",
    "176": "局部有雨", "179": "局部有雪", "182": "局部雨夹雪", "185": "局部冻雨",
    "200": "雷阵雨", "227": "风吹雪", "230": "暴风雪", "248": "雾", "260": "冻雾",
    "263": "局部小雨", "266": "小雨", "281": "冻毛毛雨", "284": "强冻毛毛雨",
    "293": "局部小雨", "296": "小雨", "299": "间歇性中雨", "302": "中雨",
    "305": "间歇性大雨", "308": "大雨", "311": "小冻雨", "314": "中到大冻雨",
    "317": "小雨夹雪", "320": "中到大雨夹雪", "323": "局部小雪", "326": "小雪",
    "329": "局部中雪", "332": "中雪", "335": "局部大雪", "338": "大雪",
    "350": "冰粒", "353": "小阵雨", "356": "中到大阵雨", "359": "暴雨",
    "362": "小阵雨夹雪", "365": "中到大阵雨夹雪", "368": "小阵雪", "371": "中到大阵雪",
    "374": "小冰粒", "377": "中到大冰粒", "386": "局部雷阵雨", "389": "雷阵雨",
    "392": "局部雷阵雪", "395": "雷阵雪",
}


def _code_zh(node):
    """从 wttr 的一个 condition/hourly 节点取中文天气。"""
    code = (node or {}).get("weatherCode")
    if code in WWO_ZH:
        return WWO_ZH[code]
    desc = (node or {}).get("weatherDesc") or [{}]
    return desc[0].get("value", "未知")


def _resolve_location(conn, location, default_location):
    from core.utils.cache.manager import cache_manager, CacheType

    if location:
        return location
    # --- cell-tower positioning (falls back to IP if unavailable) ---
    try:
        from plugins_func.functions import server_cell_resolver as _lbs
        _city = _lbs.resolve_location_for_weather(conn, getattr(conn, "config", None))
        if _city:
            return _city
    except Exception:
        pass
    client_ip = getattr(conn, "client_ip", None)
    if client_ip:
        cached = cache_manager.get(CacheType.IP_INFO, client_ip)
        if cached and cached.get("city"):
            return cached.get("city")
        info = get_ip_info(client_ip, logger)
        if info:
            cache_manager.set(CacheType.IP_INFO, client_ip, info)
            if info.get("city"):
                return info.get("city")
    return default_location


@register_function("get_weather", GET_WEATHER_FUNCTION_DESC, ToolType.WAIT)
def get_weather(conn: "ConnectionHandler", location: str = None, lang: str = "zh_CN"):
    from core.utils.cache.manager import cache_manager, CacheType

    cfg = conn.config.get("plugins", {}).get("get_weather", {})
    default_location = cfg.get("default_location", "北京")

    location = _resolve_location(conn, location, default_location)

    cache_key = f"wttr_{location}_{lang}"
    cached = cache_manager.get(CacheType.WEATHER, cache_key)
    if cached:
        return ActionResponse(Action.REQLLM, cached, None)

    try:
        url = f"https://wttr.in/{quote(location)}?format=j1"
        d = requests.get(url, headers=HEADERS, timeout=10).json()
    except Exception as e:
        logger.bind(tag=TAG).error(f"wttr.in 请求失败: {e}")
        return ActionResponse(Action.REQLLM, f"暂时获取不到{location}的天气，请稍后再试", None)

    cur_list = d.get("current_condition") or []
    days = d.get("weather") or []
    if not cur_list:
        return ActionResponse(Action.REQLLM, f"未找到相关的城市: {location}，请确认地点是否正确", None)

    cur = cur_list[0]
    area = location
    try:
        area = d["nearest_area"][0]["areaName"][0]["value"] or location
    except Exception:
        pass

    report = (
        f"您查询的位置是：{location}（{area}）\n"
        f"当前天气：{_code_zh(cur)}，气温 {cur.get('temp_C')}°C（体感 {cur.get('FeelsLikeC')}°C），"
        f"湿度 {cur.get('humidity')}%，风速 {cur.get('windspeedKmph')} km/h\n\n"
        "未来天气：\n"
    )
    for day in days[:3]:
        hourly = day.get("hourly") or []
        noon = hourly[4] if len(hourly) > 4 else (hourly[0] if hourly else {})
        report += f"{day.get('date')}: {_code_zh(noon)}，气温 {day.get('mintempC')}~{day.get('maxtempC')}°C\n"
    report += "\n（如需某一天的具体天气，请告诉我日期）"

    cache_manager.set(CacheType.WEATHER, cache_key, report)
    return ActionResponse(Action.REQLLM, report, None)
