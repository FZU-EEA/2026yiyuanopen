## A7Z systemd 服务拓扑与启动依赖

```mermaid
flowchart TB
    systemd["systemd 247 · Debian 11 bullseye"]

    subgraph HW["共享硬件资源 (A7Z)"]
        hci0["hci0 · AIC8800D80 BLE\n单 LE-initiator 槽"]
        x11["X11 :0 · lightdm\nAR 眼镜 DP Alt 1920x1080"]
    end

    subgraph SW["模式仲裁与 BLE 中枢"]
        switcher["ar-mode-switcher.service\nRestartSec=3 · 5s BLE 扫描窗口"]
        blehub["ar-ble-hub / ar-glove.service\nroot · 唯一 BLE central · 独占 hci0"]
    end

    subgraph UI["二选一 UI 服务 (共抢 X11 :0)"]
        arhud["ar-hud.service\n骑行 HUD (Slint 软渲染)"]
        home["smart-home.service\n居家中控 UI\nConflicts=ar-hud.service"]
    end

    calib["glove-calib.service\noneshot · TimeoutStartSec=120"]

    subgraph FILES["套接字 / 状态 / 日志"]
        sock["/run/ar-helmet.sock\n遥测+雷达广播(64)"]
        caljson["/etc/ar-glove/calib.json\nmtime 热重载"]
        logs["journalctl -u ·\nRUST_LOG=info,*=debug"]
    end

    systemd --> switcher
    systemd -.随机启动.-> blehub

    switcher -->|"扫到 200helmet"| arhud
    switcher -->|"扫到 qsm368_home"| home
    switcher -.显式互停 systemctl.-> arhud
    switcher -.显式互停 systemctl.-> home

    blehub -->|"每2s 迟滞仲裁 systemctl 切换"| arhud
    blehub -->|"Victory 手势粘性锁"| home
    blehub -.启动时停 bluetoothd + ar-mode-switcher.-> switcher

    blehub ===|"独占接管\nhciconfig down/up + btmgmt"| hci0
    switcher -.bluer 5s 扫描争用.-> hci0
    calib -.setup_controller 接管.-> hci0

    calib -.先停让出屏幕+射频.-> home
    calib -.先停让出射频.-> blehub
    calib -->|"采集三姿势写入"| caljson
    caljson -->|"ar-ble-hub 热加载"| blehub

    blehub -->|"广播头盔/雷达帧"| sock
    sock -->|"消费遥测+威胁环"| arhud

    arhud --> x11
    home --> x11

    switcher --> logs
    blehub --> logs
    arhud --> logs
    home --> logs
```

上图刻画 Radxa Cubie A7Z(Debian 11 / systemd 247)上 AR 头显的服务拓扑与启动依赖。核心矛盾是两处独占资源:hci0 蓝牙适配器(AIC8800D80 仅一个 LE-initiator 槽)与 X11 :0 显示(AR 眼镜 DP Alt 输出)。ar-ble-hub(生产单元名 ar-glove.service)是唯一的 BLE central,启动时以 hciconfig down/up + btmgmt 接管并独占 hci0,并停掉 bluetoothd 与 ar-mode-switcher 以免争用射频;它把头盔遥测与 RK3588 雷达帧广播到 /run/ar-helmet.sock 供 ar-hud 消费。骑行 UI(ar-hud.service)与居家 UI(smart-home.service)共抢 X11 :0 二选一,smart-home 声明 Conflicts=ar-hud.service。模式仲裁存在两条路径:v1 的 ar-mode-switcher.service 用 5s BLE 扫描窗口(扫到 200helmet→ar-hud、扫到 qsm368_home→smart-home)并 systemctl 显式互停;v2 由 ar-ble-hub 每 2s 迟滞仲裁直接 systemctl 切换、并响应 Victory 手势粘性手动锁。glove-calib.service 为 oneshot(TimeoutStartSec=120),运行前停 smart-home 与 ar-glove 让出屏幕与射频、独占 hci0 采集三姿势,写 /etc/ar-glove/calib.json,退出后重启二者,ar-ble-hub 按 mtime 热加载新校准。各服务日志经 journalctl(RUST_LOG 控制级别)统一收敛。
