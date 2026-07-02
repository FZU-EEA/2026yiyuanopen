package com.yiyuan.smarthome.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.dp
import dev.chrisbanes.haze.HazeState
import dev.chrisbanes.haze.HazeStyle
import dev.chrisbanes.haze.hazeEffect
import dev.chrisbanes.haze.materials.ExperimentalHazeMaterialsApi
import dev.chrisbanes.haze.materials.HazeMaterials

/**
 * 液态玻璃组件库(参考 iOS 26 Liquid Glass):
 * 真背景模糊(haze/RenderEffect, Android12+) + 高光渐变描边 + 彩色环境底。
 * 根部把 HazeState 放进 LocalHazeState,环境背景打 hazeSource,所有 GlassSurface 自动取用。
 */
val LocalHazeState = staticCompositionLocalOf<HazeState?> { null }

enum class GlassLevel { Bright, Dim, Dark }

@OptIn(ExperimentalHazeMaterialsApi::class)
@Composable
private fun glassStyle(level: GlassLevel): HazeStyle = when (level) {
    GlassLevel.Bright -> HazeMaterials.thin(Color.White)
    GlassLevel.Dim -> HazeMaterials.ultraThin(Color.White)
    GlassLevel.Dark -> HazeMaterials.thin(Color(0xFF10151B))
}

/** 玻璃面板:模糊背板 + 边缘高光。content 单一子元素会被撑满(等价 Surface)。 */
@Composable
fun GlassSurface(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(20.dp),
    level: GlassLevel = GlassLevel.Bright,
    onClick: (() -> Unit)? = null,
    content: @Composable BoxScope.() -> Unit,
) {
    val haze = LocalHazeState.current
    val style = glassStyle(level)
    // 边缘高光(specular): 左上亮 → 中段淡 → 右下微亮,模拟玻璃折射
    val borderBrush = if (level == GlassLevel.Dark)
        Brush.linearGradient(listOf(Color.White.copy(alpha = 0.22f), Color.White.copy(alpha = 0.05f), Color.White.copy(alpha = 0.12f)))
    else
        Brush.linearGradient(listOf(Color.White.copy(alpha = 0.80f), Color.White.copy(alpha = 0.18f), Color.White.copy(alpha = 0.50f)))

    // iOS 式按压反馈: 快速下沉 + 弹簧回弹带轻微过冲(玻璃上不用安卓涟漪)
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val active = pressed && onClick != null
    val scale by animateFloatAsState(
        targetValue = if (active) 0.955f else 1f,
        animationSpec = spring(dampingRatio = 0.48f, stiffness = 640f),
        label = "glassPress")
    // 按压叠加的极淡触感层(亮面压暗、暗面提亮),让"按下去"看得见
    val press by animateFloatAsState(
        targetValue = if (active) 1f else 0f,
        animationSpec = spring(dampingRatio = 0.9f, stiffness = 900f),
        label = "glassPressScrim")

    var m = modifier
    if (onClick != null) m = m.graphicsLayer { scaleX = scale; scaleY = scale }
    m = m.clip(shape)
    m = if (haze != null) m.hazeEffect(haze, style)
    else m.background(   // 无 haze(理论不发生)/低版本兜底: 半透明
        when (level) {
            GlassLevel.Bright -> Color.White.copy(alpha = 0.72f)
            GlassLevel.Dim -> Color.White.copy(alpha = 0.45f)
            GlassLevel.Dark -> Color(0xE610151B)
        })
    m = m.border(1.dp, borderBrush, shape)
    if (onClick != null) m = m.clickable(interactionSource = interaction, indication = null, onClick = onClick)
    Box(m, propagateMinConstraints = true) {
        content()
        if (onClick != null && press > 0.001f) {
            val scrim = if (level == GlassLevel.Dark) Color.White.copy(alpha = 0.06f * press)
            else Color.Black.copy(alpha = 0.05f * press)
            Box(Modifier.matchParentSize().clip(shape).background(scrim))
        }
    }
}

/** 非玻璃可点元素的按压缩放(导航项/头像等),替代涟漪。 */
@Composable
fun pressScale(shape: Shape, onClick: () -> Unit): Modifier {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.90f else 1f,
        animationSpec = spring(dampingRatio = 0.55f, stiffness = 900f),
        label = "press")
    return Modifier
        .graphicsLayer { scaleX = scale; scaleY = scale }
        .clip(shape)
        .clickable(interactionSource = interaction, indication = null, onClick = onClick)
}

/** 彩色环境底:玻璃需要有颜色可折射。大半径柔和径向渐变色斑,静态零开销。 */
@Composable
fun AmbientBackground(modifier: Modifier = Modifier) {
    Canvas(modifier) {
        drawRect(Brush.verticalGradient(listOf(Color(0xFFEFF3FB), Color(0xFFECEFF7))))
        fun blob(fx: Float, fy: Float, fr: Float, c: Color) {
            val center = Offset(size.width * fx, size.height * fy)
            val r = size.width * fr
            drawCircle(Brush.radialGradient(listOf(c, c.copy(alpha = 0f)),
                center = center, radius = r), radius = r, center = center)
        }
        blob(0.12f, 0.08f, 0.78f, Color(0x8C9CC7FF))   // 蓝
        blob(0.95f, 0.26f, 0.68f, Color(0x80C9B8FF))   // 紫
        blob(0.28f, 0.92f, 0.85f, Color(0x7FA8E6D2))   // 青
        blob(0.88f, 0.74f, 0.52f, Color(0x59FFC9D9))   // 粉
    }
}
