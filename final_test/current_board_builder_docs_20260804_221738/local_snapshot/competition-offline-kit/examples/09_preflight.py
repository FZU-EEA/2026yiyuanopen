"""固件 frozen module 与基础 API 预检。"""

import config
from lib.kit.preflight import check_modules

result = check_modules(config.REQUIRED_FROZEN_MODULES)
for name, ok in result.items():
    status = "PASS" if ok is True else "FAIL"
    print("[PREFLIGHT][{}][{}]".format(name, status), ok)

