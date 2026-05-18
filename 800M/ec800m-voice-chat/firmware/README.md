# 固件备份与刷机说明

## 固件文件

### `QPY_OCPU_V0004_EC800M_CNLF_FW.zip` (6.9 MB)
- **官方最新稳定版 QuecPython 固件**（回滚用）
- 来源：https://developer.quectel.com/wp-content/uploads/2024/09/QPY_OCPU_V0004_EC800M_CNLF_FW.zip
- 发布：2025-05-25
- 当前板子装的就是这个系列（内部标号 `EC800MCNLER06A05M08_OCPU_QPY`）
- **功能**：标准 QuecPython，**没有** `ovkws_*` / `vad_*` API

### `EC800MCNLER06A01M08_AI_OCPU_QPY_TEST04181526.zip` (41 MB)
- **小智 AI 特供固件**（刷入用）
- 来源：https://github.com/QuecPython/solution-xiaozhiAI/blob/master/fw/
- **功能**：标准 QuecPython **+ 硬件 KWS + 硬件 VAD + Opus 编解码**
- 唤醒词：`_xiao_zhi_xiao_zhi`（说"小智小智"）

## 板子信息

- 模组：EC800M-CNLE
- IMEI：865261083108979
- 当前固件：`EC800MCNLER06A05M08_OCPU_QPY`（2026-04-18 采集）

## 刷机工具

**QFirehose**（Linux 命令行，推荐）：
```bash
wget https://developer.quectel.com/wp-content/uploads/2024/09/QFirehose_Linux_Android_V1.4.22.zip
# 解包后: ./QFirehose -f <firmware-folder>
```

**QPYcom**（Windows GUI，最友好）：
- 下载：https://images.quectel.com/python/2022/12/QPYcom_V3.6.0.zip
- 打开 QPYcom → 固件升级 → 选择 `.pac` 或 zip

## 进入紧急下载模式（救砖）

如果刷机失败板子不启动，按以下步骤救回：
1. 断电
2. 按住 **BOOT/EMERG 键**（具体位置看板子原理图）
3. 接通 USB
4. 电脑会识别出 **Quectel USB** 或 **Vendor 1782/4d00** 设备
5. 用 QFirehose 或 QPYcom 重新刷任意固件即可恢复

## 刷机步骤（小智 AI 固件）

1. 确认串口：`/dev/ttyUSB0` 是 AT 口，`/dev/ttyUSB3` 是 REPL
2. 用 QFirehose 或 QPYcom 选 `EC800MCNLER06A01M08_AI_OCPU_QPY_TEST04181526.zip`
3. 刷完重启，板子会进入 AI 固件
4. 在 REPL 里验证：
   ```python
   import audio
   r = audio.Record(0)
   print([m for m in dir(r) if 'kws' in m.lower() or 'vad' in m.lower()])
   # 期望: ['ovkws_start', 'ovkws_stop', 'ovkws_set_callback', 'vad_start', 'vad_stop', 'vad_set_callback']
   ```

## 回滚到稳定固件

如果 AI 固件有问题：
1. 用同样工具刷 `QPY_OCPU_V0004_EC800M_CNLF_FW.zip`
2. 回到标准 QuecPython，现有 HTTP 按键方案继续用
