package com.yiyuan.smarthome.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/**
 * 直连云端 EC200U 服务(uniknect_upload, 默认 114.66.31.212:5000)——TTS、紧急呼叫、
 * 碰撞报警配置、设备号码/阈值、GPS 轨迹地图。和 [LidarClient] 一样是独立于板子后端的
 * 云直连(App 只要有网就能到公网 IP)。这些接口是设备端(EC200U)直接对接的权威源。
 */
class EcCloudClient(
    @Volatile var host: String = "114.66.31.212",
    @Volatile var port: Int = 5000,
) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .build()

    fun base() = "http://$host:$port"

    /** 地图页(现成的 Leaflet + 高德中文瓦片 + 实时位置 + 历史轨迹 + 跟随),供 App WebView 嵌入。 */
    fun mapUrl() = "${base()}/map"

    private suspend fun postJson(path: String, body: JsonObject): Int = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url(base() + path)
                .post(body.toString().toRequestBody(jsonMedia)).build()
            http.newCall(req).execute().use { it.code }
        }.getOrDefault(-1)
    }

    private suspend fun getBody(path: String): String? = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url(base() + path).get().build()
            http.newCall(req).execute().use { it.body?.string() }
        }.getOrNull()
    }

    // ---- TTS(文字转语音,下发到设备喇叭) ----
    suspend fun tts(text: String): Int = postJson("/tts", buildJsonObject { put("text", text) })

    // ---- 设备配置(常用电话 / 紧急电话 / 阈值) ----
    suspend fun fetchConfig(): EcConfig? {
        val body = getBody("/device/config") ?: return null
        return runCatching {
            val cfg = json.parseToJsonElement(body).jsonObject["config"]?.jsonObject ?: return null
            EcConfig(
                phoneNumber = cfg["phone_number"]?.jsonPrimitive?.contentOrNull ?: "",
                emergencyPhone = cfg["emergency_phone"]?.jsonPrimitive?.contentOrNull ?: "",
                threshold = cfg["threshold"]?.jsonPrimitive?.doubleOrNull ?: 25.0,
            )
        }.getOrNull()
    }

    suspend fun setPhone(number: String): Int =
        postJson("/device/config", buildJsonObject { put("phone_number", number) })
    suspend fun setEmergency(number: String): Int =
        postJson("/device/config", buildJsonObject { put("emergency_phone", number) })
    suspend fun setThreshold(value: Double): Int =
        postJson("/device/config", buildJsonObject { put("threshold", value) })

    // ---- 碰撞报警配置(开关 / 阈值 / 号码) ----
    suspend fun fetchAlert(): EcAlertConfig? {
        val body = getBody("/alert/config") ?: return null
        return runCatching {
            val o = json.parseToJsonElement(body).jsonObject
            EcAlertConfig(
                enabled = o["enabled"]?.jsonPrimitive?.booleanOrNull ?: false,
                threshold = o["threshold"]?.jsonPrimitive?.doubleOrNull ?: 25.0,
                number = o["number"]?.jsonPrimitive?.contentOrNull ?: "",
            )
        }.getOrNull()
    }

    suspend fun setAlertEnabled(on: Boolean): Int =
        postJson("/alert/config", buildJsonObject { put("enabled", on) })
    suspend fun setAlertThreshold(value: Double): Int =
        postJson("/alert/config", buildJsonObject { put("threshold", value) })

    // ---- 紧急呼叫 ----
    suspend fun call(number: String): Int = postJson("/call", buildJsonObject { put("number", number) })
    suspend fun hangup(): Int = postJson("/hangup", buildJsonObject { })
}
