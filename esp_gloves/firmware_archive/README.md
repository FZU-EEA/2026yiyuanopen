# FCM360W 官方固件存档

存档日期：2026-06-12
背景：FCM360W QuecPython 已停止维护（官方论坛确认无后续计划），官网迁移后下载入口失效，
此存档为防官网下架。文件直接从官网 WordPress uploads 原始 URL 抓取。

## 文件清单

| 文件 | 版本日期 | 大小 | SHA256 |
| --- | --- | --- | --- |
| `QPY_OCPU_V0001_FCM360W_FW.zip` | 2024-06-05 | 1,564,664 B | `c0ea7552bc3c9f621103f295acd9102095f109266535ae04a2740ce79ab08009` |
| `QPY_OCPU_BETA0001_FCM360W_FW.zip` | 2024-05-28 | 2,090,920 B | `332644263d7403e972562aa9b39d4140496f913c0a8f507a093626f4271bde0a` |

## 来源 URL

- https://developer.quectel.com/wp-content/uploads/2024/09/QPY_OCPU_V0001_FCM360W_FW.zip
- https://developer.quectel.com/wp-content/uploads/2024/09/QPY_OCPU_BETA0001_FCM360W_FW.zip
- 镜像（旧域名同文件仍可用）：https://python.quectel.com/wp-content/uploads/2024/09/QPY_OCPU_BETA0001_FCM360W_FW.zip

## 版本对应关系

- **V0001 = 板上当前固件**：`FCM360WAAR02A01M04_OCPU_QPY`，REPL banner
  `Quecpython v1.12 on Wed_Jun_5_2024_4:11:04_PM`，与 V0001 changelog 日期 2024-06-05 一致。
  这是官方最终版本，之后无更新。
- BETA0001（2024-05-28）为 V0001 前的测试版，changelog 含 BLE 修复
  （断开后无法重新广播、central 模式 adv 防护等），均已并入 V0001。
- 初版 QPY_OCPU_FCM360W_FW 为 2024-01-10（官网未找到该包）。

## 烧录工具（本地已有，无需下载）

- `E:\2026socchina\fcm360\thonny-quecpython\thonnycontrib\quecpython\fw\exes\FCM360W\EswinFlashTool.exe`
- `C:\Users\Neko\Downloads\QPYcom_V4.1.0\exes\FCM360W\`（QPYcom 自带，含 Fota/Merge 工具）

## 烧录要点（来自官方文档 + 本地实测分区表）

- 烧录口：USB-Enhanced-SERIAL-A（CH342 A口，即 CLI 口），115200
- 流程：QPYcom 选固件 → 点击下载 → 出现进度条后按板上 RESET
- 固件解压路径不能含中文/空格
- **不要全片擦除**：`nv_amt` 分区（0x1FE000）存 MAC/SN/校准，擦了不可再生
  （分区表见 测试报告，待验证.md §14.6）
