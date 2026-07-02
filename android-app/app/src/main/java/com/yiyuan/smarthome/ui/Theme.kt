package com.yiyuan.smarthome.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// 亮色设计令牌 —— 参考 Apple Home / Google Home:
// iOS 分组浅灰底 + 平面白卡(无阴影,靠底色衬托) + 系统蓝强调,状态色用 iOS 系统色板。
object Tok {
    val Bg = Color(0xFFF2F3F7)            // 页面底(iOS grouped background)
    val Card = Color(0xFFFFFFFF)          // 卡片/瓷砖
    val CardDim = Color(0xFFF7F8FA)       // 关闭态瓷砖(弱化)
    val Blue = Color(0xFF0A84FF)          // 强调(iOS blue)
    val BlueTint = Color(0xFFDCEBFF)      // 选中容器淡蓝
    val Green = Color(0xFF34C759)
    val GreenBg = Color(0xFFE7F6EC)
    val GreenText = Color(0xFF1E8E3E)
    val Red = Color(0xFFFF3B30)
    val RedBg = Color(0xFFFDEBE9)
    val Orange = Color(0xFFFF9500)
    val OrangeBg = Color(0xFFFDEEE4)
    val OrangeText = Color(0xFFB25E09)
    val Yellow = Color(0xFFFFB300)
    val Purple = Color(0xFF5856D6)
    val Cyan = Color(0xFF32ADE6)
    val Text1 = Color(0xFF111114)         // 主文字
    val Text2 = Color(0xFF8A8D94)         // 次要文字
    val Text3 = Color(0xFFB0B3BA)         // 弱文字
    val IconOffBg = Color(0xFFECEEF2)     // 关闭态图标圆底
    val Divider = Color(0xFFE5E5EA)
    val TileBorder = Color(0xFFE8E8EC)    // 关闭态瓷砖描边
}

private val LightColors = lightColorScheme(
    primary = Tok.Blue,
    onPrimary = Color.White,
    primaryContainer = Tok.BlueTint,
    onPrimaryContainer = Color(0xFF003063),
    secondary = Tok.Green,
    onSecondary = Color.White,
    // 关键: 不设这两个的话 M3 默认紫色会污染 FilterChip/NavigationBar 指示器
    secondaryContainer = Tok.BlueTint,
    onSecondaryContainer = Color(0xFF003063),
    tertiary = Tok.Purple,
    tertiaryContainer = Color(0xFFE4E3FB),
    onTertiaryContainer = Color(0xFF23227A),
    background = Tok.Bg,
    onBackground = Tok.Text1,
    surface = Tok.Card,
    onSurface = Tok.Text1,
    surfaceVariant = Color(0xFFEFEFF3),
    onSurfaceVariant = Tok.Text2,
    outline = Color(0xFFD8D8DC),
    outlineVariant = Tok.Divider,
    error = Tok.Red,
    surfaceContainer = Tok.Card,          // NavigationBar 底 = 白
    surfaceContainerLow = Tok.Card,
    surfaceContainerHigh = Color(0xFFF7F8FA),
    surfaceContainerHighest = Color(0xFFEDEFF3),
)

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = LightColors, typography = Typography(), content = content)
}
