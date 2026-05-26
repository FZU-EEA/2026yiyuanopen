# TASK-014执行报告

## 任务目标
将网站心率曲线高度改回 56，同时保留防止 canvas 持续变大的修复。

## 完成内容
- 将 `heart-chart` 的 canvas 高度从 `18` 改回 `56`。
- 保留 `dataset.baseHeight`、`cv.style.height=HH`、`setTransform(ratio,...)` 防增长逻辑。
- 部署到云服务器并重启 gunicorn。

## 修改文件
- 本地：`UniKnect/full_backup_20260421_183736/server_12120588239/templates/map.html`
- 远端：`/home/uniknect_upload/templates/map.html`

## 备份文件
- 本地：`UniKnect/full_backup_20260421_183736/server_12120588239/templates/map.html.bak_20260505_210352`
- 远端：`/home/uniknect_upload/backups/map_html_height56_20260505_210729/map.html`

## 验证方式
```bash
local check:
- id="heart-chart" height="56"
- dataset.baseHeight
- cv.style.height=HH

remote check:
- port 5000 open
- port 9001 open
- /map contains height="56" and fixed-height canvas logic
```

## 验证结果
- 通过
- 输出：
  - `heart chart 56 fixed-height ok`
  - `height56_fix_ok`
  - `port 5000 open`
  - `port 9001 open`
  - `online_height56_ok`

## 接口影响
- 未修改后端接口。
- 未修改设备上传协议。
- 仅调整前端心率曲线显示高度。
