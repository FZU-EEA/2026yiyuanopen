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
            powerHistory = List(40) { 600.0 + 400 * kotlin.math.sin(it / 5.0) + (it % 7) * 30 },
            heartHistory = List(40) { 72.0 + 6 * kotlin.math.sin(it / 4.0) },
        )
    }

    /** 演示用假 LiDAR 帧:地面散点 + 两团"车"点 + 检测框,随 t 动。 */
    fun lidarFrame(t: Double): LidarFrame {
        val rng = kotlin.random.Random((t * 10).toInt() + 1)
        val pts = ArrayList<List<Float>>(620)
        for (i in 0 until 480) {                     // 地面/环境散点
            val ang = rng.nextFloat() * 6.2832
            val r = rng.nextFloat() * 30f
            pts.add(listOf((r * sin(ang)).toFloat(), (r * cos(ang)).toFloat(), rng.nextFloat() * 4f - 2f))
        }
        val c1x = (6 * sin(t * 0.3)).toFloat();  val c1y = (13 + 3 * cos(t * 0.4)).toFloat()
        val c2x = (-8 + 2 * cos(t * 0.5)).toFloat(); val c2y = (8 + 2 * sin(t * 0.3)).toFloat()
        repeat(70) { pts.add(listOf(c1x + rng.nextFloat() * 2 - 1, c1y + rng.nextFloat() * 3 - 1.5f, rng.nextFloat() * 1.5f)) }
        repeat(50) { pts.add(listOf(c2x + rng.nextFloat() * 1.5f - 0.75f, c2y + rng.nextFloat() * 2 - 1, rng.nextFloat())) }
        return LidarFrame(
            fid = (t * 6).toInt(), live = true, srcfps = 10f, npts = pts.size,
            pts = pts, obj = listOf(LidarObj("car", c1x, c1y), LidarObj("ebike", c2x, c2y))
        )
    }
}
