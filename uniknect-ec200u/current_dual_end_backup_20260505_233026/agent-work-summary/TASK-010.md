# TASK-010执行报告

## 任务目标
在网站心率 BPM 下方增加 0-200 范围的心率记录曲线，并对输出心率做 10 次 BPM 平均后再显示到网站和 LCD。

## 完成内容
- 设备端将 `MAX30102_RATE_SIZE` 从 4 改为 10。
- `heart_bpm` 继续作为 LCD 显示和 TCP 上传的唯一心率来源，因此 LCD 和网站都会收到 10 次平均后的 BPM。
- 网站端在 Heart Rate 卡片的 BPM 数字下方新增 `heart-chart` 曲线。
- 网站端每次轮询 `/data/latest` 后，将 `heart_bpm` 限制在 0-200 范围内写入历史数组并绘制曲线。

## 修改文件
- `UniKnect/full_backup_20260421_183736/device_current/deploy_4g_tts_20260415/device/main.py`
- `UniKnect/full_backup_20260421_183736/server_12120588239/templates/map.html`

## 备份文件
- `UniKnect/full_backup_20260421_183736/device_current/deploy_4g_tts_20260415/device/main.py.s.bak_20260505_203522`
- `UniKnect/full_backup_20260421_183736/server_12120588239/templates/map.html.bak_20260505_203522`

## 验证方式
```bash
python -c "compile(open(r'UniKnect\\full_backup_20260421_183736\\device_current\\deploy_4g_tts_20260415\\device\\main.py', encoding='utf-8').read(), 'main.py', 'exec'); print('main compile ok')"
rg -n "MAX30102_RATE_SIZE|heart-chart|bh=|heart_bpm|BPM" UniKnect\\full_backup_20260421_183736\\device_current\\deploy_4g_tts_20260415\\device\\main.py UniKnect\\full_backup_20260421_183736\\server_12120588239\\templates\\map.html
```

## 验证结果
- 通过
- 输出包含：
  - `main compile ok`
  - `MAX30102_RATE_SIZE = 10`
  - `canvas id="heart-chart"`
  - `Math.min(Math.max(bpm,0),200)`

## 接口影响
- 不改变设备上传协议字段数量和顺序。
- 不改变服务器 `/data/latest` 响应结构。
- 网站曲线只使用现有 `heart_bpm` 字段。

## 后续部署
- 设备端替换 `/flash/main.py`。
- 网站端替换服务器 `templates/map.html` 并重启/刷新 Web 服务。
