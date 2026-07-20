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
import kotlinx.serialization.json.intOrNull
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

    // ---- 碰撞短信配置(开关 / 号码 / 内容) ----
    suspend fun fetchSms(): EcSmsConfig? {
        val body = getBody("/sms/config") ?: return null
        return runCatching {
            val o = json.parseToJsonElement(body).jsonObject["config"]?.jsonObject ?: return null
            EcSmsConfig(
                enabled = o["enabled"]?.jsonPrimitive?.booleanOrNull ?: false,
                number = o["number"]?.jsonPrimitive?.contentOrNull ?: "",
                text = o["text"]?.jsonPrimitive?.contentOrNull ?: "检测到碰撞，请求救援！",
            )
        }.getOrNull()
    }

    /** 发一条测试短信(不改配置)。 */
    suspend fun sendSms(number: String, text: String): Int =
        postJson("/sms", buildJsonObject { put("number", number); put("text", text) })

    /**
     * 统一「保存到设备」——和 web 的 saveCrash 完全一致:POST /crash/save 会下发 CFG:CRASH
     * 到设备并持久化。这是唯一真正让碰撞配置(阈值/号码/开关)到达设备的接口。
     */
    suspend fun saveCrash(
        callNumber: String, callEnabled: Boolean, threshold: Double,
        smsNumber: String, smsEnabled: Boolean, smsText: String,
    ): Int = postJson("/crash/save", buildJsonObject {
        put("call_number", callNumber)
        put("call_enabled", callEnabled)
        put("threshold", threshold)
        put("sms_number", smsNumber)
        put("sms_enabled", smsEnabled)
        put("sms_text", smsText)
    })

    /** 测试触发(服务器 force 触发一次拨号/短信,不经设备本地检测)。 */
    suspend fun triggerTest(): Int =
        postJson("/alert/trigger", buildJsonObject { put("g", 99.9) })

    /** 碰撞预警 15s 窗口内取消:下发 CRASH:CANCEL,设备停红灯/不拨号/不发短信。 */
    suspend fun cancelCrash(): Int = postJson("/crash/cancel", buildJsonObject { })

    /** 拉实时遥测里的碰撞预警状态(crash_pending / crash_remain),用于原生取消横幅倒计时。 */
    suspend fun fetchCrashPending(): EcCrashPending? {
        val body = getBody("/data/latest") ?: return null
        return runCatching {
            val o = json.parseToJsonElement(body).jsonObject
            EcCrashPending(
                pending = (o["crash_pending"]?.jsonPrimitive?.intOrNull ?: 0) == 1,
                remain = o["crash_remain"]?.jsonPrimitive?.intOrNull ?: 0,
            )
        }.getOrNull()
    }
}
