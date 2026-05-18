"""Patch xiaozhi get_weather.py to use QWeather JWT auth instead of API key."""
import os

p = "/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server/plugins_func/functions/get_weather.py"
src = open(p, encoding="utf-8").read()

# 1) inject a JWT helper near the top (after imports)
helper = '''
import jwt as _jwt
import time as _time

def _make_qweather_jwt(project_id, key_id, private_key_pem):
    """Build an Ed25519-signed JWT for QWeather v2 API auth."""
    now = int(_time.time())
    return _jwt.encode(
        {"sub": project_id, "iat": now - 30, "exp": now + 600},
        private_key_pem,
        algorithm="EdDSA",
        headers={"kid": key_id},
    )
'''

if "_make_qweather_jwt" not in src:
    src = src.replace("HEADERS = {", helper + "\nHEADERS = {", 1)

# 2) replace fetch_city_info signature + body to use JWT
old_fetch = '''def fetch_city_info(location, api_key, api_host):
    url = f"https://{api_host}/geo/v2/city/lookup?key={api_key}&location={location}&lang=zh"
    response = requests.get(url, headers=HEADERS).json()'''

new_fetch = '''def fetch_city_info(location, api_key, api_host, _jwt_token=None):
    """If _jwt_token is provided, use Authorization header (JWT mode);
    otherwise fall back to legacy ?key=... query param mode."""
    if _jwt_token:
        url = f"https://{api_host}/geo/v2/city/lookup?location={location}&lang=zh"
        h = dict(HEADERS); h["Authorization"] = "Bearer " + _jwt_token
        response = requests.get(url, headers=h).json()
    else:
        url = f"https://{api_host}/geo/v2/city/lookup?key={api_key}&location={location}&lang=zh"
        response = requests.get(url, headers=HEADERS).json()'''

src = src.replace(old_fetch, new_fetch)

# 3) update get_weather() to construct token from project_id+key_id+private_key
# inject token build right after weather_config is read
old_call = "    city_info = fetch_city_info(location, api_key, api_host)"
new_call = '''    project_id = weather_config.get("project_id")
    key_id = weather_config.get("key_id")
    pk_path = weather_config.get("private_key_path")
    _jwt_token = None
    if project_id and key_id and pk_path:
        try:
            _pk = open(pk_path).read()
            _jwt_token = _make_qweather_jwt(project_id, key_id, _pk)
        except Exception as _e:
            logger.bind(tag=TAG).error(f"qweather jwt build failed: {_e}")
    city_info = fetch_city_info(location, api_key, api_host, _jwt_token=_jwt_token)'''

src = src.replace(old_call, new_call)

open(p, "w", encoding="utf-8").write(src)
print("PATCHED")
print()
print("===== preview =====")
import re
m = re.search(r"def fetch_city_info[\s\S]*?response = requests.get[\s\S]*?\n", src)
if m:
    print(m.group(0))
m2 = re.search(r"_jwt_token = None[\s\S]*?city_info = fetch_city_info.*", src)
if m2:
    print(m2.group(0))
