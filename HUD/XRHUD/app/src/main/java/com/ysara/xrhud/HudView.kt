package com.ysara.xrhud

import android.content.Context
import android.graphics.*
import android.util.AttributeSet
import android.view.View
import java.text.SimpleDateFormat
import java.util.*

/**
 * XR HUD 自定义绘制视图
 * 逻辑坐标系 800x480，Canvas缩放适配实际屏幕
 *
 * 布局:
 * ┌──────────────────────────────────────────┐
 * │▌[时间]                        [目的地]  ▐│
 * │▌[❤心率]                      [剩余时间] ▐│
 * │▌                              [剩余距离] ▐│
 * │▌ [转向距离+方向文字]           [当前位置]▐│
 * │▌                                         ▐│
 * │▌                                         ▐│
 * └──────────────────────────────────────────┘
 *  左侧黄色光条=左转向灯   右侧黄色光条=右转向灯
 */
class HudView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    companion object {
        const val DW = 800f
        const val DH = 480f
    }

    var hudData: HudData = HudData()
        set(value) {
            field = value
            invalidate()
        }

    // ---- 字体 ----
    private val boldFont   = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    private val normalFont = Typeface.create(Typeface.SANS_SERIF, Typeface.NORMAL)

    // ---- 静态画笔 ----
    private val bgPaint = Paint().apply { color = Color.BLACK }

    private val timePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 44f
        typeface = boldFont
        letterSpacing = 0.05f
    }

    private val hrValuePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 54f
        typeface = boldFont
    }

    private val hrUnitPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(210, 230, 230, 230)
        textSize = 30f
        typeface = normalFont
    }

    private val speedPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#00FF88")
        textSize = 36f
        typeface = boldFont
    }

    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#888888")
        textSize = 24f
        typeface = normalFont
    }

    private val valuePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 34f
        typeface = boldFont
    }

    private val turnDistPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#00CCFF")
        textSize = 36f
        typeface = boldFont
        textAlign = Paint.Align.LEFT
    }

    private val timeFormat = SimpleDateFormat("HH:mm", Locale.getDefault())
    private val path = Path()

    // ---- 动画状态 ----
    private var animTime = 0f
    private var lastFrameTime = 0L

    // 是否使用摄像头背景模式
    var cameraMode: Boolean = true

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        lastFrameTime = System.currentTimeMillis()
        val frameRunnable = object : Runnable {
            override fun run() {
                val now = System.currentTimeMillis()
                animTime += (now - lastFrameTime) / 1000f
                lastFrameTime = now
                invalidate()
                postDelayed(this, 33)
            }
        }
        post(frameRunnable)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (!cameraMode) {
            canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), bgPaint)
        }

        canvas.save()
        canvas.scale(width / DW, height / DH)

        // 左右侧转向灯光条（最底层，不遮挡文字）
        drawSideSignalBar(canvas, isLeft = true,  active = hudData.leftSignal)
        drawSideSignalBar(canvas, isLeft = false, active = hudData.rightSignal)

        drawTimeAndHeart(canvas)
        drawRightInfo(canvas)
        drawTurnInfo(canvas)

        canvas.restore()
    }

    // =====================================================================
    // 左右侧转向灯光条
    // =====================================================================

    /**
     * 侧边转向灯光条
     *
     * 视觉设计：
     *   - 左/右屏幕边缘向内的黄色渐变条
     *   - 未激活时保持弱可见，激活时增强并带扫光
     */
    private fun drawSideSignalBar(canvas: Canvas, isLeft: Boolean, active: Boolean) {
        val glowW = 120f
        val left = if (isLeft) 0f else DW - glowW
        val right = if (isLeft) glowW else DW
        val pulse = if (active) {
            (0.78f + 0.22f * ((Math.sin(animTime * 8.2) + 1.0) * 0.5).toFloat())
        } else {
            0.26f
        }
        val edgeAlpha = (220 * pulse).toInt().coerceIn(0, 255)
        val midAlpha = (110 * pulse).toInt().coerceIn(0, 255)
        val innerAlpha = (25 * pulse).toInt().coerceIn(0, 255)

        val colors = if (isLeft) {
            intArrayOf(
                Color.argb(edgeAlpha, 255, 220, 80),
                Color.argb(midAlpha, 255, 205, 25),
                Color.argb(innerAlpha, 255, 190, 0),
                Color.argb(0, 255, 180, 0)
            )
        } else {
            intArrayOf(
                Color.argb(0, 255, 180, 0),
                Color.argb(innerAlpha, 255, 190, 0),
                Color.argb(midAlpha, 255, 205, 25),
                Color.argb(edgeAlpha, 255, 220, 80)
            )
        }

        val barPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            shader = LinearGradient(
                left, 0f, right, 0f,
                colors,
                floatArrayOf(0f, 0.18f, 0.45f, 1f),
                Shader.TileMode.CLAMP
            )
        }
        canvas.drawRect(left, 0f, right, DH, barPaint)

        if (active) {
            val scanH = DH * 0.30f
            val period = 1.3f
            val progress = (animTime % period) / period
            val centerY = -scanH * 0.5f + (DH + scanH) * progress
            val scanTop = centerY - scanH * 0.5f
            val scanBottom = centerY + scanH * 0.5f
            val scanAlpha = (185 * pulse).toInt().coerceIn(0, 255)

            val scanPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                shader = LinearGradient(
                    0f, scanTop, 0f, scanBottom,
                    intArrayOf(
                        Color.argb(0, 255, 255, 210),
                        Color.argb(scanAlpha, 255, 245, 190),
                        Color.argb(0, 255, 255, 210)
                    ),
                    floatArrayOf(0f, 0.5f, 1f),
                    Shader.TileMode.CLAMP
                )
            }
            canvas.drawRect(left, scanTop.coerceAtLeast(0f), right, scanBottom.coerceAtMost(DH), scanPaint)
        }
    }

    // =====================================================================
    // 顶部：左上心率 + 顶部居中时间
    // =====================================================================

    private fun drawTimeAndHeart(canvas: Canvas) {
        // 左上：心率图标 + 数值
        val hrText = if (hudData.heartRate > 0) "${hudData.heartRate}" else "---"
        val hrY = 64f
        val hrX = 88f
        drawHeartIcon(canvas, 44f, hrY - 24f, 16f)
        canvas.drawText(hrText, hrX, hrY, hrValuePaint)
        canvas.drawText("次/分", hrX + hrValuePaint.measureText(hrText) + 10f, hrY, hrUnitPaint)

        // 顶部居中：时间
        timePaint.textAlign = Paint.Align.CENTER
        canvas.drawText(timeFormat.format(Date()), DW * 0.5f, 62f, timePaint)
        timePaint.textAlign = Paint.Align.LEFT

        // 速度
        val spdText = if (hudData.speed > 0) "${hudData.speed} km/h" else "0 km/h"
        canvas.drawText(spdText, 44f, 142f, speedPaint)
    }

    /**
     * 重绘心率图标 —— 双层心形（外层描边发光 + 内层填充）
     *
     * 心跳动画：正弦缩放，峰值对应心跳瞬间有短暂亮度增强
     */
    private fun drawHeartIcon(canvas: Canvas, x: Float, y: Float, size: Float) {
        // 心跳节律：以4Hz模拟心跳，快速上升、缓慢下降
        val t = animTime * 4f % (2 * Math.PI.toFloat())
        val beat = if (t < Math.PI.toFloat()) {
            // 上升半周期：快速膨胀
            1f + 0.14f * Math.sin(t.toDouble()).toFloat()
        } else {
            // 下降半周期：缓慢收缩
            1f + 0.14f * Math.sin(t.toDouble()).toFloat().coerceAtLeast(0f)
        }
        val alpha = (200 + 55 * Math.sin(t.toDouble()).toFloat().coerceAtLeast(0f)).toInt()

        canvas.save()
        // 以心形中心为基准缩放
        canvas.translate(x + size, y + size * 0.9f)
        canvas.scale(beat, beat)

        // 心形路径（标准贝塞尔心形）
        val hp = Path()
        hp.moveTo(0f, size * 0.35f)
        hp.cubicTo(-size * 0.1f,  size * 0.1f,  -size * 0.6f, -size * 0.5f, 0f, -size * 0.5f)
        hp.cubicTo( size * 0.6f, -size * 0.5f,   size * 0.1f,  size * 0.1f,  0f,  size * 0.35f)

        // 外层：发光描边
        canvas.drawPath(hp, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 4.5f
            color = Color.argb(alpha, 255, 60, 80)
            maskFilter = BlurMaskFilter(8f, BlurMaskFilter.Blur.NORMAL)
        })

        // 内层：渐变填充（顶部亮粉 → 底部深红）
        canvas.drawPath(hp, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            shader = LinearGradient(
                0f, -size * 0.5f, 0f, size * 0.35f,
                Color.argb(alpha, 255, 100, 120),
                Color.argb(alpha, 200, 20,  50),
                Shader.TileMode.CLAMP
            )
        })

        // 高光点（左上角小白圆，营造立体感）
        canvas.drawCircle(-size * 0.22f, -size * 0.28f, size * 0.1f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = Color.argb((alpha * 0.55f).toInt(), 255, 255, 255)
        })

        canvas.restore()
    }

    // =====================================================================
    // 右侧：导航信息块
    // =====================================================================

    private fun drawRightInfo(canvas: Canvas) {
        val x = DW - 250f
        var y = 38f
        val gap = 8f

        drawInfoBlock(canvas, x, y, "目的地",  hudData.destination)
        y += 80f + gap
        drawInfoBlock(canvas, x, y, "剩余时间", hudData.remainingTime)
        y += 80f + gap
        drawInfoBlock(canvas, x, y, "剩余距离", hudData.remainingDistance)
        y += 80f + gap
        drawInfoBlock(canvas, x, y, "当前位置", hudData.currentLocation)
    }

    private fun drawInfoBlock(canvas: Canvas, x: Float, y: Float, label: String, value: String) {
        labelPaint.textAlign = Paint.Align.LEFT
        valuePaint.textAlign = Paint.Align.LEFT
        canvas.drawText(label, x, y,         labelPaint)
        canvas.drawText(value, x, y + 36f,   valuePaint)
    }

    // =====================================================================
    // 左侧中部：转向距离文字（已移除箭头图标）
    // =====================================================================

    private fun drawTurnInfo(canvas: Canvas) {
        val x  = 44f
        val y  = 210f

        val dirLabel = when (hudData.nextTurnDirection) {
            TurnDirection.LEFT        -> "左转"
            TurnDirection.RIGHT       -> "右转"
            TurnDirection.STRAIGHT    -> "直行"
            TurnDirection.U_TURN      -> "掉头"
            TurnDirection.SLIGHT_LEFT -> "稍向左"
            TurnDirection.SLIGHT_RIGHT-> "稍向右"
            TurnDirection.NONE        -> ""
        }

        if (dirLabel.isNotEmpty()) {
            // 方向标签（青色小号）
            canvas.drawText(dirLabel, x, y, labelPaint.also {
                it.color = Color.parseColor("#00CCFF")
                it.textSize = 28f
            })
            // 距离数值（白色大号）
            canvas.drawText(hudData.nextTurnDistance, x, y + 46f, turnDistPaint)
            // 恢复 labelPaint 颜色
            labelPaint.color = Color.parseColor("#888888")
            labelPaint.textSize = 24f
        }
    }
}
