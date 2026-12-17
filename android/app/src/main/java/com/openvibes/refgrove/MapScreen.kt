package com.openvibes.refgrove

import android.graphics.Paint
import android.graphics.Typeface
import android.view.HapticFeedbackConstants
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.util.VelocityTracker
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlin.math.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MapScreen(
    start3D: Boolean = false,
    focusPaperId: Int? = null,
    initialThought: String? = null,
    isTablet: Boolean = false,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val view = LocalView.current
    val density = LocalDensity.current
    val scope = rememberCoroutineScope()

    var mapData by remember { mutableStateOf<MapResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    // Previous point coords for smooth gliding + new paper drop-in
    var prevCoords by remember { mutableStateOf<Map<Int, Triple<Float, Float, Triple<Float, Float, Float>>>>(emptyMap()) }
    var newIds by remember { mutableStateOf<Set<Int>>(emptySet()) }
    val glideAnim = remember { Animatable(1f) }

    // Modes & controls
    var is3D by remember(start3D) { mutableStateOf(start3D) }
    var showSimilar by remember { mutableStateOf(false) }
    var showCites by remember { mutableStateOf(false) }
    var colorMode by remember { mutableStateOf(MapColorMode.FIELD) }
    var filterFieldId by remember { mutableStateOf<Int?>(null) }
    var filterStatus by remember { mutableStateOf<String?>(null) }

    // Year slider
    var showYearBar by remember { mutableStateOf(false) }
    var yearPlaying by remember { mutableStateOf(false) }
    var activeYear by remember { mutableIntStateOf(2030) }

    // Camera state
    var cam2D by remember { mutableStateOf(Camera2D()) }
    var cam3D by remember { mutableStateOf(Camera3D()) }
    var canvasSize by remember { mutableStateOf(IntSize.Zero) }
    var flingJob by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }

    // Selection & bottom sheet
    var selectedId by remember(focusPaperId) { mutableStateOf<Int?>(focusPaperId) }
    var selectedDetail by remember { mutableStateOf<PaperDetail?>(null) }
    var selectedSimilar by remember { mutableStateOf<List<NearPaper>>(emptyList()) }
    var showSimilarInSheet by remember { mutableStateOf(false) }

    // Drop a thought
    var showThoughtBar by remember(initialThought) { mutableStateOf(!initialThought.isNullOrBlank()) }
    var thoughtInput by remember(initialThought) { mutableStateOf(initialThought.orEmpty()) }
    var thoughtBusy by remember { mutableStateOf(false) }
    var thoughtResult by remember { mutableStateOf<LocateResponse?>(null) }

    // Between
    var showBetweenDialog by remember { mutableStateOf(false) }
    var betweenA by remember { mutableStateOf<MapPoint?>(null) }
    var betweenB by remember { mutableStateOf<MapPoint?>(null) }
    var betweenResult by remember { mutableStateOf<BetweenResponse?>(null) }
    var betweenBusy by remember { mutableStateOf(false) }

    // Fetch map (with ETag + offline fallback + smooth glide on map updates)
    suspend fun fetchMap(forceAnimate: Boolean = false) {
        if (mapData == null) loading = true
        error = ""
        try {
            val cachedJson = env.store.offline.getMap()
            val cachedEtag = env.store.offline.getMapEtag()
            if (mapData == null && cachedJson != null) {
                mapData = MapResponse.from(cachedJson)
                loading = false
            }
            val res = env.api.getWithEtag("map", etag = if (mapData != null) cachedEtag else null)
            val fresh = if (res.notModified && cachedJson != null) {
                MapResponse.from(cachedJson)
            } else if (res.json != null) {
                env.store.offline.putMap(res.json, res.etag)
                MapResponse.from(res.json)
            } else null

            if (fresh != null) {
                val old = mapData
                if (old != null && (old.version != fresh.version || old.points.size != fresh.points.size || forceAnimate)) {
                    prevCoords = old.points.associate { it.id to Triple(it.x, it.y, it.p3) }
                    val oldIds = old.points.mapTo(hashSetOf()) { it.id }
                    newIds = fresh.points.map { it.id }.filterTo(hashSetOf()) { it !in oldIds }
                    mapData = fresh
                    glideAnim.snapTo(0f)
                    glideAnim.animateTo(1f, animationSpec = tween(680, easing = FastOutSlowInEasing))
                } else {
                    mapData = fresh
                }
            }
        } catch (e: Exception) {
            if (mapData == null) {
                val cached = env.store.offline.getMap()
                if (cached != null) {
                    mapData = MapResponse.from(cached)
                } else {
                    error = formatNetworkError(e, "Couldn't load map")
                }
            }
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.mapVersionTick, env.refreshTick) {
        fetchMap(forceAnimate = env.mapVersionTick > 0)
    }

    // Derive year range from points
    val yearBounds = remember(mapData) {
        val yrs = mapData?.points?.mapNotNull { it.year }.orEmpty()
        if (yrs.isEmpty()) 2015 to 2026 else (yrs.min() to yrs.max())
    }
    LaunchedEffect(yearBounds) {
        if (!showYearBar) activeYear = yearBounds.second
    }

    // Play year animation
    LaunchedEffect(yearPlaying, yearBounds) {
        if (!yearPlaying) return@LaunchedEffect
        if (activeYear >= yearBounds.second) activeYear = yearBounds.first
        while (isActive && yearPlaying) {
            delay(550)
            if (activeYear < yearBounds.second) {
                activeYear++
            } else {
                yearPlaying = false
            }
        }
    }

    // Focus camera on requested paper when map arrives
    LaunchedEffect(focusPaperId, mapData, canvasSize) {
        val fid = focusPaperId ?: return@LaunchedEffect
        val pt = mapData?.points?.find { it.id == fid } ?: return@LaunchedEffect
        if (canvasSize.width > 0 && canvasSize.height > 0) {
            cam2D = cam2D.focusOn(pt.x, pt.y, 4.5f, canvasSize.width.toFloat(), canvasSize.height.toFloat())
            selectedId = fid
        }
    }

    // Auto-run initial thought from debug test hook
    suspend fun runThought(query: String) {
        if (query.isBlank()) return
        thoughtBusy = true
        try {
            val res = LocateResponse.from(env.api.post("map/locate", json("text" to query.trim())))
            thoughtResult = res
            if (!is3D && canvasSize.width > 0 && canvasSize.height > 0) {
                cam2D = cam2D.focusOn(res.x, res.y, 2.6f, canvasSize.width.toFloat(), canvasSize.height.toFloat())
            }
        } catch (e: Exception) {
            env.showSnack(formatNetworkError(e, "Couldn't place thought"))
        } finally {
            thoughtBusy = false
        }
    }

    LaunchedEffect(initialThought) {
        if (!initialThought.isNullOrBlank()) {
            showThoughtBar = true
            thoughtInput = initialThought
            runThought(initialThought)
        }
    }

    // Fetch selected paper detail + similar
    LaunchedEffect(selectedId) {
        val sid = selectedId
        showSimilarInSheet = false
        selectedSimilar = emptyList()
        if (sid == null) {
            selectedDetail = null
            return@LaunchedEffect
        }
        val cached = env.store.offline.getPaperDetail(sid)?.let(PaperDetail::from)
        selectedDetail = cached
        runCatching {
            val raw = env.api.get("papers/$sid")
            env.store.offline.putPaperDetail(sid, raw)
            selectedDetail = PaperDetail.from(raw)
        }
        runCatching {
            val sim = env.api.get("papers/$sid/similar", mapOf("limit" to "8"))
            selectedSimilar = sim.arr("near").mapObj(NearPaper::from)
        }
    }

    // Fast lookup maps
    val data = mapData
    val fieldColors = remember(data) {
        val m = HashMap<Int, Long>()
        data?.fields?.forEachIndexed { idx, f ->
            val fallback = MapFieldColorsDark[idx % MapFieldColorsDark.size]
            m[f.id] = MapMath.parseColorArgb(f.color, fallback)
        }
        m
    }
    val topicColors = remember(data) {
        val m = HashMap<Int, Long>()
        data?.fields?.forEachIndexed { idx, f ->
            val fCol = MapMath.parseColorArgb(f.color, MapFieldColorsDark[idx % MapFieldColorsDark.size])
            f.topics.forEach { t ->
                m[t.id] = MapMath.parseColorArgb(t.color, fCol)
            }
        }
        m
    }
    val pointById = remember(data) { data?.points?.associateBy { it.id }.orEmpty() }

    val visiblePoints = remember(data, showYearBar, activeYear, filterFieldId, filterStatus) {
        val pts = data?.points.orEmpty()
        pts.filter { pt ->
            val yearOk = !showYearBar || pt.year == null || pt.year <= activeYear
            val fieldOk = filterFieldId == null || pt.field == filterFieldId
            val statusOk = filterStatus == null || pt.status == filterStatus
            yearOk && fieldOk && statusOk
        }
    }

    val selectedCitesSet = remember(data, selectedId) {
        val sid = selectedId ?: return@remember emptySet<Int>()
        data?.cites.orEmpty().filter { it.from == sid }.mapTo(hashSetOf()) { it.to }
    }
    val selectedCitedBySet = remember(data, selectedId) {
        val sid = selectedId ?: return@remember emptySet<Int>()
        data?.cites.orEmpty().filter { it.to == sid }.mapTo(hashSetOf()) { it.from }
    }
    val thoughtNearIds = remember(thoughtResult) {
        thoughtResult?.near?.mapTo(hashSetOf()) { it.id }.orEmpty()
    }
    val betweenIds = remember(betweenResult) {
        betweenResult?.path?.mapTo(hashSetOf()) { it.id }.orEmpty()
    }

    // Native Android Paint objects remembered outside Canvas draw loop for 60 fps
    val fieldLabelPaint = remember(density, p.isDark) {
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = with(density) { 12.5.dp.toPx() }
            typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
            textAlign = Paint.Align.CENTER
        }
    }
    val topicLabelPaint = remember(density, p.isDark) {
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = with(density) { 11.dp.toPx() }
            typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.NORMAL)
            textAlign = Paint.Align.CENTER
        }
    }
    val labelBgPaint = remember(p.isDark) {
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = if (p.isDark) 0xCC0D110E.toInt() else 0xCCF6F5EF.toInt()
            style = Paint.Style.FILL
        }
    }

    val mapGroundColor = if (p.isDark) Color(0xFF0D110E) else Color(0xFFF3F2EC)
    val leafColor = p.leaf
    val blossomColor = p.blossom
    val mapContent: @Composable (Modifier) -> Unit = { boxMod ->
        Box(modifier = boxMod.background(mapGroundColor)) {
            when {
                loading && data == null -> {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            CircularProgressIndicator(color = p.blossom)
                            MutedText("Loading map…")
                        }
                    }
                }
                error.isNotEmpty() && data == null -> {
                    Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                        EmptyBox(
                            title = "Map unavailable",
                            detail = error,
                            actionLabel = "Retry",
                            onAction = { scope.launch { fetchMap() } },
                        )
                    }
                }
                data != null && data.points.isEmpty() -> {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .verticalScroll(rememberScrollState())
                            .padding(20.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        EmptyLibraryCard(
                            serverBase = env.api.base,
                            onPickFiles = { env.navigate(Route.Add) },
                            onPasteLink = { env.navigate(Route.Add) },
                            onCopyGatherer = {
                                copyToClipboard(context, "Refgrove gatherer", "uv run ${env.api.base}/gather.py")
                                env.showSnack("Gatherer command copied")
                            },
                        )
                    }
                }
                data != null -> {
                    val glideT = glideAnim.value

                    // Compute projected positions once per frame for both Canvas and hit-testing
                    val w = canvasSize.width.toFloat().coerceAtLeast(1f)
                    val h = canvasSize.height.toFloat().coerceAtLeast(1f)

                    fun pointCoords(pt: MapPoint): Triple<Float, Float, Triple<Float, Float, Float>> {
                        if (glideT >= 0.999f) return Triple(pt.x, pt.y, pt.p3)
                        val old = prevCoords[pt.id] ?: return Triple(pt.x, pt.y, pt.p3)
                        val x = MapMath.lerp(old.first, pt.x, glideT)
                        val y = MapMath.lerp(old.second, pt.y, glideT)
                        val p3 = Triple(
                            MapMath.lerp(old.third.first, pt.p3.first, glideT),
                            MapMath.lerp(old.third.second, pt.p3.second, glideT),
                            MapMath.lerp(old.third.third, pt.p3.third, glideT),
                        )
                        return Triple(x, y, p3)
                    }

                    fun projectPoint(pt: MapPoint): ScreenPt {
                        val (x, y, p3) = pointCoords(pt)
                        return if (is3D) {
                            MapMath.project3D(p3.first, p3.second, p3.third, cam3D, w, h)
                        } else {
                            MapMath.project2D(x, y, cam2D, w, h)
                        }
                    }

                    // Keep latest projection ref for tap hit-testing
                    val latestProjected = remember { mutableStateOf<List<Pair<Int, ScreenPt>>>(emptyList()) }
                    var lastTapMs by remember { mutableLongStateOf(0L) }
                    var lastTapPos by remember { mutableStateOf(Offset.Zero) }

                    Canvas(
                        modifier = Modifier
                            .fillMaxSize()
                            .clipToBounds()
                            .onSizeChanged { canvasSize = it }
                            .pointerInput(is3D, visiblePoints) {
                                awaitEachGesture {
                                    flingJob?.cancel()
                                    val down = awaitFirstDown(requireUnconsumed = false)
                                    val downTime = System.currentTimeMillis()
                                    val downPos = down.position
                                    var moved = false
                                    var multiTouch = false
                                    val tracker = VelocityTracker()
                                    tracker.addPosition(down.uptimeMillis, down.position)

                                    do {
                                        val event = awaitPointerEvent()
                                        val pressed = event.changes.filter { it.pressed }
                                        if (pressed.size >= 2) {
                                            multiTouch = true
                                            val zoomChange = event.calculateZoom()
                                            val panChange = event.calculatePan()
                                            val centroid = event.calculateCentroid()
                                            if (is3D) {
                                                cam3D = cam3D.zoomBy(zoomChange)
                                            } else {
                                                cam2D = cam2D
                                                    .zoomAround(zoomChange, centroid.x, centroid.y, size.width.toFloat(), size.height.toFloat())
                                                    .panBy(panChange.x, panChange.y, size.width.toFloat(), size.height.toFloat())
                                            }
                                            event.changes.forEach { it.consume() }
                                        } else if (pressed.size == 1 && !multiTouch) {
                                            val change = pressed.first()
                                            val delta = change.position - change.previousPosition
                                            if ((change.position - downPos).getDistance() > 10f) {
                                                moved = true
                                            }
                                            if (moved && delta != Offset.Zero) {
                                                if (is3D) {
                                                    cam3D = cam3D.rotateBy(delta.x, delta.y)
                                                } else {
                                                    cam2D = cam2D.panBy(delta.x, delta.y, size.width.toFloat(), size.height.toFloat())
                                                }
                                                tracker.addPosition(change.uptimeMillis, change.position)
                                                change.consume()
                                            }
                                        }
                                    } while (event.changes.any { it.pressed })

                                    val upTime = System.currentTimeMillis()
                                    if (!moved && !multiTouch && (upTime - downTime) < 350L) {
                                        val isDoubleTap = (upTime - lastTapMs) < 280L && (downPos - lastTapPos).getDistance() < 64f
                                        lastTapMs = upTime
                                        lastTapPos = downPos
                                        if (isDoubleTap && !is3D) {
                                            cam2D = if (cam2D.zoom > 3.5f) {
                                                Camera2D()
                                            } else {
                                                cam2D.zoomAround(2.3f, downPos.x, downPos.y, size.width.toFloat(), size.height.toFloat())
                                            }
                                        } else {
                                            val hit = MapMath.hitTest(
                                                downPos.x,
                                                downPos.y,
                                                latestProjected.value,
                                                hitRadiusPx = 26.dp.toPx(),
                                            )
                                            if (hit != null) {
                                                view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                                                selectedId = hit
                                            } else {
                                                selectedId = null
                                            }
                                        }
                                    } else if (moved && !multiTouch && !is3D) {
                                        val vel = tracker.calculateVelocity()
                                        var vx = vel.x / 60f
                                        var vy = vel.y / 60f
                                        if (hypot(vx, vy) > 2.5f) {
                                            flingJob = scope.launch {
                                                var steps = 0
                                                while (isActive && steps < 45 && hypot(vx, vy) > 0.6f) {
                                                    cam2D = cam2D.panBy(vx, vy, size.width.toFloat(), size.height.toFloat())
                                                    vx *= 0.90f
                                                    vy *= 0.90f
                                                    steps++
                                                    delay(16)
                                                }
                                            }
                                        }
                                    }
                                }
                            },
                    ) {
                        val cw = size.width
                        val ch = size.height
                        if (cw <= 0f || ch <= 0f) return@Canvas

                        // 1. Faint topic hulls in 2D
                        if (!is3D && cam2D.zoom in 0.7f..4.8f) {
                            for (f in data.fields) {
                                val fColor = Color(fieldColors[f.id] ?: 0xFFFF9DB0L)
                                for (t in f.topics) {
                                    if (t.hull.size < 3) continue
                                    val path = Path()
                                    t.hull.forEachIndexed { idx, (hx, hy) ->
                                        val pt = MapMath.project2D(hx, hy, cam2D, cw, ch)
                                        if (idx == 0) path.moveTo(pt.x, pt.y) else path.lineTo(pt.x, pt.y)
                                    }
                                    path.close()
                                    drawPath(path, color = fColor.copy(alpha = 0.045f))
                                    drawPath(path, color = fColor.copy(alpha = 0.14f), style = Stroke(width = 1.dp.toPx()))
                                }
                            }
                        }

                        // Project all visible points once
                        val projectedMap = HashMap<Int, ScreenPt>(visiblePoints.size * 2)
                        val projectedList = ArrayList<Pair<Int, ScreenPt>>(visiblePoints.size)
                        for (pt in visiblePoints) {
                            val sp = projectPoint(pt)
                            projectedMap[pt.id] = sp
                            projectedList.add(pt.id to sp)
                        }
                        latestProjected.value = projectedList

                        // 2. Similar lines (when enabled)
                        if (showSimilar) {
                            val lineCol = if (p.isDark) Color(0xFFEEF1EA) else Color(0xFF17201A)
                            for (edge in data.similar) {
                                val a = projectedMap[edge.a] ?: continue
                                val b = projectedMap[edge.b] ?: continue
                                val touchingSelected = selectedId != null && (edge.a == selectedId || edge.b == selectedId)
                                val alpha = if (touchingSelected) 0.55f else (0.06f + edge.score * 0.10f).coerceAtMost(0.20f)
                                drawLine(
                                    color = if (touchingSelected) blossomColor.copy(alpha = alpha) else lineCol.copy(alpha = alpha),
                                    start = Offset(a.x, a.y),
                                    end = Offset(b.x, b.y),
                                    strokeWidth = if (touchingSelected) 1.6.dp.toPx() else 0.8.dp.toPx(),
                                )
                            }
                        }

                        // 3. Cites curved arrows (global when toggled, or focused two-colour arrows for selected paper)
                        val drawGlobalCites = showCites
                        val sid = selectedId
                        if (drawGlobalCites || sid != null) {
                            val neutralCite = if (p.isDark) Color(0x3893A096) else Color(0x385B695F)
                            val arrowLen = 7.dp.toPx()
                            for (edge in data.cites) {
                                val isOut = sid != null && edge.from == sid
                                val isIn = sid != null && edge.to == sid
                                if (!drawGlobalCites && !isOut && !isIn) continue
                                val a = projectedMap[edge.from] ?: continue
                                val b = projectedMap[edge.to] ?: continue
                                val dx = b.x - a.x
                                val dy = b.y - a.y
                                val dist = hypot(dx, dy)
                                if (dist < 4f) continue
                                val mx = (a.x + b.x) / 2f - dy * 0.16f
                                val my = (a.y + b.y) / 2f + dx * 0.16f
                                val color = when {
                                    isOut -> leafColor.copy(alpha = 0.85f)
                                    isIn -> blossomColor.copy(alpha = 0.85f)
                                    else -> neutralCite
                                }
                                val strokeW = if (isOut || isIn) 1.8.dp.toPx() else 0.85.dp.toPx()
                                val curve = Path().apply {
                                    moveTo(a.x, a.y)
                                    quadraticTo(mx, my, b.x, b.y)
                                }
                                drawPath(curve, color = color, style = Stroke(width = strokeW, cap = StrokeCap.Round))

                                // Arrowhead near destination along tangent (b - control)
                                if (isOut || isIn || cam2D.zoom > 1.8f) {
                                    val ang = atan2(b.y - my, b.x - mx)
                                    val tipOffset = 8.dp.toPx()
                                    val tipX = b.x - cos(ang) * tipOffset
                                    val tipY = b.y - sin(ang) * tipOffset
                                    val leftX = tipX - cos(ang - 0.45f) * arrowLen
                                    val leftY = tipY - sin(ang - 0.45f) * arrowLen
                                    val rightX = tipX - cos(ang + 0.45f) * arrowLen
                                    val rightY = tipY - sin(ang + 0.45f) * arrowLen
                                    drawLine(color, Offset(tipX, tipY), Offset(leftX, leftY), strokeW)
                                    drawLine(color, Offset(tipX, tipY), Offset(rightX, rightY), strokeW)
                                }
                            }
                        }

                        // 4. "Between" path overlay
                        betweenResult?.let { br ->
                            val pathPts = if (br.points.size >= 2 && !is3D) {
                                br.points.map { (bx, by) -> MapMath.project2D(bx, by, cam2D, cw, ch) }
                            } else {
                                br.path.mapNotNull { projectedMap[it.id] }
                            }
                            if (pathPts.size >= 2) {
                                val pth = Path().apply {
                                    moveTo(pathPts.first().x, pathPts.first().y)
                                    for (i in 1 until pathPts.size) lineTo(pathPts[i].x, pathPts[i].y)
                                }
                                drawPath(
                                    pth,
                                    color = blossomColor.copy(alpha = 0.88f),
                                    style = Stroke(width = 2.6.dp.toPx(), cap = StrokeCap.Round),
                                )
                            }
                        }

                        // 5. "Drop a thought" pin + lines to nearest neighbours
                        thoughtResult?.let { tr ->
                            val pin = if (is3D) {
                                MapMath.project3D(tr.p3.first, tr.p3.second, tr.p3.third, cam3D, cw, ch)
                            } else {
                                MapMath.project2D(tr.x, tr.y, cam2D, cw, ch)
                            }
                            val dash = PathEffect.dashPathEffect(floatArrayOf(10f, 8f), 0f)
                            for (n in tr.near) {
                                val target = projectedMap[n.id] ?: continue
                                drawLine(
                                    color = blossomColor.copy(alpha = (0.25f + n.score * 0.55f).coerceIn(0.25f, 0.8f)),
                                    start = Offset(pin.x, pin.y),
                                    end = Offset(target.x, target.y),
                                    strokeWidth = 1.4.dp.toPx(),
                                    pathEffect = dash,
                                )
                            }
                            drawCircle(blossomColor.copy(alpha = 0.25f), radius = 16.dp.toPx(), center = Offset(pin.x, pin.y))
                            drawCircle(blossomColor, radius = 6.5.dp.toPx(), center = Offset(pin.x, pin.y))
                            drawCircle(Color.White, radius = 2.5.dp.toPx(), center = Offset(pin.x, pin.y))
                        }

                        // 6. Dots — batched by colour in 2D (or depth-sorted back-to-front in 3D) for 60 fps
                        val hasFocusContext = sid != null || thoughtNearIds.isNotEmpty() || betweenIds.isNotEmpty()
                        fun pointColorArgb(pt: MapPoint): Long = when (colorMode) {
                            MapColorMode.FIELD -> pt.field?.let { fieldColors[it] } ?: 0xFFFF9DB0L
                            MapColorMode.TOPIC -> pt.topic?.let { topicColors[it] }
                                ?: pt.field?.let { fieldColors[it] } ?: 0xFFFF9DB0L
                            MapColorMode.YEAR -> MapMath.yearColorArgb(pt.year, yearBounds.first, yearBounds.second)
                            MapColorMode.STATUS -> MapMath.statusColorArgb(pt.status)
                        }

                        fun pointAlpha(pt: MapPoint, depth: Float): Float {
                            val baseAlpha = if (is3D) ((depth + 1.4f) / 2.4f).coerceIn(0.32f, 1f) else 0.92f
                            if (!hasFocusContext) return baseAlpha
                            val highlighted = pt.id == sid ||
                                pt.id in selectedCitesSet ||
                                pt.id in selectedCitedBySet ||
                                pt.id in thoughtNearIds ||
                                pt.id in betweenIds
                            return if (highlighted) 1f else baseAlpha * 0.28f
                        }

                        val activeZoom = if (is3D) cam3D.zoom else cam2D.zoom
                        if (is3D) {
                            val sorted3D = visiblePoints.mapNotNull { pt ->
                                projectedMap[pt.id]?.let { sp -> pt to sp }
                            }.sortedBy { it.second.depth }
                            for ((pt, sp) in sorted3D) {
                                val r = MapMath.dotRadiusPx(pt.citedBy, activeZoom, density.density, sp.depthScale) *
                                    if (pt.id in newIds) glideT else 1f
                                val col = Color(pointColorArgb(pt)).copy(alpha = pointAlpha(pt, sp.depth))
                                drawCircle(col, radius = r, center = Offset(sp.x, sp.y))
                            }
                        } else {
                            // Batch dots by colour ARGB in 2D
                            val batches = HashMap<Long, MutableList<Pair<MapPoint, ScreenPt>>>()
                            for (pt in visiblePoints) {
                                val sp = projectedMap[pt.id] ?: continue
                                // Skip offscreen dots
                                if (sp.x < -30f || sp.x > cw + 30f || sp.y < -30f || sp.y > ch + 30f) continue
                                val colKey = pointColorArgb(pt)
                                batches.getOrPut(colKey) { ArrayList(32) }.add(pt to sp)
                            }
                            for ((argb, group) in batches) {
                                val baseCol = Color(argb)
                                for ((pt, sp) in group) {
                                    val dropScale = if (pt.id in newIds) (0.3f + 0.7f * glideT) else 1f
                                    val r = MapMath.dotRadiusPx(pt.citedBy, activeZoom, density.density) * dropScale
                                    val a = pointAlpha(pt, 0f)
                                    drawCircle(baseCol.copy(alpha = a), radius = r, center = Offset(sp.x, sp.y))
                                    if (pt.mine) {
                                        drawCircle(
                                            color = Color.White.copy(alpha = a * 0.7f),
                                            radius = r + 1.5.dp.toPx(),
                                            center = Offset(sp.x, sp.y),
                                            style = Stroke(width = 1.dp.toPx()),
                                        )
                                    }
                                    if (pt.id in newIds && glideT < 0.98f) {
                                        drawCircle(
                                            color = blossomColor.copy(alpha = (1f - glideT) * 0.8f),
                                            radius = r + (1f - glideT) * 18.dp.toPx(),
                                            center = Offset(sp.x, sp.y),
                                            style = Stroke(width = 1.5.dp.toPx()),
                                        )
                                    }
                                }
                            }
                        }

                        // Highlight selected dot ring
                        if (sid != null) {
                            projectedMap[sid]?.let { sp ->
                                val pt = pointById[sid]
                                val r = MapMath.dotRadiusPx(pt?.citedBy ?: 0, activeZoom, density.density, sp.depthScale)
                                drawCircle(
                                    color = blossomColor,
                                    radius = r + 4.dp.toPx(),
                                    center = Offset(sp.x, sp.y),
                                    style = Stroke(width = 2.dp.toPx()),
                                )
                            }
                        }

                        // 7. Non-overlapping labels by zoom tier
                        val tier = MapMath.labelTier(activeZoom, is3D)
                        val candidates = ArrayList<LabelCandidate>()
                        val labelH = with(density) { 18.dp.toPx() }
                        when (tier) {
                            LabelTier.FIELD -> {
                                for (f in data.fields) {
                                    val sp = if (is3D) {
                                        val pts = visiblePoints.filter { it.field == f.id }
                                        if (pts.isEmpty()) continue
                                        val ax = pts.map { it.p3.first }.average().toFloat()
                                        val ay = pts.map { it.p3.second }.average().toFloat()
                                        val az = pts.map { it.p3.third }.average().toFloat()
                                        MapMath.project3D(ax, ay, az, cam3D, cw, ch)
                                    } else {
                                        MapMath.project2D(f.x, f.y, cam2D, cw, ch)
                                    }
                                    val tw = fieldLabelPaint.measureText(f.name) + 14.dp.toPx()
                                    candidates.add(
                                        LabelCandidate(
                                            id = "f:${f.id}",
                                            text = f.name,
                                            x = sp.x,
                                            y = sp.y,
                                            priority = f.papers.toFloat(),
                                            widthPx = tw,
                                            heightPx = labelH,
                                            colorArgb = fieldColors[f.id] ?: 0xFFEEF1EAL,
                                            isField = true,
                                        )
                                    )
                                }
                            }
                            LabelTier.TOPIC -> {
                                for (f in data.fields) {
                                    for (t in f.topics) {
                                        val sp = if (is3D) {
                                            val pts = visiblePoints.filter { it.topic == t.id }
                                            if (pts.isEmpty()) continue
                                            val ax = pts.map { it.p3.first }.average().toFloat()
                                            val ay = pts.map { it.p3.second }.average().toFloat()
                                            val az = pts.map { it.p3.third }.average().toFloat()
                                            MapMath.project3D(ax, ay, az, cam3D, cw, ch)
                                        } else {
                                            MapMath.project2D(t.x, t.y, cam2D, cw, ch)
                                        }
                                        val tw = topicLabelPaint.measureText(t.name) + 12.dp.toPx()
                                        candidates.add(
                                            LabelCandidate(
                                                id = "t:${t.id}",
                                                text = t.name,
                                                x = sp.x,
                                                y = sp.y,
                                                priority = t.papers.toFloat(),
                                                widthPx = tw,
                                                heightPx = labelH,
                                                colorArgb = topicColors[t.id] ?: 0xFFEEF1EAL,
                                                isField = false,
                                            )
                                        )
                                    }
                                }
                            }
                            LabelTier.TITLE -> {
                                for (pt in visiblePoints) {
                                    val sp = projectedMap[pt.id] ?: continue
                                    if (sp.x < -40f || sp.x > cw + 40f || sp.y < -20f || sp.y > ch + 20f) continue
                                    val short = MapMath.shortTitle(pt.title, 26)
                                    val tw = topicLabelPaint.measureText(short) + 10.dp.toPx()
                                    val prio = (if (pt.id == sid) 10000f else 0f) + pt.citedBy * 5f + 1f
                                    candidates.add(
                                        LabelCandidate(
                                            id = "p:${pt.id}",
                                            text = short,
                                            x = sp.x,
                                            y = sp.y - 14.dp.toPx(),
                                            priority = prio,
                                            widthPx = tw,
                                            heightPx = labelH,
                                            colorArgb = if (p.isDark) 0xFFEEF1EAL else 0xFF17201AL,
                                            isField = false,
                                        )
                                    )
                                }
                            }
                        }

                        val placedLabels = MapMath.placeNonOverlappingLabels(
                            candidates = candidates,
                            viewportWidth = cw,
                            viewportHeight = ch,
                            paddingPx = 6.dp.toPx(),
                            maxLabels = if (tier == LabelTier.TITLE) 24 else 18,
                        )
                        drawIntoCanvas { canvas ->
                            val nc = canvas.nativeCanvas
                            val cornerR = 4.dp.toPx()
                            for (lbl in placedLabels) {
                                val paint = if (lbl.isField) fieldLabelPaint else topicLabelPaint
                                paint.color = if (p.isDark) lbl.colorArgb.toInt() else 0xFF17201A.toInt()
                                nc.drawRoundRect(
                                    lbl.left,
                                    lbl.top,
                                    lbl.right,
                                    lbl.bottom,
                                    cornerR,
                                    cornerR,
                                    labelBgPaint,
                                )
                                val baseline = lbl.y - (paint.ascent() + paint.descent()) / 2f
                                nc.drawText(lbl.text, lbl.x, baseline, paint)
                            }
                        }
                    }

                    // Top floating controls bar
                    Column(
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            FilterPill(
                                label = if (is3D) "3D" else "2D",
                                selected = is3D,
                                onClick = { is3D = !is3D },
                            )
                            FilterPill(
                                label = "Similar",
                                selected = showSimilar,
                                onClick = { showSimilar = !showSimilar },
                            )
                            FilterPill(
                                label = "Cites",
                                selected = showCites,
                                onClick = { showCites = !showCites },
                            )
                            FilterPill(
                                label = "Colour: ${colorMode.label}",
                                selected = colorMode != MapColorMode.FIELD,
                                onClick = {
                                    val modes = MapColorMode.entries
                                    colorMode = modes[(modes.indexOf(colorMode) + 1) % modes.size]
                                    filterFieldId = null
                                    filterStatus = null
                                },
                            )
                            FilterPill(
                                label = "Years",
                                selected = showYearBar,
                                onClick = {
                                    showYearBar = !showYearBar
                                    if (!showYearBar) yearPlaying = false
                                },
                            )
                            FilterPill(
                                label = "Thought",
                                selected = showThoughtBar || thoughtResult != null,
                                onClick = { showThoughtBar = !showThoughtBar },
                            )
                            FilterPill(
                                label = "Between",
                                selected = betweenResult != null,
                                onClick = { showBetweenDialog = true },
                            )
                            if (cam2D.zoom != 1f || cam2D.panX != 0f || cam2D.panY != 0f) {
                                FilterPill(
                                    label = "Reset",
                                    selected = false,
                                    onClick = { cam2D = Camera2D(); cam3D = Camera3D() },
                                )
                            }
                        }

                        // Legend as interactive filter
                        if (colorMode == MapColorMode.FIELD || colorMode == MapColorMode.TOPIC) {
                            if (data.fields.isNotEmpty()) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    data.fields.forEachIndexed { idx, f ->
                                        val col = Color(fieldColors[f.id] ?: MapFieldColorsDark[idx % MapFieldColorsDark.size])
                                        FilterPill(
                                            label = "${f.name} (${f.papers})",
                                            selected = filterFieldId == f.id,
                                            dotColor = col,
                                            onClick = {
                                                filterFieldId = if (filterFieldId == f.id) null else f.id
                                            },
                                        )
                                    }
                                }
                            }
                        } else if (colorMode == MapColorMode.STATUS) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                listOf("read", "reading", "to_read", "none").forEach { st ->
                                    FilterPill(
                                        label = formatStatusLabel(st),
                                        selected = filterStatus == st,
                                        dotColor = Color(MapMath.statusColorArgb(st)),
                                        onClick = { filterStatus = if (filterStatus == st) null else st },
                                    )
                                }
                            }
                        }

                        // Drop a thought bar
                        if (showThoughtBar) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(CardShape)
                                    .background(p.panel.copy(alpha = 0.96f))
                                    .border(1.dp, p.line, CardShape)
                                    .padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                OutlinedTextField(
                                    value = thoughtInput,
                                    onValueChange = { thoughtInput = it },
                                    placeholder = { Text("Drop a thought on the map…", style = MaterialTheme.typography.bodySmall) },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                    keyboardActions = KeyboardActions(onSearch = { scope.launch { runThought(thoughtInput) } }),
                                )
                                if (thoughtBusy) {
                                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = p.blossom)
                                } else {
                                    IconButton(onClick = { scope.launch { runThought(thoughtInput) } }) {
                                        Icon(Icons.Outlined.MyLocation, "Drop pin", tint = p.blossom)
                                    }
                                }
                                IconButton(onClick = {
                                    showThoughtBar = false
                                    thoughtResult = null
                                }) {
                                    Icon(Icons.Outlined.Close, "Clear thought", tint = p.muted)
                                }
                            }
                        }
                    }

                    // Bottom overlays: Year slider, Thought results, or Between path strip
                    Column(
                        modifier = Modifier
                            .align(Alignment.BottomCenter)
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        thoughtResult?.let { tr ->
                            if (tr.near.isNotEmpty()) {
                                Column(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(CardShape)
                                        .background(p.panel.copy(alpha = 0.95f))
                                        .border(1.dp, p.blossom.copy(alpha = 0.5f), CardShape)
                                        .padding(10.dp),
                                    verticalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Text("Nearest to your thought", style = MaterialTheme.typography.labelMedium, color = p.blossom)
                                        Text(
                                            "Clear",
                                            style = MaterialTheme.typography.labelMedium,
                                            color = p.muted,
                                            modifier = Modifier.clickable { thoughtResult = null },
                                        )
                                    }
                                    LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        items(tr.near, key = { it.id }) { item ->
                                            val pt = pointById[item.id]
                                            if (pt != null) {
                                                Column(
                                                    modifier = Modifier
                                                        .width(175.dp)
                                                        .clip(ChipShape)
                                                        .background(p.raised)
                                                        .border(1.dp, p.line, ChipShape)
                                                        .clickable { selectedId = pt.id }
                                                        .padding(8.dp),
                                                ) {
                                                    Text(pt.title, style = MaterialTheme.typography.labelMedium, color = p.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                                    MutedText("${pt.year ?: "—"} · ${(item.score * 100).toInt()}%")
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        betweenResult?.let { br ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(CardShape)
                                    .background(p.panel.copy(alpha = 0.95f))
                                    .border(1.dp, p.blossom.copy(alpha = 0.5f), CardShape)
                                    .padding(10.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text("Path (${br.path.size} papers)", style = MaterialTheme.typography.labelMedium, color = p.blossom)
                                    Text(
                                        "Clear",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = p.muted,
                                        modifier = Modifier.clickable { betweenResult = null },
                                    )
                                }
                                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    items(br.path, key = { it.id }) { paper ->
                                        Column(
                                            modifier = Modifier
                                                .width(165.dp)
                                                .clip(ChipShape)
                                                .background(p.raised)
                                                .border(1.dp, p.line, ChipShape)
                                                .clickable { selectedId = paper.id }
                                                .padding(8.dp),
                                        ) {
                                            Text(paper.title, style = MaterialTheme.typography.labelMedium, color = p.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                            MutedText(listOfNotNull(paper.authorsShort.ifBlank { null }, paper.year?.toString()).joinToString(" · "), maxLines = 1)
                                        }
                                    }
                                }
                            }
                        }

                        if (showYearBar) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(CardShape)
                                    .background(p.panel.copy(alpha = 0.95f))
                                    .border(1.dp, p.line, CardShape)
                                    .padding(horizontal = 10.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                IconButton(onClick = { yearPlaying = !yearPlaying }) {
                                    Icon(
                                        if (yearPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                                        contentDescription = if (yearPlaying) "Pause" else "Play",
                                        tint = p.blossom,
                                    )
                                }
                                Text(
                                    activeYear.toString(),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = p.text,
                                )
                                Slider(
                                    value = activeYear.toFloat(),
                                    onValueChange = {
                                        yearPlaying = false
                                        activeYear = it.roundToInt()
                                    },
                                    valueRange = yearBounds.first.toFloat()..yearBounds.second.coerceAtLeast(yearBounds.first + 1).toFloat(),
                                    modifier = Modifier.weight(1f),
                                    colors = SliderDefaults.colors(
                                        thumbColor = p.blossom,
                                        activeTrackColor = p.blossom,
                                        inactiveTrackColor = p.line,
                                    ),
                                )
                                Text(
                                    "${visiblePoints.size}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = p.muted,
                                )
                            }
                        }
                    }

                    // Waiting queue indicator
                    if (data.waiting > 0) {
                        Row(
                            modifier = Modifier
                                .align(Alignment.BottomEnd)
                                .padding(end = 12.dp, bottom = if (showYearBar) 74.dp else 14.dp)
                                .clip(ChipShape)
                                .background(p.panel.copy(alpha = 0.94f))
                                .border(1.dp, p.line, ChipShape)
                                .clickable { env.navigate(Route.Add) }
                                .padding(horizontal = 8.dp, vertical = 5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            CircularProgressIndicator(Modifier.size(12.dp), strokeWidth = 1.5.dp, color = p.blossom)
                            Text("${data.waiting} reading", style = MaterialTheme.typography.labelSmall, color = p.muted)
                        }
                    }
                }
            }
        }
    }

    val selectedPoint = selectedId?.let { pointById[it] }

    @Composable
    fun SelectedPaperCard(point: MapPoint, onDismiss: () -> Unit) {
        val detail = selectedDetail?.paper
        var starred by remember(point.id, detail?.starred) { mutableStateOf(detail?.starred ?: false) }

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.Top,
            ) {
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        detail?.title ?: point.title,
                        style = MaterialTheme.typography.titleMedium.copy(fontFamily = SerifFont),
                        color = p.text,
                    )
                    val meta = listOfNotNull(
                        detail?.authorsShort?.takeIf { it.isNotBlank() } ?: point.first,
                        detail?.venue,
                        (detail?.year ?: point.year)?.toString(),
                    ).joinToString(" · ")
                    if (meta.isNotEmpty()) MutedText(meta)
                }
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Outlined.Close, "Close", tint = p.muted)
                }
            }

            val sentence = detail?.tldr ?: detail?.abstractText
            if (!sentence.isNullOrBlank()) {
                Text(sentence, style = MaterialTheme.typography.bodyMedium, color = p.text, maxLines = 4, overflow = TextOverflow.Ellipsis)
            }

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                val citesCount = detail?.cites ?: selectedCitesSet.size
                val citedByCount = detail?.citedBy ?: point.citedBy
                MonoBadge("cites $citesCount", color = p.leaf)
                MonoBadge("cited by $citedByCount", color = p.blossom)
                if (point.published == "preprint") MonoBadge("preprint", color = p.amber)
                if (point.mine) MonoBadge("yours", color = p.blossom)
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Button(
                    onClick = { env.openPaper(point.id, false, null) },
                    modifier = Modifier.weight(1f),
                    shape = CardShape,
                    colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                ) {
                    Text("Open")
                }
                OutlinedButton(
                    onClick = {
                        showSimilar = true
                        showSimilarInSheet = !showSimilarInSheet
                    },
                    shape = CardShape,
                    border = BorderStroke(1.dp, p.line),
                ) {
                    Text("Similar", color = p.text)
                }
                IconButton(
                    onClick = {
                        val next = !starred
                        starred = next
                        scope.launch {
                            runCatching { env.api.patch("papers/${point.id}", json("starred" to next)) }
                                .onFailure { starred = !next }
                        }
                    },
                ) {
                    Icon(
                        if (starred) Icons.Outlined.Star else Icons.Outlined.StarBorder,
                        contentDescription = "Star",
                        tint = if (starred) p.amber else p.muted,
                    )
                }
                IconButton(
                    onClick = {
                        betweenA = point
                        showBetweenDialog = true
                    },
                ) {
                    Icon(Icons.Outlined.Route, contentDescription = "Between from here", tint = p.muted)
                }
            }

            if (showSimilarInSheet) {
                HorizontalDivider(color = p.line)
                if (selectedSimilar.isEmpty()) {
                    MutedText("Loading similar papers…")
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("Similar papers", style = MaterialTheme.typography.labelMedium, color = p.muted)
                        selectedSimilar.take(5).forEach { near ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(ChipShape)
                                    .background(p.raised)
                                    .clickable { selectedId = near.paper.id }
                                    .padding(8.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(near.paper.title, style = MaterialTheme.typography.bodySmall, color = p.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    near.why?.let { MutedText(it, maxLines = 1) }
                                }
                                MonoBadge("${(near.score * 100).toInt()}%", color = p.blossom)
                            }
                        }
                    }
                }
            }
        }
    }

    // Tablet: map beside details; Phone: full map + bottom sheet on selection
    if (isTablet) {
        Row(modifier = Modifier.fillMaxSize()) {
            mapContent(Modifier.weight(1f).fillMaxHeight())
            if (selectedPoint != null) {
                VerticalDivider(color = p.line)
                Column(
                    modifier = Modifier
                        .width(340.dp)
                        .fillMaxHeight()
                        .background(p.panel)
                        .verticalScroll(rememberScrollState()),
                ) {
                    SelectedPaperCard(selectedPoint) { selectedId = null }
                }
            }
        }
    } else {
        Box(modifier = Modifier.fillMaxSize()) {
            mapContent(Modifier.fillMaxSize())
            if (selectedPoint != null) {
                ModalBottomSheet(
                    onDismissRequest = { selectedId = null },
                    containerColor = p.panel,
                    contentColor = p.text,
                    scrimColor = Color.Transparent,
                ) {
                    SelectedPaperCard(selectedPoint) { selectedId = null }
                    Spacer(Modifier.height(16.dp))
                }
            }
        }
    }

    // "Between" picker dialog
    if (showBetweenDialog && data != null) {
        var search by remember { mutableStateOf("") }
        val pickingA = betweenA == null
        val filtered = remember(search, data.points) {
            if (search.isBlank()) data.points.take(30)
            else data.points.filter { it.title.contains(search, ignoreCase = true) }.take(30)
        }
        AlertDialog(
            onDismissRequest = { showBetweenDialog = false },
            containerColor = p.panel,
            title = {
                Text(
                    if (pickingA) "Between: pick first paper" else "Between: pick destination",
                    color = p.text,
                )
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    betweenA?.let { a ->
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            MutedText("From: ${MapMath.shortTitle(a.title, 34)}")
                            Text(
                                "Change",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.blossom,
                                modifier = Modifier.clickable { betweenA = null },
                            )
                        }
                    }
                    OutlinedTextField(
                        value = search,
                        onValueChange = { search = it },
                        placeholder = { Text("Filter papers…") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    LazyColumn(modifier = Modifier.heightIn(max = 260.dp)) {
                        items(filtered, key = { it.id }) { pt ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        if (betweenA == null) {
                                            betweenA = pt
                                            search = ""
                                        } else {
                                            betweenB = pt
                                            showBetweenDialog = false
                                            val aId = betweenA!!.id
                                            val bId = pt.id
                                            scope.launch {
                                                betweenBusy = true
                                                try {
                                                    val raw = env.api.get(
                                                        "map/between",
                                                        mapOf("a" to aId.toString(), "b" to bId.toString(), "limit" to "6"),
                                                    )
                                                    betweenResult = BetweenResponse.from(raw)
                                                } catch (e: Exception) {
                                                    env.showSnack(formatNetworkError(e, "Couldn't compute path"))
                                                } finally {
                                                    betweenBusy = false
                                                }
                                            }
                                        }
                                    }
                                    .padding(vertical = 7.dp),
                            ) {
                                Text(pt.title, style = MaterialTheme.typography.bodySmall, color = p.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                MutedText(listOfNotNull(pt.first, pt.year?.toString()).joinToString(" · "))
                            }
                            HorizontalDivider(color = p.line)
                        }
                    }
                }
            },
            confirmButton = {},
            dismissButton = {
                TextButton(onClick = { showBetweenDialog = false }) { Text("Cancel", color = p.muted) }
            },
        )
    }
}
