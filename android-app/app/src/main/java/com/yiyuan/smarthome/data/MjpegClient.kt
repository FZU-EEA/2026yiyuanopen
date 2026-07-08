package com.yiyuan.smarthome.data

import android.graphics.BitmapFactory
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import okhttp3.OkHttpClient
import okhttp3.Request
import okio.ByteString
import java.util.concurrent.TimeUnit

/**
 * 拉 RK3568 板子的 MJPEG 视频流(multipart/x-mixed-replace),
 * 在流里扫 JPEG 的 SOI(FFD8)/EOI(FFD9)切出每一帧解码成 Bitmap。
 */
class MjpegClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)   // 长连接流,不超时
        .build()
    private val soi = ByteString.of(0xFF.toByte(), 0xD8.toByte())
    private val eoi = ByteString.of(0xFF.toByte(), 0xD9.toByte())

    fun stream(url: String, authHeader: String? = null): Flow<ImageBitmap> = flow {
        val reqB = Request.Builder().url(url).get()
        authHeader?.takeIf { it.isNotBlank() }?.let { reqB.header("Authorization", it) }
        val resp = http.newCall(reqB.build()).execute()
        try {
            if (!resp.isSuccessful) return@flow
            val src = resp.body?.source() ?: return@flow
            while (true) {
                val s = src.indexOf(soi); if (s < 0) break
                src.skip(s)                       // 丢弃 SOI 之前(boundary/头)
                val e = src.indexOf(eoi); if (e < 0) break
                val jpeg = src.readByteArray(e + 2)  // SOI..EOI 一帧
                val bmp = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)
                if (bmp != null) emit(bmp.asImageBitmap())
            }
        } finally {
            resp.close()
        }
    }.flowOn(Dispatchers.IO)
}
