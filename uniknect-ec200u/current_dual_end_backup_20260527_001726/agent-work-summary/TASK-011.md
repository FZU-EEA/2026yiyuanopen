# TASK-011执行报告

## 任务目标
将本地已更新的心率曲线页面部署到云服务器。

## 完成内容
- 连接云服务器。
- 远端备份当前页面文件。
- 上传本地新版 `map.html` 到线上模板目录。
- 重启 gunicorn 服务。
- 验证 5000 和 9001 端口恢复监听。
- 验证 `/map` 页面 HTML 中包含 `heart-chart`。

## 修改文件
- 远端：`/home/uniknect_upload/templates/map.html`

## 本地来源文件
- `UniKnect/full_backup_20260421_183736/server_12120588239/templates/map.html`

## 远端备份文件
- `/home/uniknect_upload/backups/map_html_20260505_204404/map.html`

## 验证方式
```bash
python3 remote check:
- socket connect 127.0.0.1:5000
- socket connect 127.0.0.1:9001
- fetch https://127.0.0.1:5000/map and check "heart-chart"
```

## 验证结果
- 通过
- 端口：
  - `port 5000 open`
  - `port 9001 open`
- 页面：
  - `heart-chart`

## 遇到的问题
- 第一次重启命令使用 `pkill -f "gunicorn upload_server_prod_entry:app"`，远端 shell 命令行也匹配该字符串，导致重启命令提前中断，5000/9001 短暂关闭。
- 已改用不匹配当前 shell 的进程清理方式并重新启动服务，最终验证通过。

## 接口影响
- 未修改服务器 Python 代码。
- 未修改设备上传协议。
- 仅更新 `/map` 页面模板。
