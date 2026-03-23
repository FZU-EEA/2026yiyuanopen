package com.bsd.monitor.ui.components

import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.*
import androidx.compose.ui.text.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.*
import com.bsd.monitor.model.BsdTarget
import com.bsd.monitor.model.Zone
import com.bsd.monitor.ui.theme.*
import kotlin.math.*

// ── Radar geometry constants ──────────────────────────────────────────────────
private const val FOV_HALF_DEG  = 40f   // half-angle of radar fan
private const val MAX_RANGE_M   = 30f   // maximum display range in metres
private val ARC_RANGES          = listOf(5f, 10f, 20f, 30f)

// Zone angle boundaries (degrees from boresight, positive = right)
private const val ZONE_BOUNDARY_DEG = 13f

/**
 * Full radar visualization composable.
 *
 * The coordinate system has the vehicle at the bottom-center of the canvas,
 * with the fan opening upward (toward the top of the screen).
 *
 * Angular convention matches the BSD payload: negative = left, positive = right.
 */
@Composable
fun RadarView(
    targets: List<BsdTarget>,
    modifier: Modifier = Modifier
) {
    val textMeasurer = rememberTextMeasurer()

    // Per-target alpha animations keyed by id
    val alphaMap = remember { mutableStateMapOf<Int, Animatable<Float, AnimationVector1D>>() }

    LaunchedEffect(targets) {
        val activeIds = targets.map { it.id }.toSet()
        // Animate in new targets
        for (t in targets) {
            if (!alphaMap.containsKey(t.id)) {
                alphaMap[t.id] = Animatable(0f)
            }
            alphaMap[t.id]?.animateTo(1f, tween(300))
        }
        // Fade out removed targets
        val toRemove = alphaMap.keys.filter { it !in activeIds }
        for (id in toRemove) {
            alphaMap[id]?.animateTo(0f, tween(400))
            alphaMap.remove(id)
        }
    }

    // Scan line sweep animation (decorative)
    val sweepAngle = remember { Animatable(-FOV_HALF_DEG) }
    LaunchedEffect(Unit) {
        while (true) {
            sweepAngle.animateTo(
                FOV_HALF_DEG,
                animationSpec = tween(2000, easing = LinearEasing)
            )
            sweepAngle.snapTo(-FOV_HALF_DEG)
        }
    }

    Canvas(
        modifier = modifier
            .background(BackgroundDark)
    ) {
        val w = size.width
        val h = size.height

        // Vehicle origin: bottom-center
        val origin = Offset(w / 2f, h - h * 0.06f)
        // Scale: pixels per metre — fill most of the canvas height
        val scale  = (h * 0.88f) / MAX_RANGE_M

        // ── Background gradient ──────────────────────────────────────────────
        drawRect(
            brush = Brush.radialGradient(
                colors = listOf(Color(0xFF0D2040), BackgroundDark),
                center = origin,
                radius = h * 1.2f
            )
        )

        // ── Draw fan zones ────────────────────────────────────────────────────
        drawFanZones(origin, scale, targets)

        // ── Sweep line ────────────────────────────────────────────────────────
        drawSweepLine(origin, scale, sweepAngle.value)

        // ── Distance arcs ────────────────────────────────────────────────────
        drawDistanceArcs(origin, scale, textMeasurer)

        // ── Zone divider lines ────────────────────────────────────────────────
        drawZoneDividers(origin, scale)

        // ── FOV boundary lines ────────────────────────────────────────────────
        drawFovBoundary(origin, scale)

        // ── Vehicle icon ─────────────────────────────────────────────────────
        drawVehicleIcon(origin)

        // ── Zone labels (Chinese) ─────────────────────────────────────────────
        drawZoneLabels(origin, scale, textMeasurer)

        // ── Target dots with labels ───────────────────────────────────────────
        for (target in targets) {
            val alpha = alphaMap[target.id]?.value ?: 1f
            drawTarget(target, origin, scale, alpha, textMeasurer)
        }
    }
}

// ── Fan zone drawing ──────────────────────────────────────────────────────────
private fun DrawScope.drawFanZones(
    origin: Offset,
    scale: Float,
    targets: List<BsdTarget>
) {
    val hasLeft   = targets.any { it.zone == Zone.LEFT }
    val hasCenter = targets.any { it.zone == Zone.CENTER }
    val hasRight  = targets.any { it.zone == Zone.RIGHT }
    val radius    = MAX_RANGE_M * scale

    // Left zone: from -FOV_HALF to -ZONE_BOUNDARY
    val leftColor  = if (hasLeft)  ZoneLeftActive  else ZoneLeftTint
    val rightColor = if (hasRight) ZoneRightActive else ZoneRightTint
    val centerColor= if (hasCenter) ZoneCenterActive else ZoneCenterTint

    drawFanSegment(origin, radius, -FOV_HALF_DEG, -ZONE_BOUNDARY_DEG, leftColor)
    drawFanSegment(origin, radius, -ZONE_BOUNDARY_DEG, ZONE_BOUNDARY_DEG, centerColor)
    drawFanSegment(origin, radius, ZONE_BOUNDARY_DEG,  FOV_HALF_DEG, rightColor)
}

/**
 * Draw a pie/fan segment.
 * startDeg and endDeg are measured from "straight up" (12 o'clock),
 * positive = clockwise (rightward).
 */
private fun DrawScope.drawFanSegment(
    origin: Offset,
    radius: Float,
    startDeg: Float,
    endDeg: Float,
    color: Color
) {
    // Convert radar angle (0 = up, + = right) to canvas arc angle (0 = 3 o'clock, + = CW)
    val arcStart = 270f + startDeg   // 270 = 12 o'clock in canvas coords
    val arcSweep = endDeg - startDeg

    val path = Path().apply {
        moveTo(origin.x, origin.y)
        arcTo(
            rect = androidx.compose.ui.geometry.Rect(
                left   = origin.x - radius,
                top    = origin.y - radius,
                right  = origin.x + radius,
                bottom = origin.y + radius
            ),
            startAngleDegrees = arcStart,
            sweepAngleDegrees = arcSweep,
            forceMoveTo = false
        )
        close()
    }
    drawPath(path, color)
}

// ── Sweep line ────────────────────────────────────────────────────────────────
private fun DrawScope.drawSweepLine(
    origin: Offset,
    scale: Float,
    angleDeg: Float
) {
    val rad    = Math.toRadians(angleDeg.toDouble())
    val length = MAX_RANGE_M * scale
    val tipX   = origin.x + length * sin(rad).toFloat()
    val tipY   = origin.y - length * cos(rad).toFloat()

    drawLine(
        brush = Brush.linearGradient(
            colors = listOf(Color(0x00AAFFCC), Color(0x9900FF7F)),
            start  = origin,
            end    = Offset(tipX, tipY)
        ),
        start       = origin,
        end         = Offset(tipX, tipY),
        strokeWidth = 3f
    )
}

// ── Distance arcs ─────────────────────────────────────────────────────────────
private fun DrawScope.drawDistanceArcs(
    origin: Offset,
    scale: Float,
    textMeasurer: TextMeasurer
) {
    for (rangem in ARC_RANGES) {
        val r     = rangem * scale
        val alpha = if (rangem == MAX_RANGE_M) 0.6f else 0.3f
        val arcStart = 270f - FOV_HALF_DEG
        val arcSweep = FOV_HALF_DEG * 2f

        drawArc(
            color            = CyanPrimary.copy(alpha = alpha),
            startAngle       = arcStart,
            sweepAngle       = arcSweep,
            useCenter        = false,
            topLeft          = Offset(origin.x - r, origin.y - r),
            size             = Size(r * 2, r * 2),
            style            = Stroke(width = if (rangem == MAX_RANGE_M) 2f else 1.5f)
        )

        // Label on the right edge of arc
        val labelRad   = Math.toRadians((FOV_HALF_DEG - 2f).toDouble())
        val labelX     = origin.x + r * sin(labelRad).toFloat() + 4f
        val labelY     = origin.y - r * cos(labelRad).toFloat()
        val labelText  = "${rangem.toInt()}m"
        val measured   = textMeasurer.measure(
            AnnotatedString(labelText),
            style = TextStyle(
                color    = CyanPrimary.copy(alpha = 0.8f),
                fontSize = 9.sp,
                fontWeight = FontWeight.Light
            )
        )
        drawText(measured, topLeft = Offset(labelX, labelY - measured.size.height / 2f))
    }
}

// ── Zone divider lines ────────────────────────────────────────────────────────
private fun DrawScope.drawZoneDividers(origin: Offset, scale: Float) {
    val length = MAX_RANGE_M * scale
    for (deg in listOf(-ZONE_BOUNDARY_DEG, ZONE_BOUNDARY_DEG)) {
        val rad = Math.toRadians(deg.toDouble())
        val ex  = origin.x + length * sin(rad).toFloat()
        val ey  = origin.y - length * cos(rad).toFloat()
        drawLine(
            color       = Color(0xFF334466),
            start       = origin,
            end         = Offset(ex, ey),
            strokeWidth = 1.5f,
            pathEffect  = PathEffect.dashPathEffect(floatArrayOf(8f, 6f))
        )
    }
}

// ── FOV boundary ─────────────────────────────────────────────────────────────
private fun DrawScope.drawFovBoundary(origin: Offset, scale: Float) {
    val length = MAX_RANGE_M * scale
    for (deg in listOf(-FOV_HALF_DEG, FOV_HALF_DEG)) {
        val rad = Math.toRadians(deg.toDouble())
        val ex  = origin.x + length * sin(rad).toFloat()
        val ey  = origin.y - length * cos(rad).toFloat()
        drawLine(
            brush = Brush.linearGradient(
                colors = listOf(CyanPrimary.copy(alpha = 0.8f), Color.Transparent),
                start  = origin,
                end    = Offset(ex, ey)
            ),
            start       = origin,
            end         = Offset(ex, ey),
            strokeWidth = 2f
        )
    }
    // Center boresight dotted line
    drawLine(
        color       = CyanPrimary.copy(alpha = 0.25f),
        start       = origin,
        end         = Offset(origin.x, origin.y - length),
        strokeWidth = 1f,
        pathEffect  = PathEffect.dashPathEffect(floatArrayOf(6f, 8f))
    )
}

// ── Vehicle icon ─────────────────────────────────────────────────────────────
private fun DrawScope.drawVehicleIcon(origin: Offset) {
    val vw = 28f
    val vh = 48f
    val left   = origin.x - vw / 2f
    val top    = origin.y - vh / 2f

    // Body
    drawRoundRect(
        color       = CyanPrimary,
        topLeft     = Offset(left, top),
        size        = Size(vw, vh),
        cornerRadius = androidx.compose.ui.geometry.CornerRadius(5f, 5f),
        style       = Stroke(width = 2.5f)
    )
    // Windshield
    val wsMargin = 4f
    drawRoundRect(
        color       = CyanPrimary.copy(alpha = 0.3f),
        topLeft     = Offset(left + wsMargin, top + 4f),
        size        = Size(vw - wsMargin * 2, vh * 0.35f),
        cornerRadius = androidx.compose.ui.geometry.CornerRadius(3f, 3f)
    )
    // Radar "eye" glow at top
    drawCircle(
        brush  = Brush.radialGradient(
            colors = listOf(CyanPrimary, Color.Transparent),
            center = origin,
            radius = 18f
        ),
        radius = 6f,
        center = Offset(origin.x, origin.y - vh * 0.5f - 4f)
    )
}

// ── Zone labels ───────────────────────────────────────────────────────────────
private fun DrawScope.drawZoneLabels(
    origin: Offset,
    scale: Float,
    textMeasurer: TextMeasurer
) {
    val labelDist = 6f * scale   // 6 m out from vehicle

    data class ZoneLabel(val angleDeg: Float, val text: String, val color: Color)
    val labels = listOf(
        ZoneLabel(-28f, "左盲区", ZoneLeftColor),
        ZoneLabel(  0f, "正后方", ZoneCenterColor),
        ZoneLabel( 28f, "右盲区", ZoneRightColor),
    )

    for (zl in labels) {
        val rad = Math.toRadians(zl.angleDeg.toDouble())
        val cx  = origin.x + labelDist * sin(rad).toFloat()
        val cy  = origin.y - labelDist * cos(rad).toFloat()
        val measured = textMeasurer.measure(
            AnnotatedString(zl.text),
            style = TextStyle(
                color      = zl.color.copy(alpha = 0.9f),
                fontSize   = 10.sp,
                fontWeight = FontWeight.Bold
            )
        )
        drawText(
            measured,
            topLeft = Offset(
                cx - measured.size.width / 2f,
                cy - measured.size.height / 2f
            )
        )
    }
}

// ── Target dot + label ────────────────────────────────────────────────────────
private fun DrawScope.drawTarget(
    target: BsdTarget,
    origin: Offset,
    scale: Float,
    alpha: Float,
    textMeasurer: TextMeasurer
) {
    val rangeClamped = target.range.coerceIn(0, MAX_RANGE_M.toInt())
    val rad  = Math.toRadians(target.angle.toDouble())
    val dist = rangeClamped * scale
    val cx   = origin.x + dist * sin(rad).toFloat()
    val cy   = origin.y - dist * cos(rad).toFloat()

    val dotColor = when (target.threat) {
        2    -> TargetClose
        1    -> TargetMid
        else -> TargetFar
    }

    // Glow halo
    drawCircle(
        brush  = Brush.radialGradient(
            colors = listOf(dotColor.copy(alpha = 0.5f * alpha), Color.Transparent),
            center = Offset(cx, cy),
            radius = 22f
        ),
        radius = 22f,
        center = Offset(cx, cy)
    )
    // Dot
    drawCircle(
        color  = dotColor.copy(alpha = alpha),
        radius = 7f,
        center = Offset(cx, cy)
    )
    // White center
    drawCircle(
        color  = Color.White.copy(alpha = 0.85f * alpha),
        radius = 3f,
        center = Offset(cx, cy)
    )

    // Label: distance + speed
    val label = "${target.range}m  ${"%.0f".format(target.speedKmh)}km/h"
    val measured = textMeasurer.measure(
        AnnotatedString(label),
        style = TextStyle(
            color      = dotColor.copy(alpha = alpha),
            fontSize   = 9.sp,
            fontWeight = FontWeight.SemiBold,
            background = BackgroundDark.copy(alpha = 0.6f)
        )
    )
    drawText(
        measured,
        topLeft = Offset(
            cx + 10f,
            cy - measured.size.height / 2f
        )
    )
}
