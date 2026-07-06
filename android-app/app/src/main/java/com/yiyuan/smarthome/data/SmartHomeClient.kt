package com.yiyuan.smarthome.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.floatOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit

/** WebSocket 推来的实时事件(后端 /api/ws,帧用 "kind",EC200U 用 "type")。 */
sealed interface WsEvent {
    data class Hello(val snapshot: Snapshot) : WsEvent
    data class DeviceUpdate(val device: DeviceState, val roomId: String) : WsEvent
    data class SceneActivated(val sceneId: String) : WsEvent
    data class TelemetryUpdate(val telemetry: Telemetry) : WsEvent
    data class SecurityModeChanged(val mode: String) : WsEvent
    data class FamilyUpdate(val family: List<FamilyMember>) : WsEvent
    data class Ec200uUpdate(val hasData: Boolean, val latest: Ec200uMetrics?) : WsEvent
    data class AsrUpdate(val text: String) : WsEvent
    data class RadarUpdate(val connected: Boolean, val targets: List<RadarTarget>) : WsEvent
    // BLE 配网(板子当 BLE 主机):扫描结果 / 灯状态 / 配网进度
    data class BleScanResult(val scanning: Boolean, val devices: List<BleDevice>) : WsEvent
    data class BleLampState(val addr: String, val wifi: Boolean, val mqtt: Boolean, val power: Boolean) : WsEvent
    data class BleProvisionStatus(val addr: String, val state: String, val message: String) : WsEvent
    // 毫米波雷达(走廊人员定位):当前目标(带稳定 id)
    data class MmwaveUpdate(val online: Boolean, val targets: List<MmwaveTarget>) : WsEvent
    // DSLamp 台灯(MQTT):在线灯 + 状态
    data class LampsUpdate(val lamps: List<LampInfo>) : WsEvent
    data class PresenceUpdate(val online: Boolean, val sensors: List<PresenceInfo>) : WsEvent
    // 米家设备(MIoT 云 + 电视 6095):真实设备列表 + 状态
    data class XiaomiUpdate(val devices: List<XiaomiDevice>) : WsEvent
    object Connected : WsEvent
    data class Disconnected(val reason: String) : WsEvent
}

/**
 * 连 RK3568 后端。默认走 **云端中转**(114.66.31.212:8080,公网可达,任意网络都能用):
 * 板子经反向 SSH 隧道把 :8765 挂到云端,nginx 反代 /api/(含 WS)并加 basic-auth。
 * 局域网直连则改 host=192.168.3.199 port=8765 并清空 basicUser(见 setServer)。
 */
class SmartHomeClient(
    @Volatile var host: String = "114.66.31.212",
    @Volatile var port: Int = 8080,
    @Volatile var token: String = "",
    @Volatile var basicUser: String = "admin",         // 云中转 nginx basic-auth 账号
    @Volatile var basicPass: String = "SmartHome2026",  // 云中转 nginx basic-auth 密码
) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)   // WS 长连接不超时
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private fun base() = "http://$host:$port"
    private val jsonMedia = "application/json".toMediaType()

    /** 认证头:云中转优先 basic-auth,否则 AR_TOKEN Bearer,局域网直连则无。 */
    private fun authHeader(): String = when {
        basicUser.isNotBlank() -> okhttp3.Credentials.basic(basicUser, basicPass)
        token.isNotBlank() -> "Bearer $token"
        else -> ""
    }

    private fun Request.Builder.auth(): Request.Builder {
        val h = authHeader()
        return if (h.isNotBlank()) header("Authorization", h) else this
    }

    // ---------------- 控制(REST,返回 HTTP 状态码;-1=网络错误) ----------------

    suspend fun toggleDevice(deviceId: String): Int =
        execCode(post("/api/devices/$deviceId/toggle"))

    suspend fun setDeviceValue(deviceId: String, value: Double, turnOnIfNeeded: Boolean = true): Int =
        execCode(put("/api/devices/$deviceId/value", """{"value":$value,"turn_on_if_needed":$turnOnIfNeeded}"""))

    suspend fun activateScene(sceneId: String): Int =
        execCode(post("/api/scenes/$sceneId/activate"))

    suspend fun setSecurityMode(mode: String): Int =
        execCode(put("/api/security/mode", """{"mode":"$mode"}"""))

    suspend fun setFamilyPresence(memberId: String, present: Boolean): Int =
        execCode(put("/api/family/$memberId/presence", """{"present":$present}"""))

    /** 毫米波"放点模拟":把 App 雷达图上手动放的目标推给板子,板子广播 mmwave_update(web 同步)。 */
    suspend fun postMmwaveSim(x: Float, y: Float, v: Float = 0f): Int =
        execCode(postJson("/api/radar/mmwave/sim",
            """{"active":true,"targets":[{"x":$x,"y":$y,"v":$v}]}"""))

    suspend fun clearMmwaveSim(): Int =
        execCode(postJson("/api/radar/mmwave/sim", """{"active":false}"""))

    // ---------------- BLE 配网(板子当 BLE 主机;结果经 WS 回推) ----------------

    /** 触发扫描(GET,服务端阻塞约 6s);设备列表经 WS ble_scan_result 回推。 */
    suspend fun bleScan(): Int =
        execCode(Request.Builder().url(base() + "/api/ble/scan").get().auth().build())

    /** GATT 连接选中的灯;状态经 WS ble_lamp_state 回推。 */
    suspend fun bleConnect(addr: String): Int = execCode(post("/api/ble/$addr/connect"))

    suspend fun bleDisconnect(addr: String): Int = execCode(post("/api/ble/$addr/disconnect"))

    /** 写 Wi-Fi 凭据配网;进度经 WS ble_provision_status 回推。 */
    suspend fun bleProvision(addr: String, ssid: String, password: String): Int {
        val body = kotlinx.serialization.json.buildJsonObject {
            put("ssid", ssid); put("password", password)
        }.toString()
        return execCode(postJson("/api/ble/$addr/provision", body))
    }

    suspend fun fetchSnapshot(): Snapshot? = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(Request.Builder().url(base() + "/api/state").get().auth().build())
                .execute().use { it.body?.string() }
        }.getOrNull()?.let { runCatching { json.decodeFromString<Snapshot>(it) }.getOrNull() }
    }

    private fun post(path: String): Request =
        Request.Builder().url(base() + path).post(ByteArray(0).toRequestBody()).auth().build()

    private fun put(path: String, body: String): Request =
        Request.Builder().url(base() + path).put(body.toRequestBody(jsonMedia)).auth().build()

    private fun postJson(path: String, body: String): Request =
        Request.Builder().url(base() + path).post(body.toRequestBody(jsonMedia)).auth().build()

    private suspend fun execCode(req: Request): Int = withContext(Dispatchers.IO) {
        runCatching { http.newCall(req).execute().use { it.code } }.getOrDefault(-1)
    }

    // ---------------- 实时(WebSocket) ----------------

    /** 连 /api/ws,返回事件流。断线后由上层(ViewModel)负责重连。 */
    fun connect(): Flow<WsEvent> = callbackFlow {
        val url = buildString {
            append("http://$host:$port/api/ws")
            if (basicUser.isBlank() && token.isNotBlank()) append("?token=$token")
        }
        val reqB = Request.Builder().url(url)
        authHeader().takeIf { it.isNotBlank() }?.let { reqB.header("Authorization", it) }
        val listener = object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                trySend(WsEvent.Connected)
            }
            override fun onMessage(ws: WebSocket, text: String) {
                parse(text)?.let { trySend(it) }
            }
            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                trySend(WsEvent.Disconnected("closed $code"))
                close()
            }
            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                trySend(WsEvent.Disconnected(t.message ?: "failure"))
                close()
            }
        }
        val ws = http.newWebSocket(reqB.build(), listener)
        awaitClose { ws.cancel() }
    }

    private fun parse(text: String): WsEvent? = runCatching {
        val obj = json.parseToJsonElement(text).jsonObject
        when (obj["kind"]?.jsonPrimitive?.contentOrNull
            ?: obj["type"]?.jsonPrimitive?.contentOrNull) {
            "hello" -> WsEvent.Hello(json.decodeFromJsonElement(Snapshot.serializer(), obj["snapshot"]!!))
            "device_update" -> WsEvent.DeviceUpdate(
                json.decodeFromJsonElement(DeviceState.serializer(), obj["device"]!!),
                obj["room_id"]?.jsonPrimitive?.contentOrNull ?: "")
            "scene_activated" -> WsEvent.SceneActivated(obj["scene_id"]?.jsonPrimitive?.contentOrNull ?: "")
            "telemetry_update" -> WsEvent.TelemetryUpdate(
                json.decodeFromJsonElement(Telemetry.serializer(), obj["telemetry"]!!))
            "security_mode_changed" -> WsEvent.SecurityModeChanged(
                obj["mode"]?.jsonPrimitive?.contentOrNull ?: "disarm")
            "family_update" -> WsEvent.FamilyUpdate(
                json.decodeFromJsonElement(kotlinx.serialization.builtins.ListSerializer(FamilyMember.serializer()), obj["family"]!!))
            "ec_metrics_update" -> WsEvent.Ec200uUpdate(
                obj["has_data"]?.jsonPrimitive?.booleanOrNull ?: false,
                obj["latest"]?.let { el ->
                    runCatching { json.decodeFromJsonElement(Ec200uMetrics.serializer(), el) }.getOrNull()
                })
            "asr_update" -> WsEvent.AsrUpdate(obj["text"]?.jsonPrimitive?.contentOrNull ?: "")
            "radar_update" -> {
                val arr = obj["targets"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                val targets = arr.map { el ->
                    val o = el.jsonObject
                    RadarTarget(
                        rangeM = o["range"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        angleDeg = o["angle"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        velocity = o["velocity"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        id = o["id"]?.jsonPrimitive?.intOrNull ?: 0,
                    )
                }
                WsEvent.RadarUpdate(obj["connected"]?.jsonPrimitive?.booleanOrNull ?: true, targets)
            }
            "ble_scan_result" -> {
                val arr = obj["devices"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                val devices = arr.map { el ->
                    val o = el.jsonObject
                    BleDevice(
                        addr = o["addr"]?.jsonPrimitive?.contentOrNull ?: "",
                        name = o["name"]?.jsonPrimitive?.contentOrNull ?: "",
                        rssi = o["rssi"]?.jsonPrimitive?.intOrNull ?: 0,
                        suffix = o["suffix"]?.jsonPrimitive?.contentOrNull ?: "",
                    )
                }
                WsEvent.BleScanResult(obj["scanning"]?.jsonPrimitive?.booleanOrNull ?: false, devices)
            }
            "ble_lamp_state" -> {
                val st = obj["state"]?.jsonObject
                WsEvent.BleLampState(
                    addr = obj["addr"]?.jsonPrimitive?.contentOrNull ?: "",
                    wifi = st?.get("wifi")?.jsonPrimitive?.booleanOrNull ?: false,
                    mqtt = st?.get("mqtt")?.jsonPrimitive?.booleanOrNull ?: false,
                    power = st?.get("power")?.jsonPrimitive?.booleanOrNull ?: false,
                )
            }
            "ble_provision_status" -> WsEvent.BleProvisionStatus(
                obj["addr"]?.jsonPrimitive?.contentOrNull ?: "",
                obj["state"]?.jsonPrimitive?.contentOrNull ?: "",
                obj["message"]?.jsonPrimitive?.contentOrNull ?: "")
            "mmwave_update" -> {
                val arr = obj["targets"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                val targets = arr.map { el ->
                    val o = el.jsonObject
                    MmwaveTarget(
                        id = o["id"]?.jsonPrimitive?.intOrNull ?: 0,
                        x = o["x"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        y = o["y"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        v = o["v"]?.jsonPrimitive?.floatOrNull ?: 0f,
                        inside = o["inside"]?.jsonPrimitive?.booleanOrNull ?: true,
                    )
                }
                WsEvent.MmwaveUpdate(obj["status"]?.jsonPrimitive?.contentOrNull == "online", targets)
            }
            "presence_update" -> {
                val arr = obj["sensors"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                val sensors = arr.map { el ->
                    val o = el.jsonObject
                    PresenceInfo(
                        id = o["id"]?.jsonPrimitive?.contentOrNull ?: "?",
                        present = o["present"]?.jsonPrimitive?.booleanOrNull ?: false,
                        state = o["state"]?.jsonPrimitive?.intOrNull ?: 0,
                        mvCm = o["mv_cm"]?.jsonPrimitive?.intOrNull ?: 0,
                        mvE = o["mv_e"]?.jsonPrimitive?.intOrNull ?: 0,
                        stCm = o["st_cm"]?.jsonPrimitive?.intOrNull ?: 0,
                        stE = o["st_e"]?.jsonPrimitive?.intOrNull ?: 0,
                    )
                }
                WsEvent.PresenceUpdate(obj["status"]?.jsonPrimitive?.contentOrNull == "online", sensors)
            }
            "lamps_update" -> {
                val arr = obj["lamps"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                WsEvent.LampsUpdate(arr.mapNotNull { parseLamp(it.jsonObject) })
            }
            "xiaomi_update" -> {
                val arr = obj["devices"]?.jsonArray ?: kotlinx.serialization.json.JsonArray(emptyList())
                WsEvent.XiaomiUpdate(arr.mapNotNull { parseXiaomi(it.jsonObject) })
            }
            else -> null
        }
    }.getOrNull()

    /** 解析一盏灯 {suffix, state:{...}}。 */
    private fun parseLamp(o: JsonObject): LampInfo? {
        val suffix = o["suffix"]?.jsonPrimitive?.contentOrNull ?: return null
        val st = o["state"]?.jsonObject
        val color = st?.get("color")?.jsonArray?.mapNotNull { it.jsonPrimitive.intOrNull } ?: listOf(135, 206, 235)
        return LampInfo(
            suffix = suffix,
            name = st?.get("name")?.jsonPrimitive?.contentOrNull ?: "DSLamp-$suffix",
            online = st?.get("online")?.jsonPrimitive?.booleanOrNull ?: true,
            power = st?.get("power")?.jsonPrimitive?.booleanOrNull ?: false,
            color = if (color.size >= 3) color.take(3) else listOf(135, 206, 235),
            brightness = st?.get("brightness")?.jsonPrimitive?.floatOrNull ?: 0.3f,
            effect = st?.get("effect")?.jsonPrimitive?.contentOrNull ?: "static",
            wifi = st?.get("wifi")?.jsonPrimitive?.booleanOrNull ?: false,
            mqtt = st?.get("mqtt")?.jsonPrimitive?.booleanOrNull ?: false,
        )
    }

    /** 拉一次在线灯(启动/进设备页时,补 WS 可能 miss 的初始态)。 */
    suspend fun fetchLamps(): List<LampInfo> = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(Request.Builder().url(base() + "/api/lamps").get().auth().build())
                .execute().use { it.body?.string() }
        }.getOrNull()?.let { body ->
            runCatching {
                val arr = json.parseToJsonElement(body).jsonObject["lamps"]?.jsonArray
                arr?.mapNotNull { parseLamp(it.jsonObject) } ?: emptyList()
            }.getOrNull()
        } ?: emptyList()
    }

    // ---- DSLamp 台灯控制(MQTT via /api/lamps/*) ----
    suspend fun lampSetPower(suffix: String, on: Boolean): Int =
        execCode(postJson("/api/lamps/$suffix/power", """{"on":$on}"""))
    suspend fun lampSetBrightness(suffix: String, value: Float): Int =
        execCode(postJson("/api/lamps/$suffix/brightness", """{"value":$value}"""))
    suspend fun lampSetColor(suffix: String, r: Int, g: Int, b: Int): Int =
        execCode(postJson("/api/lamps/$suffix/color", """{"rgb":[$r,$g,$b]}"""))
    suspend fun lampSetEffect(suffix: String, effect: String): Int =
        execCode(postJson("/api/lamps/$suffix/effect", """{"effect":"$effect"}"""))

    // ---- 米家设备(MIoT 云 + 电视 6095 via /api/xiaomi/*) ----
    private fun parseXiaomi(o: JsonObject): XiaomiDevice? {
        val did = o["did"]?.jsonPrimitive?.contentOrNull ?: return null
        return XiaomiDevice(
            did = did,
            name = o["name"]?.jsonPrimitive?.contentOrNull ?: did,
            type = o["type"]?.jsonPrimitive?.contentOrNull ?: "other",
            on = o["on"]?.jsonPrimitive?.booleanOrNull ?: false,
            value = o["value"]?.jsonPrimitive?.floatOrNull ?: 0f,
            valueLabel = o["valueLabel"]?.jsonPrimitive?.contentOrNull ?: "",
            remote = o["remote"]?.jsonPrimitive?.booleanOrNull ?: false,
            controllable = o["controllable"]?.jsonPrimitive?.booleanOrNull ?: false,
        )
    }

    suspend fun fetchXiaomi(): List<XiaomiDevice> = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(Request.Builder().url(base() + "/api/xiaomi/devices").get().auth().build())
                .execute().use { it.body?.string() }
        }.getOrNull()?.let { body ->
            runCatching {
                json.parseToJsonElement(body).jsonObject["devices"]?.jsonArray
                    ?.mapNotNull { parseXiaomi(it.jsonObject) } ?: emptyList()
            }.getOrNull()
        } ?: emptyList()
    }

    /** 开关(插座走 MIoT,电视走 6095/WoL,后端自动区分)。 */
    suspend fun xiaomiSetPower(did: String, on: Boolean): Int =
        execCode(postJson("/api/xiaomi/$did/prop", """{"prop":"power","value":$on}"""))

    /** 电视/显示器遥控按键(key_up/…/key_power/key_vol_up/…)。 */
    suspend fun xiaomiAction(did: String, key: String): Int =
        execCode(postJson("/api/xiaomi/$did/action", """{"action":"$key"}"""))
}
