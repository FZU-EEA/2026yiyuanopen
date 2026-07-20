package com.yiyuan.smarthome.data

import com.yiyuan.smarthome.UiState
import kotlin.math.cos
import kotlin.math.sin

/** 演示数据:云端预览/无板子时填满界面用,也方便看 UI 效果。 */
object DemoData {
    fun state(): UiState {
        val living = Room(
            "living", "客厅", listOf(
                DeviceState("living.light_main", "主灯", "light", true, 80.0, 0.0, 100.0, "%", "亮度 80%"),
                DeviceState("living.ac", "空调", "ac", true, 24.0, 16.0, 30.0, "°C", "制冷 24°C"),
                DeviceState("living.tv", "电视", "tv", false, 0.0, 0.0, 100.0, "", "已关闭"),
                DeviceState("living.curtain", "窗帘", "curtain", true, 60.0, 0.0, 100.0, "%", "开启 60%"),
            )
        )
        val bedroom = Room(
            "bedroom", "卧室", listOf(
                DeviceState("bedroom.light", "床头灯", "light", false, 30.0, 0.0, 100.0, "%", "已关闭"),
                DeviceState("bedroom.fan", "风扇", "fan", true, 2.0, 0.0, 3.0, "档", "2 档"),
                DeviceState("bedroom.humi", "加湿器", "humi", true, 50.0, 0.0, 100.0, "%", "湿度 50%"),
            )
        )
        val kitchen = Room(
            "kitchen", "厨房", listOf(
                DeviceState("kitchen.light", "吊灯", "light", true, 100.0, 0.0, 100.0, "%", "亮度 100%"),
                DeviceState("kitchen.speaker", "音箱", "speaker", false, 40.0, 0.0, 100.0, "%", "音量 40%"),
            )
        )
        val tele = mapOf(
            "living" to RoomTelemetry("living", 23.5, 48.0, 1250.0, 8.5, 18.0, 420.0, 90.0, 42.0, 350.0, 88, 0.0),
            "bedroom" to RoomTelemetry("bedroom", 22.0, 52.0, 180.0, 2.1, 12.0, 410.0, 60.0, 30.0, 120.0, 92, 0.0),
            "kitchen" to RoomTelemetry("kitchen", 26.0, 55.0, 600.0, 3.4, 30.0, 480.0, 120.0, 55.0, 500.0, 78, 0.0),
        )
        return UiState(
            connected = true,
            statusLine = "演示模式 · 3 房间",
            rooms = listOf(living, bedroom, kitchen),
            scenes = listOf(
                Scene("home", "回家", 0xFF4CAF50),
                Scene("movie", "电影", 0xFF7E57C2),
                Scene("sleep", "睡眠", 0xFF3F51B5),
                Scene("away", "离家", 0xFFFF7043),
            ),
            telemetry = tele,
            securityMode = "home",
            family = listOf(
                FamilyMember("dad", "爸爸", 0, true, "家长"),
                FamilyMember("mom", "妈妈", 0, true, "家长"),
                FamilyMember("kid", "小明", 0, false, "学生"),
                FamilyMember("gran", "奶奶", 0, true, "老人"),
            ),
            ec200uHasData = true,
            asr = "打开客厅的灯",
            ec200u = Ec200uMetrics(
                ax = 0.02, ay = -0.05, az = 0.99, aMs2 = 9.81, ldr = 620,
                lat = 24.88012, lon = 118.75583, alt = 35.2, spd = 0.4, hdop = 1.1,
                sats = 12, fix = "3D", utc = "12:30:05", temp = 28.5, humi = 61.0, heartBpm = 74,
            ),
            radar = RadarState(
                connected = true, status = "演示", targets = listOf(
                    RadarTarget(2.4f, -12f, 0.8f, 1),
                    RadarTarget(5.1f, 18f, -1.2f, 2),
                    RadarTarget(8.0f, 3f, 0f, 3),
                )
            ),
            lidar = lidarFrame(0.0),
            lamps = lamps(),
            presenceOnline = true,
            presence = presenceSensors(0.0),
            ecConfig = EcConfig(phoneNumber = "13800138000", emergencyPhone = "120", threshold = 25.0),
            ecAlert = EcAlertConfig(enabled = true, threshold = 25.0, number = "120"),
            ecSms = EcSmsConfig(enabled = true, number = "120", text = "检测到碰撞，请求救援！"),
            ecCrashPending = true, ecCrashRemain = 12,   // 演示:展示原生碰撞取消横幅
            xiaomi = xiaomiDevices(),
            powerHistory = List(40) { 600.0 + 400 * kotlin.math.sin(it / 5.0) + (it % 7) * 30 },
            heartHistory = List(40) { 72.0 + 6 * kotlin.math.sin(it / 4.0) },
        )
    }

    private const val GROUND = -1.7f     // 传感器架高 ~1.7m,地面在 z=-1.7

    /**
     * 演示用假 LiDAR 帧(3D):地面同心扫描环 + 一面墙 + 立体车辆/行人点簇 + 检测框,随 t 运动。
     * 输出 cloud 为 xyz 三元组(米),与真实解码路径同格式,可直接被 3D 视图拖动查看。
     */
    fun lidarFrame(t: Double): LidarFrame {
        val rng = kotlin.random.Random((t * 10).toInt() + 1)
        val c = ArrayList<Float>(9000)
        fun p(x: Float, y: Float, z: Float) { c.add(x); c.add(y); c.add(z) }
        // 地面:同心扫描环(半径越大点越多),带轻微起伏
        var ring = 3f
        while (ring <= 32f) {
            val cnt = (ring * 5).toInt()
            for (k in 0 until cnt) {
                val a = k.toFloat() / cnt * 6.2832f
                val rr = ring + rng.nextFloat() * 0.35f
                p(rr * sin(a).toFloat(), rr * cos(a).toFloat(), GROUND + rng.nextFloat() * 0.08f)
            }
            ring += 1.4f
        }
        // 右侧一面"墙/建筑":竖直点面(给 3D 拖动一个明显的立体参照)
        for (i in 0 until 900) {
            val yy = 6f + rng.nextFloat() * 20f
            val zz = GROUND + rng.nextFloat() * 6f
            p(17f + rng.nextFloat() * 0.3f, yy, zz)
        }
        // 立体长方体点簇(车/卡车/行人),填充成盒子
        fun box(cx: Float, cy: Float, hw: Float, hl: Float, ht: Float, num: Int) {
            repeat(num) {
                p(cx + (rng.nextFloat() * 2 - 1) * hw,
                  cy + (rng.nextFloat() * 2 - 1) * hl,
                  GROUND + rng.nextFloat() * ht)
            }
        }
        val c1x = (6 * sin(t * 0.3)).toFloat();     val c1y = (14 + 3 * cos(t * 0.4)).toFloat()
        val c2x = (-9 + 2 * cos(t * 0.5)).toFloat(); val c2y = (9 + 2 * sin(t * 0.3)).toFloat()
        val c3x = (-4 + 3 * sin(t * 0.2)).toFloat(); val c3y = (22 + 2 * cos(t * 0.25)).toFloat()
        box(c1x, c1y, 1.0f, 2.3f, 1.5f, 180)      // 汽车
        box(c2x, c2y, 0.4f, 0.9f, 1.6f, 70)       // 电动车
        box(c3x, c3y, 1.3f, 3.6f, 2.9f, 220)      // 卡车
        return LidarFrame(
            fid = (t * 6).toInt(), live = true, srcfps = 10f, npts = c.size / 3,
            cloud = c.toFloatArray(),
            obj = listOf(LidarObj("car", c1x, c1y), LidarObj("ebike", c2x, c2y), LidarObj("truck", c3x, c3y))
        )
    }

    /** 演示用在线台灯。 */
    fun lamps(): List<LampInfo> = listOf(
        LampInfo("FFFE14", "DSLamp-FFFE14", online = true, power = true,
            color = listOf(135, 206, 235), brightness = 0.5f, effect = "static", wifi = true, mqtt = true),
    )

    /** 演示用假人体存在传感器:距离随 t 缓慢摆动。 */
    fun presenceSensors(t: Double): List<PresenceInfo> = listOf(
        PresenceInfo(
            id = "75B340", present = true, state = 3,
            mvCm = (250 + 120 * sin(t * 0.5)).toInt(), mvE = 100,
            stCm = (150 + 40 * sin(t * 0.3)).toInt(), stE = (80 + 20 * sin(t * 0.7)).toInt(),
        ),
    )

    /** 演示用米家真实设备(插座可控 + 电视可遥控 + 若干只读)。 */
    fun xiaomiDevices(): List<XiaomiDevice> = listOf(
        XiaomiDevice("781037707", "米家智能插座3", "plug", on = true, controllable = true),
        XiaomiDevice("903459707", "REDMI G Pro 27U", "tv", on = true, remote = true, controllable = true),
        XiaomiDevice("803471708", "小米电视S55 Mini LED", "tv", on = false, remote = true, controllable = true),
        XiaomiDevice("543514677", "小米小爱音箱 Play", "speaker", on = true),
        XiaomiDevice("ir.1882", "空调", "ac", on = false),
        XiaomiDevice("miwifi.1", "老周的路由器", "router", on = true),
    )

    /** 演示用假 BLE 扫描结果(两盏 DSLamp)。 */
    fun bleDevices(): List<BleDevice> = listOf(
        BleDevice("58:E6:C5:14:F3:02", "DSLamp-FFFE14", -58, "FFFE14"),
        BleDevice("58:E6:C5:0A:2B:77", "DSLamp-0A2B77", -76, "0A2B77"),
    )

    /** 演示用假毫米波目标:1~2 个人在走廊里来回走(供 CI 截图看到点+轨迹)。 */
    fun mmwaveTargets(t: Double): List<MmwaveTarget> {
        val a = MmwaveTarget(
            id = 1,
            x = (2.4 * sin(t * 0.4)).toFloat(),            // 沿走廊 ±2.4m 来回
            y = (2.6 + 1.0 * sin(t * 0.25)).toFloat(),      // 离墙 1.6~3.6m
            v = (-0.35 * cos(t * 0.4)).toFloat(), inside = true)
        val list = mutableListOf(a)
        if (sin(t * 0.15) > -0.3) {                        // 第二个人间歇出现
            list.add(MmwaveTarget(
                id = 2,
                x = (-1.2 + 2.2 * cos(t * 0.3)).toFloat(),
                y = (4.2 + 1.3 * sin(t * 0.2)).toFloat(),
                v = (0.25 * sin(t * 0.3)).toFloat(), inside = true))
        }
        return list
    }
}
