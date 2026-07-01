import requests
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

# 免登录免 key：汇率。主源 Frankfurter（欧洲央行数据），备用 open.er-api.com（覆盖币种更全）
FRANKFURTER = "https://api.frankfurter.dev/v1/latest"
ERAPI = "https://open.er-api.com/v6/latest/"
HEADERS = {"User-Agent": "Mozilla/5.0 (xiaozhi)"}

# 常见中文货币名 / 别名 -> ISO 4217 代码
_ALIAS = {
    "人民币": "CNY", "块钱": "CNY", "块": "CNY", "rmb": "CNY",
    "美元": "USD", "美金": "USD", "刀": "USD",
    "日元": "JPY", "日币": "JPY",
    "欧元": "EUR",
    "英镑": "GBP",
    "港币": "HKD", "港元": "HKD",
    "韩元": "KRW", "韩币": "KRW",
    "新台币": "TWD", "台币": "TWD",
    "澳元": "AUD", "澳币": "AUD",
    "加元": "CAD", "加币": "CAD",
    "泰铢": "THB",
    "新加坡元": "SGD", "坡币": "SGD",
    "瑞士法郎": "CHF",
    "卢布": "RUB",
    "马来西亚林吉特": "MYR", "林吉特": "MYR",
    "越南盾": "VND",
}
# 代码 -> 中文名（用于播报）
_CN = {
    "CNY": "人民币", "USD": "美元", "JPY": "日元", "EUR": "欧元", "GBP": "英镑",
    "HKD": "港币", "KRW": "韩元", "TWD": "新台币", "AUD": "澳元", "CAD": "加元",
    "THB": "泰铢", "SGD": "新加坡元", "CHF": "瑞士法郎", "RUB": "卢布",
    "MYR": "林吉特", "VND": "越南盾",
}

GET_EXCHANGE_RATE_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_exchange_rate",
        "description": (
            "查询货币汇率/换算。当用户问『美元对人民币多少』『100 日元等于多少人民币』"
            "『欧元汇率』等货币兑换问题时调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "from_currency": {
                    "type": "string",
                    "description": "源货币，ISO代码(如 USD/JPY/EUR)或中文名(如 美元/日元)",
                },
                "to_currency": {
                    "type": "string",
                    "description": "目标货币，ISO代码或中文名，默认 CNY(人民币)",
                },
                "amount": {
                    "type": "number",
                    "description": "换算金额，默认 1",
                },
            },
            "required": ["from_currency"],
        },
    },
}


def _norm(cur, default):
    if not cur:
        return default
    c = str(cur).strip()
    # 先查中文别名（注意中文名也可能恰好 3 字，且中文 isalpha()=True，不能先判 ISO）
    if c in _ALIAS:
        return _ALIAS[c]
    if c.lower() in _ALIAS:
        return _ALIAS[c.lower()]
    # 再判 ISO 4217 代码（必须是 3 个 ASCII 字母）
    if len(c) == 3 and c.isascii() and c.isalpha():
        return c.upper()
    return default


def _name(code):
    return f"{_CN.get(code, '')}({code})" if _CN.get(code) else code


def _rate_frankfurter(base, target):
    r = requests.get(
        FRANKFURTER, params={"base": base, "symbols": target}, headers=HEADERS, timeout=10
    ).json()
    return (r.get("rates") or {}).get(target), r.get("date")


def _rate_erapi(base, target):
    r = requests.get(ERAPI + base, headers=HEADERS, timeout=10).json()
    if r.get("result") != "success":
        return None, None
    return (r.get("rates") or {}).get(target), r.get("time_last_update_utc", "")


@register_function("get_exchange_rate", GET_EXCHANGE_RATE_FUNCTION_DESC, ToolType.WAIT)
def get_exchange_rate(
    conn: "ConnectionHandler",
    from_currency: str,
    to_currency: str = "CNY",
    amount: float = 1,
):
    base = _norm(from_currency, None)
    target = _norm(to_currency, "CNY")
    if not base:
        return ActionResponse(Action.REQLLM, f"没认出货币『{from_currency}』，换种说法试试", None)
    if base == target:
        return ActionResponse(Action.REQLLM, f"{_name(base)} 和 {_name(target)} 是同一种货币", None)
    try:
        amt = float(amount) if amount else 1.0
    except Exception:
        amt = 1.0

    rate = date = None
    try:
        rate, date = _rate_frankfurter(base, target)
    except Exception as e:
        logger.bind(tag=TAG).error(f"frankfurter 失败: {e}")
    if rate is None:  # 主源不支持该币种 -> 备用源
        try:
            rate, date = _rate_erapi(base, target)
        except Exception as e:
            logger.bind(tag=TAG).error(f"er-api 失败: {e}")

    if rate is None:
        return ActionResponse(
            Action.REQLLM, f"暂时查不到 {_name(base)} 兑 {_name(target)} 的汇率，请稍后再试", None
        )

    total = amt * rate
    text = (
        f"{amt:g} {_name(base)} ≈ {total:.4f} {_name(target)}"
        f"（参考汇率 1 {base} = {rate:.4f} {target}，数据日期 {date}）\n"
        "请用口语化的方式简洁地告诉用户结果。"
    )
    return ActionResponse(Action.REQLLM, text, None)
