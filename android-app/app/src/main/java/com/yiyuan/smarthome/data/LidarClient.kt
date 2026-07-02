package com.yiyuan.smarthome.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.delay
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit

/**
 * 拉云端 LiDAR 的 **原始字节流** `/frame.bin`(默认 114.66.31.212:8095),在客户端自解码。
 *
 * 二进制封包(大端长度):`[u32 metalen][meta json][u32 rawlen][zlib 原始 velodyne]`
 *   meta json = { fid, live, age, srcfps, obj:[...] }
 *   raw       = 板子抓到的原始 VLP-16 数据包经 zlib 压缩,由 [VelodyneDecoder] 解算成点云。
 * 不取服务器渲染好的图像,点云解算全在本地完成。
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

    /** 周期轮询(~5fps),每次取一帧原始字节 → 本地解码为点云。失败发空帧(STALE)。 */
    fun connect(): Flow<LidarFrame> = flow {
        while (true) {
            val f = runCatching {
                val req = Request.Builder().url("http://$host:$port/frame.bin").get().build()
                http.newCall(req).execute().use { resp -> parse(resp.body?.bytes() ?: ByteArray(0)) }
            }.getOrNull()
            emit(f ?: LidarFrame(live = false))
            delay(200)
        }
    }.flowOn(Dispatchers.IO)

    private fun parse(d: ByteArray): LidarFrame {
        if (d.size < 8) return LidarFrame(live = false)
        val bb = ByteBuffer.wrap(d).order(ByteOrder.BIG_ENDIAN)
        val metaLen = bb.getInt(0)
        if (metaLen < 0 || 8 + metaLen > d.size) return LidarFrame(live = false)
        val meta = runCatching {
            json.decodeFromString<LidarMeta>(String(d, 4, metaLen, Charsets.UTF_8))
        }.getOrElse { return LidarFrame(live = false) }
        val rawLen = bb.getInt(4 + metaLen)
        val rawStart = 8 + metaLen
        val cloud = if (rawLen > 0 && rawStart + rawLen <= d.size)
            VelodyneDecoder.decode(d.copyOfRange(rawStart, rawStart + rawLen)) else FloatArray(0)
        return LidarFrame(
            fid = meta.fid, live = meta.live, age = meta.age, srcfps = meta.srcfps,
            npts = cloud.size / 3, obj = meta.obj, cloud = cloud,
        )
    }
}
