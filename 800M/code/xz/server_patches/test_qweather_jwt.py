import jwt
import time
import requests
import sys

KID = sys.argv[1]
SUB = "3NKPD4FM3X"
HOST = "n65hv6un4k.re.qweatherapi.com"
KEY = open("/opt/xiaozhi/keys/qweather_ed25519.pem").read()

now = int(time.time())
payload = {"sub": SUB, "iat": now - 30, "exp": now + 600}
token = jwt.encode(payload, KEY, algorithm="EdDSA", headers={"kid": KID})
print("kid:", KID)
print("token head:", token[:60], "...")

r = requests.get(
    f"https://{HOST}/geo/v2/city/lookup?location=泉州&lang=zh",
    headers={"Authorization": "Bearer " + token},
    timeout=10,
)
print("HTTP:", r.status_code)
print("body:", r.text[:600])
