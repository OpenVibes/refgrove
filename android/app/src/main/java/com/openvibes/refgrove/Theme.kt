package com.openvibes.refgrove

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

val CardShape = RoundedCornerShape(6.dp)
val ChipShape = RoundedCornerShape(4.dp)

@OptIn(ExperimentalTextApi::class)
val DisplayFont = FontFamily(
    Font(
        R.font.bricolage_grotesque,
        weight = FontWeight.Medium,
        variationSettings = FontVariation.Settings(FontVariation.weight(500)),
    ),
    Font(
        R.font.bricolage_grotesque,
        weight = FontWeight.SemiBold,
        variationSettings = FontVariation.Settings(FontVariation.weight(600)),
    ),
    Font(
        R.font.bricolage_grotesque,
        weight = FontWeight.Bold,
        variationSettings = FontVariation.Settings(FontVariation.weight(700)),
    ),
)

val BodyFont = FontFamily(
    Font(R.font.inter_regular, FontWeight.Normal),
    Font(R.font.inter_medium, FontWeight.Medium),
    Font(R.font.inter_semibold, FontWeight.SemiBold),
    Font(R.font.inter_bold, FontWeight.Bold),
)

val MonoFont = FontFamily(
    Font(R.font.jetbrains_mono_regular, FontWeight.Normal),
    Font(R.font.jetbrains_mono_medium, FontWeight.Medium),
)

val SerifFont = FontFamily(
    Font(R.font.source_serif_4_regular, FontWeight.Normal),
    Font(R.font.source_serif_4_semibold, FontWeight.SemiBold),
    Font(R.font.source_serif_4_bold, FontWeight.Bold),
)

val MapFieldColorsDark: List<Long> = listOf(
    0xFFFF9DB0, 0xFF7FC8F8, 0xFFF2C14E, 0xFF8FD694,
    0xFFC9A6FF, 0xFFFF9F6B, 0xFF5FD6C4, 0xFFE6E08A,
    0xFFF58BD0, 0xFF9DB2FF, 0xFFB9C4A8, 0xFFD9A07C,
)

data class RefgrovePalette(
    val isDark: Boolean,
    val ground: Color,
    val panel: Color,
    val raised: Color,
    val line: Color,
    val text: Color,
    val muted: Color,
    val blossom: Color,
    val onBlossom: Color,
    val blossomDim: Color,
    val leaf: Color,
    val amber: Color,
    val coral: Color,
    val paperBg: Color,
)

val DarkPalette = RefgrovePalette(
    isDark = true,
    ground = Color(0xFF0D110E),
    panel = Color(0xFF141A16),
    raised = Color(0xFF1B231E),
    line = Color(0xFF26302A),
    text = Color(0xFFEEF1EA),
    muted = Color(0xFF93A096),
    blossom = Color(0xFFFF9DB0),
    onBlossom = Color(0xFF0D110E),
    blossomDim = Color(0x2EFF9DB0),
    leaf = Color(0xFF8FD694),
    amber = Color(0xFFF2C14E),
    coral = Color(0xFFFF6B5E),
    paperBg = Color(0xFFF6F5EF),
)

val LightPalette = RefgrovePalette(
    isDark = false,
    ground = Color(0xFFF6F5EF),
    panel = Color(0xFFFFFFFF),
    raised = Color(0xFFECEAE1),
    line = Color(0xFFDAD7CC),
    text = Color(0xFF17201A),
    muted = Color(0xFF5B695F),
    blossom = Color(0xFFB83A57),
    onBlossom = Color(0xFFFFFFFF),
    blossomDim = Color(0x22B83A57),
    leaf = Color(0xFF2E7D47),
    amber = Color(0xFFA67200),
    coral = Color(0xFFC7382B),
    paperBg = Color(0xFFF6F5EF),
)

val LocalPalette = staticCompositionLocalOf { DarkPalette }

private val RefgroveTypography = Typography(
    headlineMedium = TextStyle(
        fontFamily = DisplayFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 26.sp,
        lineHeight = 32.sp,
        letterSpacing = (-0.3).sp,
    ),
    titleLarge = TextStyle(
        fontFamily = DisplayFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 20.sp,
        lineHeight = 26.sp,
        letterSpacing = (-0.2).sp,
    ),
    titleMedium = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 15.sp,
        lineHeight = 21.sp,
    ),
    titleSmall = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 13.sp,
        lineHeight = 18.sp,
    ),
    bodyLarge = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.Normal,
        fontSize = 15.sp,
        lineHeight = 22.sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.Normal,
        fontSize = 13.5.sp,
        lineHeight = 19.sp,
    ),
    bodySmall = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.Normal,
        fontSize = 12.sp,
        lineHeight = 16.sp,
    ),
    labelLarge = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.Medium,
        fontSize = 13.sp,
        lineHeight = 18.sp,
    ),
    labelMedium = TextStyle(
        fontFamily = BodyFont,
        fontWeight = FontWeight.Medium,
        fontSize = 11.5.sp,
        lineHeight = 15.sp,
    ),
    labelSmall = TextStyle(
        fontFamily = MonoFont,
        fontWeight = FontWeight.Normal,
        fontSize = 11.sp,
        lineHeight = 14.sp,
    ),
)

fun parseHexColor(hex: String?, fallback: Color = Color(0xFFFF9DB0)): Color {
    if (hex.isNullOrBlank()) return fallback
    val clean = hex.trim().removePrefix("#")
    return runCatching {
        when (clean.length) {
            6 -> Color(0xFF000000L or clean.toLong(16))
            8 -> Color(clean.toLong(16))
            else -> fallback
        }
    }.getOrDefault(fallback)
}

@Composable
fun RefgroveTheme(
    themeMode: String = "system",
    content: @Composable () -> Unit,
) {
    val isDark = when (themeMode) {
        "dark" -> true
        "light" -> false
        else -> isSystemInDarkTheme()
    }
    val palette = if (isDark) DarkPalette else LightPalette
    val colorScheme = if (isDark) {
        darkColorScheme(
            primary = palette.blossom,
            onPrimary = palette.onBlossom,
            secondary = palette.leaf,
            onSecondary = palette.ground,
            background = palette.ground,
            onBackground = palette.text,
            surface = palette.panel,
            onSurface = palette.text,
            surfaceVariant = palette.raised,
            onSurfaceVariant = palette.muted,
            outline = palette.line,
            error = palette.coral,
            onError = palette.ground,
        )
    } else {
        lightColorScheme(
            primary = palette.blossom,
            onPrimary = palette.onBlossom,
            secondary = palette.leaf,
            onSecondary = Color.White,
            background = palette.ground,
            onBackground = palette.text,
            surface = palette.panel,
            onSurface = palette.text,
            surfaceVariant = palette.raised,
            onSurfaceVariant = palette.muted,
            outline = palette.line,
            error = palette.coral,
            onError = Color.White,
        )
    }

    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window
            if (window != null) {
                val ctrl = WindowCompat.getInsetsController(window, view)
                ctrl.isAppearanceLightStatusBars = !isDark
                ctrl.isAppearanceLightNavigationBars = !isDark
            }
        }
    }

    CompositionLocalProvider(LocalPalette provides palette) {
        MaterialTheme(
            colorScheme = colorScheme,
            typography = RefgroveTypography,
            content = content,
        )
    }
}
