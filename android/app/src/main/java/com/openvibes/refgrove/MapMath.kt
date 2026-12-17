package com.openvibes.refgrove

import kotlin.math.*

enum class MapColorMode(val label: String) {
    FIELD("Field"),
    TOPIC("Topic"),
    YEAR("Year"),
    STATUS("Status"),
}

data class Camera2D(
    val panX: Float = 0f,
    val panY: Float = 0f,
    val zoom: Float = 1f,
) {
    companion object {
        const val MIN_ZOOM = 0.65f
        const val MAX_ZOOM = 14f
    }

    fun zoomAround(factor: Float, focalX: Float, focalY: Float, width: Float, height: Float): Camera2D {
        val nextZoom = (zoom * factor).coerceIn(MIN_ZOOM, MAX_ZOOM)
        if (nextZoom == zoom) return this
        val ratio = nextZoom / zoom
        val cx = width / 2f
        val cy = height / 2f
        val nextPanX = (focalX - cx) - ((focalX - cx) - panX) * ratio
        val nextPanY = (focalY - cy) - ((focalY - cy) - panY) * ratio
        return Camera2D(nextPanX, nextPanY, nextZoom).clamped(width, height)
    }

    fun panBy(dx: Float, dy: Float, width: Float, height: Float): Camera2D =
        Camera2D(panX + dx, panY + dy, zoom).clamped(width, height)

    fun clamped(width: Float, height: Float): Camera2D {
        val maxPanX = width * zoom * 0.85f
        val maxPanY = height * zoom * 0.85f
        return copy(
            panX = panX.coerceIn(-maxPanX, maxPanX),
            panY = panY.coerceIn(-maxPanY, maxPanY),
        )
    }

    fun focusOn(wx: Float, wy: Float, targetZoom: Float, width: Float, height: Float): Camera2D {
        val z = targetZoom.coerceIn(MIN_ZOOM, MAX_ZOOM)
        val scale = baseScale(width, height) * z
        return Camera2D(
            panX = -wx * scale,
            panY = wy * scale,
            zoom = z,
        ).clamped(width, height)
    }
}

data class Camera3D(
    val yaw: Float = 0.45f,
    val pitch: Float = 0.25f,
    val zoom: Float = 1f,
) {
    fun rotateBy(dxPx: Float, dyPx: Float): Camera3D = copy(
        yaw = yaw + dxPx * 0.0065f,
        pitch = (pitch + dyPx * 0.0065f).coerceIn(-1.45f, 1.45f),
    )

    fun zoomBy(factor: Float): Camera3D = copy(
        zoom = (zoom * factor).coerceIn(0.6f, 6f),
    )
}

data class ScreenPt(
    val x: Float,
    val y: Float,
    val depth: Float = 0f,
    val depthScale: Float = 1f,
)

data class LabelCandidate(
    val id: String,
    val text: String,
    val x: Float,
    val y: Float,
    val priority: Float,
    val widthPx: Float,
    val heightPx: Float,
    val colorArgb: Long,
    val isField: Boolean = false,
)

data class PlacedLabel(
    val id: String,
    val text: String,
    val x: Float,
    val y: Float,
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float,
    val colorArgb: Long,
    val isField: Boolean,
)

enum class LabelTier { FIELD, TOPIC, TITLE }

object MapMath {
    /** Base pixel scale so [-1, 1] fits comfortably inside viewport with padding. */
    fun baseScale(width: Float, height: Float): Float =
        min(width, height).coerceAtLeast(1f) * 0.43f

    /** Project world (wx, wy) in [-1, 1]^2 (y grows upwards) into screen px. */
    fun project2D(wx: Float, wy: Float, cam: Camera2D, width: Float, height: Float): ScreenPt {
        val scale = baseScale(width, height) * cam.zoom
        val sx = width / 2f + cam.panX + wx * scale
        val sy = height / 2f + cam.panY - wy * scale
        return ScreenPt(sx, sy, depth = 0f, depthScale = 1f)
    }

    /** Project world (wx, wy, wz) in [-1, 1]^3 with perspective rotation into screen px. */
    fun project3D(wx: Float, wy: Float, wz: Float, cam: Camera3D, width: Float, height: Float): ScreenPt {
        val cy = cos(cam.yaw)
        val sy = sin(cam.yaw)
        val cp = cos(cam.pitch)
        val sp = sin(cam.pitch)

        // Rotate around Y (yaw)
        val x1 = wx * cy + wz * sy
        val z1 = -wx * sy + wz * cy
        // Rotate around X (pitch)
        val y2 = wy * cp - z1 * sp
        val z2 = wy * sp + z1 * cp

        val persp = 3.2f / (3.2f - z2).coerceAtLeast(0.6f)
        val scale = baseScale(width, height) * cam.zoom * persp
        val sx = width / 2f + x1 * scale
        val syPx = height / 2f - y2 * scale
        return ScreenPt(sx, syPx, depth = z2, depthScale = persp)
    }

    /** Interpolate a point's 2D position during a map regroup glide. */
    fun lerp(a: Float, b: Float, t: Float): Float = a + (b - a) * t.coerceIn(0f, 1f)

    /** Dot radius in px scaled by citation count and camera zoom. */
    fun dotRadiusPx(citedBy: Int, zoom: Float, density: Float, depthScale: Float = 1f): Float {
        val base = (4.2f + 1.9f * ln(1f + citedBy.coerceAtLeast(0).toFloat())) * density
        val zoomFactor = (0.85f + 0.15f * sqrt(zoom.coerceAtLeast(0.5f))).coerceIn(0.8f, 1.85f)
        return (base * zoomFactor * depthScale).coerceIn(3f * density, 18f * density)
    }

    /** Which label tier should show at this zoom level. */
    fun labelTier(zoom: Float, is3D: Boolean): LabelTier = when {
        is3D -> if (zoom >= 2.2f) LabelTier.TOPIC else LabelTier.FIELD
        zoom < 1.85f -> LabelTier.FIELD
        zoom < 4.2f -> LabelTier.TOPIC
        else -> LabelTier.TITLE
    }

    /** Greedy non-overlapping AABB placement sorted by descending priority. */
    fun placeNonOverlappingLabels(
        candidates: List<LabelCandidate>,
        viewportWidth: Float,
        viewportHeight: Float,
        paddingPx: Float = 6f,
        maxLabels: Int = 28,
    ): List<PlacedLabel> {
        if (candidates.isEmpty() || viewportWidth <= 0f || viewportHeight <= 0f) return emptyList()
        val sorted = candidates.sortedByDescending { it.priority }
        val placed = ArrayList<PlacedLabel>(min(sorted.size, maxLabels))
        for (c in sorted) {
            if (placed.size >= maxLabels) break
            val halfW = c.widthPx / 2f
            val halfH = c.heightPx / 2f
            // The thing it names must be on screen; the label then slides in from the edge rather than being cut off
            if (c.x < 0f || c.x > viewportWidth || c.y + halfH < 0f || c.y - halfH > viewportHeight) continue
            val x = if (c.widthPx + 2 * paddingPx < viewportWidth) c.x.coerceIn(halfW + paddingPx, viewportWidth - halfW - paddingPx) else c.x
            val left = x - halfW
            val right = x + halfW
            // where it was asked for first, then just above or below it, before giving up on it
            for (dy in floatArrayOf(0f, -c.heightPx * 1.3f, c.heightPx * 1.3f)) {
                val y = c.y + dy
                val top = y - halfH
                val bottom = y + halfH
                if (bottom < 0f || top > viewportHeight) continue
                val collides = placed.any { other ->
                    left - paddingPx < other.right && right + paddingPx > other.left &&
                        top - paddingPx < other.bottom && bottom + paddingPx > other.top
                }
                if (!collides) {
                    placed.add(PlacedLabel(c.id, c.text, x, y, left, top, right, bottom, c.colorArgb, c.isField))
                    break
                }
            }
        }
        return placed
    }

    /** Hit-test closest point within [hitRadiusPx]. Returns point id or null. */
    fun hitTest(
        tapX: Float,
        tapY: Float,
        projected: List<Pair<Int, ScreenPt>>,
        hitRadiusPx: Float,
    ): Int? {
        var bestId: Int? = null
        var bestDistSq = hitRadiusPx * hitRadiusPx
        for ((id, pt) in projected) {
            val dx = pt.x - tapX
            val dy = pt.y - tapY
            val d2 = dx * dx + dy * dy
            if (d2 <= bestDistSq) {
                bestDistSq = d2
                bestId = id
            }
        }
        return bestId
    }

    /** Shorten a paper title cleanly for high-zoom map labels. */
    fun shortTitle(title: String, maxChars: Int = 28): String {
        val clean = title.trim()
        if (clean.length <= maxChars) return clean
        val cut = clean.take(maxChars - 1)
        val lastSpace = cut.lastIndexOf(' ')
        return (if (lastSpace > maxChars / 2) cut.take(lastSpace) else cut) + "…"
    }

    /** Map year to ARGB color along a calm dark-friendly ramp (sage -> amber -> blossom). */
    fun yearColorArgb(year: Int?, minYear: Int, maxYear: Int): Long {
        if (year == null) return 0xFF6E7C72
        val span = (maxYear - minYear).coerceAtLeast(1)
        val t = ((year - minYear).toFloat() / span.toFloat()).coerceIn(0f, 1f)
        // Interpolate 0.0: #5FD6C4 -> 0.5: #F2C14E -> 1.0: #FF9DB0
        return if (t < 0.5f) {
            lerpArgb(0xFF5FD6C4, 0xFFF2C14E, t * 2f)
        } else {
            lerpArgb(0xFFF2C14E, 0xFFFF9DB0, (t - 0.5f) * 2f)
        }
    }

    fun statusColorArgb(status: String): Long = when (status) {
        "read" -> 0xFF8FD694
        "reading" -> 0xFFFF9DB0
        "to_read" -> 0xFFF2C14E
        else -> 0xFF7B8B80
    }

    fun parseColorArgb(hex: String?, fallback: Long = 0xFFFF9DB0): Long {
        if (hex.isNullOrBlank()) return fallback
        val clean = hex.trim().removePrefix("#")
        return runCatching {
            when (clean.length) {
                6 -> 0xFF000000L or clean.toLong(16)
                8 -> clean.toLong(16)
                else -> fallback
            }
        }.getOrDefault(fallback)
    }

    fun lerpArgb(a: Long, b: Long, t: Float): Long {
        val clamped = t.coerceIn(0f, 1f)
        val ar = (a shr 16) and 0xFF
        val ag = (a shr 8) and 0xFF
        val ab = a and 0xFF
        val br = (b shr 16) and 0xFF
        val bg = (b shr 8) and 0xFF
        val bb = b and 0xFF
        val r = (ar + (br - ar) * clamped).toInt().coerceIn(0, 255)
        val g = (ag + (bg - ag) * clamped).toInt().coerceIn(0, 255)
        val bl = (ab + (bb - ab) * clamped).toInt().coerceIn(0, 255)
        return 0xFF000000L or (r.toLong() shl 16) or (g.toLong() shl 8) or bl.toLong()
    }
}

private fun baseScale(width: Float, height: Float): Float = MapMath.baseScale(width, height)
