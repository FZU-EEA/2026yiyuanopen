package com.yiyuan.smarthome.data

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.Inflater
import kotlin.math.cos
import kotlin.math.sin

/**
 * VLP-16 原始数据包本地解码器 —— 与云端 cloud_server.py 的 decode_blob 一比一等价。
 *
 * 云端只负责把板子抓到的原始 Velodyne 数据包(未解码)zlib 压缩后经 /frame.bin 下发,
 * 真正的点云解算放在客户端这里做,做到"直接拿原始数据、本地解码"。
 *
 * 每个数据包固定 1206 字节:
 *   12 个 block,每 block = flag(u16) + 方位角(u16,单位 0.01°) + 32 通道×(距离 u16 + 反射率 u8)
 *   末尾 timestamp(u4) + factory(u2)
 * 32 通道 = 2 个发射序列 × 16 线;第二序列方位角在相邻 block 之间线性插值。
 * 包内为小端;方位/距离转成 x(右) y(前) z(上) 三维坐标(米)。
 */
object VelodyneDecoder {
    // 16 线垂直仰角(度),按通道顺序
    private val OMEGA_DEG =
        doubleArrayOf(-15.0, 1.0, -13.0, 3.0, -11.0, 5.0, -9.0, 7.0, -7.0, 9.0, -5.0, 11.0, -3.0, 13.0, -1.0, 15.0)
    private val COSW = DoubleArray(16) { cos(Math.toRadians(OMEGA_DEG[it])) }
    private val SINW = DoubleArray(16) { sin(Math.toRadians(OMEGA_DEG[it])) }
    private const val PKT = 1206
    private const val BLOCK = 100        // flag2 + az2 + 32*3

    private val inflaterTL = ThreadLocal.withInitial { Inflater() }

    /** zlib 解压 → 原始数据包字节。失败返回空。 */
    fun inflate(zlibBlob: ByteArray): ByteArray {
        if (zlibBlob.isEmpty()) return ByteArray(0)
        val inf = inflaterTL.get()!!
        inf.reset(); inf.setInput(zlibBlob)
        val out = ByteArrayOutputStream(zlibBlob.size * 4)
        val buf = ByteArray(64 * 1024)
        return try {
            while (!inf.finished()) {
                val k = inf.inflate(buf)
                if (k == 0 && (inf.needsInput() || inf.needsDictionary())) break
                if (k > 0) out.write(buf, 0, k)
            }
            out.toByteArray()
        } catch (_: Throwable) { ByteArray(0) }
    }

    /**
     * 解压 + 解算,返回 xyz 三元组的 FloatArray(长度 = 点数 × 3)。
     * 坐标系:x 右、y 前、z 上(米);距离 ≤ 0.5m 的点丢弃(与云端一致)。
     */
    fun decode(zlibBlob: ByteArray): FloatArray {
        val blob = inflate(zlibBlob)
        val n = blob.size / PKT
        if (n == 0) return FloatArray(0)
        val bb = ByteBuffer.wrap(blob).order(ByteOrder.LITTLE_ENDIAN)
        val out = FloatArray(n * 384 * 3)     // 每包最多 12*32=384 点
        var w = 0
        val az = DoubleArray(12)
        val daz = DoubleArray(12)
        for (p in 0 until n) {
            val base = p * PKT
            for (b in 0 until 12) az[b] = (bb.getShort(base + b * BLOCK + 2).toInt() and 0xFFFF) / 100.0
            for (b in 0 until 11) daz[b] = ((az[b + 1] - az[b]) % 360.0 + 360.0) % 360.0
            daz[11] = daz[10]
            for (b in 0 until 12) {
                val az0 = az[b]
                val az1 = (az[b] + daz[b] / 2.0) % 360.0
                val r0 = Math.toRadians(az0); val r1 = Math.toRadians(az1)
                val sin0 = sin(r0); val cos0 = cos(r0); val sin1 = sin(r1); val cos1 = cos(r1)
                val chanBase = base + b * BLOCK + 4
                for (c in 0 until 32) {
                    val distRaw = bb.getShort(chanBase + c * 3).toInt() and 0xFFFF
                    val d = distRaw * 0.002
                    if (d > 0.5) {
                        val laser = c and 15               // 通道 % 16
                        val dcw = d * COSW[laser]
                        if (c < 16) {                       // 第一发射序列
                            out[w] = (dcw * sin0).toFloat(); out[w + 1] = (dcw * cos0).toFloat()
                        } else {                            // 第二发射序列(插值方位角)
                            out[w] = (dcw * sin1).toFloat(); out[w + 1] = (dcw * cos1).toFloat()
                        }
                        out[w + 2] = (d * SINW[laser]).toFloat()
                        w += 3
                    }
                }
            }
        }
        return if (w == out.size) out else out.copyOf(w)
    }
}
