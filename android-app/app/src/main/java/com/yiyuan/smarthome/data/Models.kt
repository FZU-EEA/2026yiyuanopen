package com.yiyuan.smarthome.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * 数据模型 —— 一对一对齐 RK3568 后端(smart-home-backend)的 JSON。
 * 后端序列化用 by_alias=True,所以字段是 camelCase(valueLabel/roomId/powerW...);
 * 这里 Kotlin 属性名直接取 JSON key,只有 snake_case 的字段才用 @SerialName。
 */

@Serializable
data class DeviceState(
    val id: String,
    val name: String,
    val type: String,            // light | ac | tv | curtain | fan | speaker | ...
    val on: Boolean = false,
    val value: Double = 0.0,
    val min: Double = 0.0,
    val max: Double = 100.0,
    val unit: String = "",
    val valueLabel: String = "",
)

@Serializable
data class Room(
    val id: String,
    val name: String,
    val devices: List<DeviceState> = emptyList(),
)

@Serializable
data class Scene(
    val id: String,
    val name: String,
    val color: Long = 0,         // 0xAARRGGBB
)

@Serializable
data class RoomTelemetry(
    val roomId: String,
    val temperature: Double = 0.0,   // °C
    val humidity: Double = 0.0,      // %
    val powerW: Double = 0.0,        // 当前功率 W
    val dailyKwh: Double = 0.0,      // 今日累计 kWh
    val pm25: Double = 0.0,          // µg/m³
    val co2: Double = 0.0,           // ppm
    val voc: Double = 0.0,           // TVOC 0..500
    val noiseDb: Double = 0.0,       // dB
    val lux: Double = 0.0,           // 照度
    val comfortScore: Int = 0,       // 0..100
    val updatedAt: Double = 0.0,
)

@Serializable
data class Weather(
    val temperature: Double = 0.0,
    val humidity: Double = 0.0,
    val aqi: Int = 0,
    val aqiLabel: String = "",
    val condition: String = "",
    val city: String = "",
)

@Serializable
data class Telemetry(
    val rooms: List<RoomTelemetry> = emptyList(),
    val weather: Weather = Weather(),
)

@Serializable
data class FamilyMember(
    val id: String,
    val name: String,
    val avatarColor: Long = 0,
    val present: Boolean = false,
    val role: String = "",
)

/** BLE 配网:板子扫到的一盏 DSLamp(GET /api/ble/scan)。 */
@Serializable
data class BleDevice(
    val addr: String,
    val name: String = "",
    val rssi: Int = 0,
    val suffix: String = "",
)

/** GET /api/state 的全量快照(只取 app 用到的字段,其余忽略)。 */
@Serializable
data class Snapshot(
    val rooms: List<Room> = emptyList(),
    val scenes: List<Scene> = emptyList(),
    val telemetry: Telemetry = Telemetry(),
    val securityMode: String = "disarm",
    val family: List<FamilyMember> = emptyList(),
    val revision: Int = 0,
)

/** EC200U 实时参数(/api/sensor/ec200u 的 latest,或 WS ec_metrics_update 的 latest)。 */
@Serializable
data class Ec200uMetrics(
    val ax: Double? = null,          // 加速度 g
    val ay: Double? = null,
    val az: Double? = null,
    @SerialName("a_ms2") val aMs2: Double? = null,  // 合成加速度 m/s²
    val ldr: Int? = null,            // 光敏 0..1024
    val lat: Double? = null,         // GPS 纬度
    val lon: Double? = null,         // GPS 经度
    val alt: Double? = null,         // 海拔 m
    val spd: Double? = null,         // 速度 km/h
    val hdop: Double? = null,
    val sats: Int? = null,           // 卫星数
    val fix: String? = null,         // 3D / 2D / none
    val utc: String? = null,
    val temp: Double? = null,        // 温度 °C
    val humi: Double? = null,        // 湿度 %
    @SerialName("heart_bpm") val heartBpm: Int? = null, // 心率
    val ts: Double? = null,
)

/** 雷达单个目标(从 BLE 二进制帧解出来,不参与 JSON 序列化)。 */
data class RadarTarget(
    val rangeM: Float,      // 距离 m
    val angleDeg: Float,    // 角度 °(正=右)
    val velocity: Float,    // 速度 m/s(>0 靠近)
    val id: Int,
)

/** DSLamp 台灯(MQTT,后端 /api/lamps + lamps_update):日常控制状态。 */
data class LampInfo(
    val suffix: String,
    val name: String = "",
    val online: Boolean = true,
    val power: Boolean = false,
    val color: List<Int> = listOf(135, 206, 235),  // [r,g,b]
    val brightness: Float = 0.3f,                    // 0..1
    val effect: String = "static",                   // static|rainbow_cycle|rainbow_chase|breath|off
    val wifi: Boolean = false,
    val mqtt: Boolean = false,
)

/** 米家设备(MIoT 云 + 小米电视 6095 局域网,后端 /api/xiaomi + xiaomi_update)。 */
data class XiaomiDevice(
    val did: String,
    val name: String = "",
    val type: String = "",            // plug|tv|speaker|ac|router|phone|band|light|fan|other
    val on: Boolean = false,
    val value: Float = 0f,
    val valueLabel: String = "",
    val remote: Boolean = false,      // 支持遥控按键(电视/显示器)
    val controllable: Boolean = false, // 可开关/控制(否则只读状态)
)

/** 毫米波雷达(E54-24LD12D)走廊人员目标:笛卡尔坐标(米),稳定 id 由后端就近匹配给出。 */
data class MmwaveTarget(
    val id: Int,
    val x: Float,           // 沿走廊(左右 ±)米
    val y: Float,           // 离墙(朝走廊内为正)米
    val v: Float,           // 速度 m/s(靠近为负)
    val inside: Boolean = true,  // 是否在手册有效探测范围内
)

/** EC200U 设备配置(云 5000 /device/config):常用电话 / 紧急电话 / 碰撞阈值。 */
data class EcConfig(
    val phoneNumber: String = "",
    val emergencyPhone: String = "",
    val threshold: Double = 25.0,
)

/** EC200U 碰撞报警配置(云 5000 /alert/config):开关 / 阈值 / 报警号码。 */
data class EcAlertConfig(
    val enabled: Boolean = false,
    val threshold: Double = 25.0,
    val number: String = "",
)

/** EC200U 碰撞短信配置(云 5000 /sms/config):开关 / 号码 / 内容。和 web 一致。 */
data class EcSmsConfig(
    val enabled: Boolean = false,
    val number: String = "",
    val text: String = "检测到碰撞，请求救援！",
)

/** EC200U 实时遥测里的碰撞预警状态(云 5000 /data/latest 的 crash_pending/crash_remain,
 * 由 0705+ 设备固件上报)。pending=设备正处于 15s 取消窗口;remain=剩余秒。 */
data class EcCrashPending(
    val pending: Boolean = false,
    val remain: Int = 0,
)

/** 人体存在传感器(E54-24LD12B,后端 presence_update / GET /api/presence 的 sensors 项)。 */
data class PresenceInfo(
    val id: String,
    val present: Boolean = false,
    val state: Int = 0,      // 0=无人 1=运动 2=静止 3=运动+静止
    val mvCm: Int = 0,       // 运动目标距离 cm(0.2~4.5m)
    val mvE: Int = 0,        // 运动能量 0~100
    val stCm: Int = 0,       // 静止目标距离 cm
    val stE: Int = 0,        // 静止能量 0~100
)

/** LiDAR 检测框(云端 /frame.json 的 obj 项):类别 + BEV 坐标(米)。 */
@Serializable
data class LidarObj(
    val c: String = "car",   // car | ebike | ped | truck
    val x: Float = 0f,       // BEV x(米,右为正)
    val y: Float = 0f,       // BEV y(米,前为正)
)

/** /frame.bin 里的 meta 段(JSON):帧号 + 状态 + 检测框。点云另走原始字节解码。 */
@Serializable
data class LidarMeta(
    val fid: Int = 0,
    val live: Boolean = false,       // age<2s 为 LIVE
    val age: Float = 0f,
    val srcfps: Float = 0f,
    val obj: List<LidarObj> = emptyList(),
)

/**
 * LiDAR 一帧:点云在客户端从原始 Velodyne 字节解出(见 [VelodyneDecoder]),不再依赖服务器渲染。
 * [cloud] 为 xyz 三元组(米),供 3D 视图直接消费。
 */
data class LidarFrame(
    val fid: Int = 0,
    val live: Boolean = false,       // age<2s 为 LIVE,否则 STALE
    val age: Float = 0f,
    val srcfps: Float = 0f,
    val npts: Int = 0,               // 本地解出的点数
    val obj: List<LidarObj> = emptyList(),
    val cloud: FloatArray = FloatArray(0),  // 点云 [x0,y0,z0, x1,y1,z1, ...] 米(本地解码)
) {
    override fun equals(other: Any?) = this === other      // 每帧都是新实例,按引用比即可(避免 FloatArray 深比)
    override fun hashCode() = fid * 31 + npts
}
