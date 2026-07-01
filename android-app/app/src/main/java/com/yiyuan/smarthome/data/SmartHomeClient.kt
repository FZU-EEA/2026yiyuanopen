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
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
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
    object Connected : WsEvent
    data class Disconnected(val reason: String) : WsEvent
}

/**
 * 连 RK3568 后端。host 形如 "192.168.3.199",port 部署是 8765(代码默认 8000)。
 * token 对应后端 AR_TOKEN,远程访问需要;同局域网直连一般留空即可。
 */
class SmartHomeClient(
    @Volatile var host: String = "192.168.3.199",
    @Volatile var port: Int = 8765,
    @Volatile var token: String = "",
) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)   // WS 长连接不超时
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private fun base() = "http://$host:$port"
    private val jsonMedia = "application/json".toMediaType()

    private fun Request.Builder.auth(): Request.Builder =
        if (token.isNotBlank()) header("Authorization", "Bearer $token") else this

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

    private suspend fun execCode(req: Request): Int = withContext(Dispatchers.IO) {
        runCatching { http.newCall(req).execute().use { it.code } }.getOrDefault(-1)
    }

    // ---------------- 实时(WebSocket) ----------------

    /** 连 /api/ws,返回事件流。断线后由上层(ViewModel)负责重连。 */
    fun connect(): Flow<WsEvent> = callbackFlow {
        val url = buildString {
            append("http://$host:$port/api/ws")
            if (token.isNotBlank()) append("?token=$token")
        }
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
        val ws = http.newWebSocket(Request.Builder().url(url).build(), listener)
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
            else -> null
        }
    }.getOrNull()
}
