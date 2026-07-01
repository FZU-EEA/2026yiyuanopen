## 头盔主机传感与上云管线

```mermaid
flowchart TB
    subgraph SENS["板载/外接传感器 (I2C 100kHz + ADC)"]
        HR["MAX30105 心率<br/>I2C 0x57"]
        GS["LIS2DH12 三轴加速度<br/>I2C 0x19 碰撞/G值"]
        LDR["GL5528 光敏 LDR<br/>ADC PC5"]
        TH["AHT20 温湿度<br/>I2C 0x38"]
        GNSS["EC200U GNSS<br/>定位 10s"]
    end

    subgraph MCU["NUCLEO-F413ZH 头盔主机 (定制 MicroPython / QuecPython)"]
        CORE["main.py 采集核心<br/>STM32F413ZH · _thread 多线程"]
        UPLD["upload_loop 上传线程<br/>1Hz 组 15 字段 CSV"]
        BLE["helmet_ble 遥测服务<br/>广播名 200helmet"]
        AUD["audio_record_uploader<br/>C13 键录 5s WAV"]
        ATLK["at_lock 串行化<br/>BLE/GNSS/TCP 互斥"]
    end

    subgraph OUT["灯效执行 (本机输出)"]
        WS["WS2812 左转向灯条<br/>PG8 · 18 LED 流光"]
        HL["PF6 硬件 PWM 头灯<br/>TIM10_CH1 · 光敏联动"]
    end

    subgraph EDGE["EC200U 4G 模组 (LTE Cat.1)"]
        LTE["AT 客户端<br/>TCP / HTTP 上行"]
    end

    subgraph CLOUD["云端 114.66.31.212"]
        TCP["TCP :9001<br/>遥测 CSV 入库"]
        HTTP["HTTP :5000/upload<br/>事故录音存档"]
    end

    A7Z["A7Z AR 眼镜主机<br/>ar-ble-hub central"]

    HR --> CORE
    GS --> CORE
    LDR --> CORE
    TH --> CORE
    GNSS --> CORE

    CORE --> UPLD
    CORE --> BLE
    CORE --> AUD
    CORE -. 争用仲裁 .-> ATLK
    ATLK -. 冷却时序 .-> UPLD
    ATLK -. 冷却时序 .-> BLE
    ATLK -. 冷却时序 .-> AUD

    LDR -->|光敏阈值| HL
    CORE -->|转向指令| WS

    UPLD -->|15 字段 CSV 1Hz| LTE
    AUD -->|WAV 512B/块| LTE
    LTE -->|遥测上行| TCP
    LTE -->|录音上行| HTTP

    BLE -->|"遥测 0xFFE1 帧 200,1,BPM,SPD,SAT,GPS,201"| A7Z
    A7Z -->|"灯控 0xFFE2 帧 210,H,L,R,211"| BLE
    BLE -->|灯控入队| WS
```

本图描绘头盔主机 NUCLEO-F413ZH（定制 MicroPython/QuecPython）配合 EC200U 4G 模组的完整传感与上云链路。板载 I2C 总线挂接 MAX30105 心率（0x57）、LIS2DH12 三轴加速度（0x19，用于碰撞/G 值检测）、AHT20 温湿度（0x38），外加 PC5 ADC 上的 GL5528 光敏电阻与 EC200U 内置 GNSS。采集核心 main.py 以 _thread 多线程运行：upload_loop 每秒把 15 字段 CSV（ax/ay/az/ldr/lat/lon/alt/speed/hdop/sat/fix/utc/temp/humi/bpm）经 EC200U LTE TCP 上行到云端 114.66.31.212:9001；audio_record_uploader 在按 C13 键录制 5s WAV 后经 HTTP POST 到 :5000/upload 做事故录音存档。本机侧，光敏读数驱动 PF6 硬件 PWM 头灯（TIM10_CH1）自动调光，转向指令驱动 PG8 上的 WS2812 左转向灯条流光。helmet_ble 以广播名 200helmet 向 A7Z AR 眼镜主机上报遥测帧（0xFFE1: 200,1,BPM,SPD,SAT,GPS,201），并接收 A7Z 下发的灯控帧（0xFFE2: 210,H,L,R,211）联动灯效。由于 BLE、GNSS、TCP 共用固件同一个 AT client，at_lock 加冷却时间戳把三者串行化，规避固件级 AT 冲突。
