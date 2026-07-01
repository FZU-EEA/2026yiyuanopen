package com.yiyuan.smarthome.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.delay
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * 拉云端 LiDAR 点云检测的原始数据 `/frame.json`(默认 114.66.31.212:8095),
 * app 本地渲染。不取服务器渲染好的 MJPEG。
 */
class LidarClient(
    @Volatile var host: String = "114.66.31.212",
    @Volatile var port: Int = 8095,
) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val http = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(6, TimeUnit.SECONDS)
        .build()

    /** 周期轮询(~5fps),每次解析一帧 LidarFrame。失败则发空帧(STALE)。 */
    fun connect(): Flow<LidarFrame> = flow {
        while (true) {
            val f = runCatching {
                val req = Request.Builder().url("http://$host:$port/frame.json").get().build()
                http.newCall(req).execute().use { resp ->
                    val body = resp.body?.string() ?: "{}"
                    json.decodeFromString<LidarFrame>(body)
                }
            }.getOrNull()
            emit(f ?: LidarFrame(live = false))
            delay(200)
        }
    }.flowOn(Dispatchers.IO)
}
