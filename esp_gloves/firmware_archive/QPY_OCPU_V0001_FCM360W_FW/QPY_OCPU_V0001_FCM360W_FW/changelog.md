## Release History
**[QPY_OCPU_V0001_FCM360W_FW] 2024-06-05**
* ZH
1. 升级FCM360W基线至1.3.5
2. 修复FCM360 SPI写入1024个数据接收失败
3. 修复FCM360W缺少3301回调bug
4. GPIO功能输入模式下修改电平成功
5. 修复断开蓝牙后不能主动开启广播导致无法再次连接
6. 修改FCM360W start_wlan时创建线程失败的返回值为NO_MEM

* En
1. Upgrade the FCM360W baseline to 1.3.5
2. Fix the issue that failing to write the 1024 byte by FCM360W SPI
3. Fix the bug that missing the 3301 recall
4. Modify the level successfully under GPIO writing mode
5. Fix the bug that failing to reconnect due to not being able to enable broadcast after disconnected BLE
6. Fix the bug that the return value is NO_MEM when FCM360W start_wlan falis to creat thread

**[QPY_OCPU_FCM360W_FW] 2024-01-10**
* 支持功能list
1. app_fota
2. fota
3. ble
4. utime
5. Pm
6. usocket
7. Ujson
8. _thread
9. umqtt
10. securedata
11. sysbus
12. queue
13. uio
14. network
15. rtc
16. WDT
17. PWM
18. power
19. securedata


* EN
* Support function list
1. app_fota
2. fota
3. ble
4. utime
5. Pm
6. usocket
7. Ujson
8. _thread
9. umqtt
10. securedata
11. sysbus
12. queue
13. uio
14. network
15. rtc
16. WDT
17. PWM
18. power
19. securedata





