package com.bsd.monitor.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalContext

private val CustomDarkColorScheme = darkColorScheme(
    primary          = CyanPrimary,
    onPrimary        = OnPrimary,
    primaryContainer = CyanVariant,
    background       = BackgroundDark,
    onBackground     = OnBackground,
    surface          = SurfaceDark,
    onSurface        = OnSurface,
    surfaceVariant   = SurfaceVariant,
    error            = ErrorRed,
    onError          = OnBackground,
)

@Composable
fun BsdTheme(
    darkTheme: Boolean = true,               // always dark for helmet HUD feel
    dynamicColor: Boolean = true,
    content: @Composable () -> Unit
) {
    val colorScheme = when {
        dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            val context = LocalContext.current
            if (darkTheme) dynamicDarkColorScheme(context)
            else           dynamicLightColorScheme(context)
        }
        else -> CustomDarkColorScheme
    }

    MaterialTheme(
        colorScheme = colorScheme,
        typography  = Typography(),
        content     = content
    )
}
