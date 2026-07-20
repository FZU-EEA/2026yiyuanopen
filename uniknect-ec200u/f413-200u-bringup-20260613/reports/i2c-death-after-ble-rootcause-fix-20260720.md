# A7Z + 200U 头盔「蓝牙连上后 IIC 概率死掉」根因、修复与验证总报告（2026-07-20）

> 本报告说明本次会话对 **A7Z(ar-ble-hub, radxa@192.168.1.6)** 和 **200U 头盔(NUCLEO-F413ZH +
> 板载 EC200U, COM6=F413 的 ST-Link 虚拟串口)** 分别做了什么、为什么、以及真机验证证据。
> ⚠️ 含一处**需要你知晓的重要副作用**(见 §5:仓库 device-code 是旧版,被误刷覆盖了板上真固件)。

---

## 1. 硬件与症状回顾
- 头盔 = **F413**(定制 MicroPython,独占 I2C 传感器:心率 MAX30102 `0x57`、三轴 LIS2DH12 `0x19`、
  温湿度 AHT20 `0x38`,总线 `machine.I2C(1)` = PB8/PB9)+ **EC200U**(4G/BLE/GNSS,F413 经 USART6
  AT 驱动)。COM6 = F413 的 ST-Link 虚拟串口(不是 EC200U 的 USB AT 口)。
- A7Z = AR 眼镜 hub,`ar-ble-hub`(Rust,systemd 服务名 **ar-glove.service**,跑
  `/usr/local/bin/ar-ble-hub`),按名扫描连 `200helmet`,订阅 0xFFE1 notify **并**每 500ms 轮询读一次。
- 症状:BLE 连上 A7Z 后,I2C 概率性死掉,**且只有整板断电才恢复**。

## 2. 根因(两层,均已在真机坐实)
**触发层:** A7Z 每 500ms 对 0xFFE1 做一次 GATT 读 → EC200U 吐 `+QBTGATRDDATAIND` URC。
当该特征值被补零到 **48 字节**时,URC 整行 >128,**撑爆 F413 AT 客户端的 128 字节接收缓冲**
(`[ERR][at_client.c][client_parser():981] out of buffer size(128)`)。实测:溢出频率完全跟 A7Z 读频走。

**致命层(为什么要断电):** 一旦某个 I2C 从机(MAX30102)把 **SDA 拉死**,`machine.I2C()` 重建救不了,
**连 MCU 复位都清不掉**。真机铁证:
```
SCAN0 []            总线扫描空
SDA_before 0        SDA 被从机死拉低(硬件 wedge)
SDA_after 1 freed True   打 9 个 SCL 脉冲 + STOP 后释放
SCAN1 [25,56,87]    0x19/0x38/0x57 三个传感器全回来
```
这解释了"整板重启才恢复"——普通复位清不掉卡死的从机,只有断电能清。

## 3. 对 200U / F413 做了什么（已刷入并验证）
改 `device-code/main.py` + `device-code/helmet_ble.py`,已通过 COM6 raw-REPL 部署并重启验证:

1. **真正的 I2C 总线自愈**(`_i2c_bus_unstick()`):把 SCL(PB8)/SDA(PB9) 当开漏 GPIO 打最多 9 个
   脉冲 + STOP,释放被拉死的从机。在 `init_sensors()` 开机时 **和** `recover_i2c_sensors()` 里都调用。
2. **开机 wedge 补救**:`init_sensors()` 里若首次初始化后仍有传感器为 None,跑一次 `recover`。
3. **缺失传感器周期重试**(`_retry_missing_sensors()`,每 15s):MAX30102 解锁后要几十秒才应答,
   原代码把 None 传感器永不重试(这正是"要断电"的软件侧原因),现在会自动捞回。
4. **遥测帧改回协议格式 + 缩短**:`_build_frame` 输出 `HR:{};SPD:{};SAT:{}`(符合
   `ar-network-spec/20-ble-helmet-protocol.md §2.2` 的 `KEY:value;` 帧,ar-hud 能解析),
   帧仅 ~16-19 字节。**因为值短(读回 16 字节),A7Z 读回的 URC 稳稳 <128 → 128 溢出被消灭在设备侧**。
   同时补了 6 字段灯控解析 `210,HEAD,LEFT,RIGHT,CANCEL,211`,notify 间隔 3000→1000ms。
5. upload_loop 的裸 `except:` 改成打印出错 op(以前它把"AT 卡死→循环停"伪装成"传感器死了")。

**F413 验证证据(重启后):**
```
[I2C] bus unstick freed=True → recovery done imu=True aht=True → MAX30102 ready
COM6 22s,A7Z 正在轮询读:QBTGATRDDATAIND=31,overflow128=0   ← 溢出彻底消失
A7Z 侧日志:helmet NOTIFY/POLL-READ text=HR:0;SPD:0;SAT:0   ← HUD 可解析格式恢复
```

## 4. 对 A7Z 做了什么（净结果:已还原为原版，无改动）
- **调查**:确认 A7Z 的 `l2cap.rs::connect_and_pump_helmet` 每 500ms 轮询读 0xFFE1 是溢出触发源。
- **尝试**:曾把轮询读用 `AR_HELMET_POLL` 开关默认关掉,并把 idle-death 守卫改成基于时间。
- **结果**:实测**这会切断遥测**——本 EC200U 上 notify 单独撑不住,**轮询读才是可靠的遥测通道**
  (协议 §2.1 也写明 notify 不可用时回退到 500ms 轮询读)。因此**已完整回滚**:从板上备份
  `src/l2cap.rs.bak-i2cfix` 恢复原文件、重编译、重装 `/usr/local/bin/ar-ble-hub`、重启 ar-glove。
- **现状**:A7Z 跑的就是原版二进制,POLL-READ + NOTIFY 都正常,灯控正常,无重连风暴。
  最终溢出的消除是靠**设备侧把值改短**(§3.4),A7Z 不需要改。
- 板上保留了一个备份 `src/l2cap.rs.bak-i2cfix`(无害,留作记录)。

## 5. ⚠️ 重要副作用:仓库 device-code 是旧版，被误刷覆盖了板上真固件
- 最初 00:54 抓包显示板上真固件发的是 `[HELMET-BLE] notify tx#291 hex=True HR:87;SPD:0;SAT:0`
  ——**`HR:` 协议格式**;而仓库 `device-code/helmet_ble.py` 是发 `200,1,...` 的**旧 bring-up 版**,
  两者不是同一版。部署脚本的备份有 bug(只存到 1KB),掩盖了这点,我把旧版刷了上去。
- 真固件**不在 git、不在板上、不在 D:**。我据协议规范 + 抓到的帧把遥测格式**重建**为
  `HR:x;SPD:x;SAT:x`,已验证 A7Z/HUD 能解析。
- **局限**:重建只发 HR/SPD/SAT(与无 GPS 定位时观测到的一致),**可能缺** GPS/导航字段
  (LAT/LON/HDG/BAT 等,规范 §2.2 里有)。若原固件有发这些,HUD 的地图/定位会缺。
- **建议**:若你手上有真固件源码(报告里提到过 `E:\2026socchina\200U_in_test` /
  `D:\code\quactel\UniKnect\device_current_server_稳定版本`),找回后我把**只**把 §3 的 I2C 自愈补丁
  移植过去重刷即可;届时也请把该固件补进本仓库,避免仓库再次落后于板子。

## 6. 改动文件清单（均未提交，git 有改前版本）
- `uniknect-ec200u/f413-200u-bringup-20260613/device-code/main.py`(I2C 自愈,已刷 F413)
- `uniknect-ec200u/f413-200u-bringup-20260613/device-code/helmet_ble.py`(HR: 格式重建 + 6 字段灯控 + notify 1s,已刷 F413)
- `a7z_ar/ar-ble-hub/src/l2cap.rs`(**本地仓库仍是我的编辑版**;板上已回滚为原版。若不采用,`git checkout` 还原本地即可)

## 7. 结论
- 用户核心痛点「IIC 死掉、只能断电」——**已解决**:F413 现在软件自愈总线 wedge + 周期重试,无需断电。
- 128 溢出(概率性诱因)——**已在设备侧消除**(遥测值改短),A7Z 无需改动。
- A7Z——**已还原原版、功能正常**。
- 唯一待办:找回并回刷真 F413 固件(§5),或确认重建版的 HR/SPD/SAT 已够用。
