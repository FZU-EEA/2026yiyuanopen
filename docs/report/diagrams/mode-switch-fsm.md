## 模式仲裁状态机 (骑行↔居家)

```mermaid
stateDiagram-v2
    classNote1 : 图例 —— Bike=ar-hud.service · Home=smart-home.service · 二者互斥抢 X11:0

    [*] --> Boot : ar-mode-switcher 启动

    state Boot {
        [*] --> ForceCheck
        ForceCheck --> ForcedBike : AR_FORCE_MODE=helmet
        ForcedBike --> [*]
        ForceCheck --> ForcedHome : AR_FORCE_MODE=home
        ForcedHome --> [*]
        ForceCheck --> [*] : 未设 AR_FORCE_MODE
    }

    Boot --> Scanning : 未被 AR_FORCE_MODE 钉死
    Boot --> Bike : AR_FORCE_MODE=helmet 短路
    Boot --> Home : AR_FORCE_MODE=home 短路

    state "Scanning 扫描判定" as Scanning {
        [*] --> ScanOnce
        ScanOnce --> ScanOnce : 空窗回退 2s 重扫
        note right of ScanOnce
            5s BLE 扫描窗口
            采 GAP 名到 HashSet
            decide(): 头盔优先
        end note
    }

    Scanning --> Bike : 扫到 200helmet (头盔优先)
    Scanning --> Home : 无头盔 命中 AR_HOME_SSID / qsm368_home
    Scanning --> Scanning : 两者皆无 保持上一模式

    state "Bike 骑行模式" as Bike {
        [*] --> BikeUp
        BikeUp : 停 smart-home 再 start ar-hud.service
        BikeUp --> BikeMon
        BikeMon : 每 3s 重扫 见头盔刷新 last_seen
        BikeMon --> BikeUp : 头盔在场
    }

    state "Home 居家模式" as Home {
        [*] --> HomeUp
        HomeUp : 停 ar-hud 再 start smart-home.service
        HomeUp --> HomeMon
        HomeMon : 每 3s 重扫 见网关刷新 last_seen
        HomeMon --> HomeUp : qsm368_home 在场
    }

    Bike --> Scanning : 头盔丢失超 15s 宽限 (滞回)
    Home --> Scanning : 网关丢失超 10s 确认窗 (滞回)

    Bike --> Home : 头盔久缺 且 关联家庭 WiFi 10s 确认
    Home --> Bike : 重新扫到 200helmet (头盔优先立即抢占)

    Bike --> [*] : SIGTERM 停当前单元
    Home --> [*] : SIGTERM 停当前单元
```

模式仲裁状态机描述 Radxa A7Z 上 ar-mode-switcher / ar-ble-hub 守护进程如何在骑行 (Bike, 拉起 ar-hud.service) 与居家 (Home, 拉起 smart-home.service) 两个互斥 UI 之间二选一切换。启动先看环境变量 AR_FORCE_MODE：命中 helmet/home 即短路 BLE 直接钉死目标模式;否则进入 Scanning，以 5s 为窗口做短程 BLE 扫描并按名判定近场外设——扫到 200helmet 头盔即进 Bike，否则命中家庭 WiFi (AR_HOME_SSID) 或 qsm368_home 网关广播则进 Home，平局时头盔优先。进入任一模式前先 systemctl 停对家单元(共抢 X11:0)再 start 目标单元，随后每 3s 重扫刷新 last_seen。为消除门口/院子的模式抖动引入滞回:头盔丢失维持 Bike 15s 宽限,网关/家庭 WiFi 需 10s 确认才切 Home,两者皆无则保持上一模式;头盔重新出现可立即抢占回 Bike。收到 SIGTERM/SIGINT 则停掉当前记账单元后干净退出,不残留半运行 UI。
