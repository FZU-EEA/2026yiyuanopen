package com.yiyuan.smarthome.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// 亮色调,参考 Material 3 + iOS 设计语言:干净浅灰背景、白色卡片、克制的蓝色强调。
private val LightColors = lightColorScheme(
    primary = Color(0xFF0A84FF),            // iOS 系统蓝
    onPrimary = Color.White,
    primaryContainer = Color(0xFFDCEBFF),
    onPrimaryContainer = Color(0xFF003063),
    secondary = Color(0xFF34C759),          // iOS 绿
    onSecondary = Color.White,
    tertiary = Color(0xFF5856D6),
    background = Color(0xFFF2F3F7),          // 分组列表浅灰底
    onBackground = Color(0xFF111114),
    surface = Color(0xFFFFFFFF),            // 卡片白
    onSurface = Color(0xFF111114),
    surfaceVariant = Color(0xFFEDEFF3),
    onSurfaceVariant = Color(0xFF6C6F76),    // 次要文字灰
    outline = Color(0xFFD2D5DB),
    outlineVariant = Color(0xFFE3E6EB),
    error = Color(0xFFFF3B30),
)

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = LightColors, typography = Typography(), content = content)
}
