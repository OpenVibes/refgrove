package com.openvibes.refgrove

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Color as AndroidColor
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import android.view.WindowManager
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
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
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.io.File
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** Dark-page inversion matrix tuned to Refgrove forest ink. */
private val DarkPageMatrix = ColorMatrix(
    floatArrayOf(
        -0.86f, 0f, 0f, 0f, 232f,
        0f, -0.86f, 0f, 0f, 236f,
        0f, 0f, -0.86f, 0f, 231f,
        0f, 0f, 0f, 1f, 0f,
    )
)

private class PdfDocHolder(val file: File) {
    private val pfd: ParcelFileDescriptor = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
    private val renderer: PdfRenderer = PdfRenderer(pfd)
    private val mutex = Mutex()

    val pageCount: Int = renderer.pageCount
    val pageSizes: List<Pair<Int, Int>> = (0 until pageCount).map { idx ->
        renderer.openPage(idx).use { page -> page.width to page.height }
    }

    suspend fun renderPage(index: Int, targetWidthPx: Int): Bitmap? = withContext(Dispatchers.IO) {
        mutex.withLock {
            if (index !in 0 until pageCount) return@withLock null
            renderer.openPage(index).use { page ->
                val aspect = page.height.toFloat() / page.width.coerceAtLeast(1).toFloat()
                val w = targetWidthPx.coerceIn(240, 2400)
                val h = (w * aspect).toInt().coerceIn(240, 3400)
                val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                bmp.eraseColor(AndroidColor.rgb(246, 245, 239)) // warm paper #F6F5EF
                page.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                bmp
            }
        }
    }

    fun close() {
        runCatching { renderer.close() }
        runCatching { pfd.close() }
    }
}

@Composable
fun PdfReaderPane(
    paperId: Int,
    pdfUrl: String?,
    cacheKey: String? = null,
    starred: Boolean = false,
    sections: List<PaperSection> = emptyList(),
    initialPage: Int? = null,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    DisposableEffect(context) {
        val window = (context as? Activity)?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose { window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
    }

    var holder by remember { mutableStateOf<PdfDocHolder?>(null) }
    var loading by remember { mutableStateOf(true) }
    var fromCache by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    var darkPages by remember { mutableStateOf(env.store.darkPages) }
    var zoom by remember { mutableFloatStateOf(1f) }
    var pan by remember { mutableStateOf(Offset.Zero) }
    var showJumpDialog by remember { mutableStateOf(false) }
    var showSectionsMenu by remember { mutableStateOf(false) }

    val startPageIdx = remember(paperId, initialPage) {
        (initialPage?.minus(1) ?: env.store.lastReadPage(paperId)).coerceAtLeast(0)
    }
    val listState = rememberLazyListState(initialFirstVisibleItemIndex = startPageIdx)

    val currentPage by remember { derivedStateOf { listState.firstVisibleItemIndex } }
    LaunchedEffect(currentPage, paperId) {
        env.store.setLastReadPage(paperId, currentPage)
    }

    LaunchedEffect(initialPage, holder) {
        val target = initialPage ?: return@LaunchedEffect
        val doc = holder ?: return@LaunchedEffect
        val idx = (target - 1).coerceIn(0, (doc.pageCount - 1).coerceAtLeast(0))
        listState.scrollToItem(idx)
    }

    LaunchedEffect(paperId, pdfUrl, cacheKey) {
        holder?.close()
        holder = null
        loading = true
        error = ""
        fromCache = false
        try {
            val cached = env.store.offline.getPdf(paperId, cacheKey)
            val file = if (cached != null) {
                fromCache = true
                cached
            } else {
                val bytes = if (!pdfUrl.isNullOrBlank()) {
                    env.api.getBytesAbsolute(pdfUrl)
                } else {
                    env.api.getBytes("papers/$paperId/pdf")
                }
                env.store.offline.putPdf(paperId, cacheKey, bytes, pinned = starred)
            }
            val opened = withContext(Dispatchers.IO) { PdfDocHolder(file) }
            holder = opened
            val clamped = startPageIdx.coerceIn(0, (opened.pageCount - 1).coerceAtLeast(0))
            if (clamped > 0) listState.scrollToItem(clamped)
        } catch (e: Exception) {
            error = formatNetworkError(e, "Couldn't open PDF")
        } finally {
            loading = false
        }
    }

    DisposableEffect(Unit) {
        onDispose { holder?.close() }
    }

    Box(modifier = Modifier.fillMaxSize().background(p.ground)) {
        when {
            loading -> {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        CircularProgressIndicator(color = p.blossom)
                        MutedText("Opening PDF…")
                    }
                }
            }
            error.isNotEmpty() -> {
                Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                    EmptyBox(title = "PDF unavailable", detail = error)
                }
            }
            holder != null -> {
                val doc = holder!!
                val density = LocalDensity.current
                val renderScale = remember(zoom) {
                    when {
                        zoom > 2.2f -> 2.6f
                        zoom > 1.4f -> 1.9f
                        else -> 1.35f
                    }
                }

                BoxWithConstraints(
                    modifier = Modifier
                        .fillMaxSize()
                        .clipToBounds()
                        .pointerInput(Unit) {
                            awaitEachGesture {
                                awaitFirstDown(requireUnconsumed = false)
                                do {
                                    val event = awaitPointerEvent()
                                    val pointers = event.changes.count { it.pressed }
                                    if (pointers >= 2 || zoom > 1.05f) {
                                        val zoomChange = event.calculateZoom()
                                        val panChange = event.calculatePan()
                                        val nextZoom = (zoom * zoomChange).coerceIn(1f, 3.8f)
                                        if (zoomChange != 1f || zoom > 1.05f) {
                                            zoom = nextZoom
                                            pan = if (nextZoom <= 1.02f) {
                                                Offset.Zero
                                            } else {
                                                val maxX = size.width * (nextZoom - 1f) / 2f
                                                val maxY = size.height * (nextZoom - 1f) / 2f
                                                Offset(
                                                    (pan.x + panChange.x).coerceIn(-maxX, maxX),
                                                    (pan.y + panChange.y).coerceIn(-maxY, maxY),
                                                )
                                            }
                                            if (pointers >= 2) event.changes.forEach { it.consume() }
                                        }
                                    }
                                } while (event.changes.any { it.pressed })
                            }
                        },
                ) {
                    val baseWidthPx = with(density) { (maxWidth - 20.dp).toPx().toInt().coerceAtLeast(320) }
                    val targetWidthPx = (baseWidthPx * renderScale).toInt()

                    LazyColumn(
                        state = listState,
                        modifier = Modifier
                            .fillMaxSize()
                            .graphicsLayer(
                                scaleX = zoom,
                                scaleY = zoom,
                                translationX = pan.x,
                                translationY = pan.y,
                            ),
                        contentPadding = PaddingValues(start = 10.dp, end = 10.dp, top = 48.dp, bottom = 72.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(doc.pageCount, key = { idx -> "$paperId-${cacheKey.orEmpty()}-$idx" }) { idx ->
                            val (pw, ph) = doc.pageSizes[idx]
                            val aspect = pw.toFloat() / ph.coerceAtLeast(1).toFloat()
                            var bitmap by remember(paperId, cacheKey, idx, targetWidthPx) { mutableStateOf<Bitmap?>(null) }

                            LaunchedEffect(paperId, cacheKey, idx, targetWidthPx) {
                                bitmap = doc.renderPage(idx, targetWidthPx)
                            }

                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .aspectRatio(aspect)
                                    .clip(CardShape)
                                    .background(if (darkPages) Color(0xFF141A16) else p.paperBg)
                                    .border(1.dp, p.line, CardShape)
                                    .pointerInput(idx) {
                                        detectTapGestures(
                                            onDoubleTap = {
                                                if (zoom > 1.2f) {
                                                    zoom = 1f
                                                    pan = Offset.Zero
                                                } else {
                                                    zoom = 2.2f
                                                }
                                            },
                                        )
                                    },
                                contentAlignment = Alignment.Center,
                            ) {
                                val bmp = bitmap
                                if (bmp != null) {
                                    Image(
                                        bitmap = bmp.asImageBitmap(),
                                        contentDescription = "Page ${idx + 1}",
                                        contentScale = ContentScale.FillBounds,
                                        colorFilter = if (darkPages) ColorFilter.colorMatrix(DarkPageMatrix) else null,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                } else {
                                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = p.blossom)
                                }
                            }
                        }
                    }
                }

                // Top floating reader bar
                Row(
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (fromCache) {
                            MonoBadge("Cached", color = p.leaf, bg = p.panel)
                        }
                        if (sections.isNotEmpty()) {
                            Box {
                                Row(
                                    modifier = Modifier
                                        .clip(CardShape)
                                        .background(p.panel.copy(alpha = 0.94f))
                                        .border(1.dp, p.line, CardShape)
                                        .clickable { showSectionsMenu = true }
                                        .padding(horizontal = 10.dp, vertical = 6.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Icon(Icons.Outlined.List, "Sections", tint = p.blossom, modifier = Modifier.size(15.dp))
                                    Text("Sections", style = MaterialTheme.typography.labelMedium, color = p.text)
                                }
                                DropdownMenu(showSectionsMenu, { showSectionsMenu = false }) {
                                    sections.forEach { sec ->
                                        DropdownMenuItem(
                                            text = {
                                                Text(
                                                    if (sec.page != null) "${sec.title} (p. ${sec.page})" else sec.title,
                                                    maxLines = 1,
                                                )
                                            },
                                            onClick = {
                                                showSectionsMenu = false
                                                sec.page?.let { pg ->
                                                    val idx = (pg - 1).coerceIn(0, (doc.pageCount - 1).coerceAtLeast(0))
                                                    scope.launch { listState.scrollToItem(idx) }
                                                }
                                            },
                                        )
                                    }
                                }
                            }
                        }
                    }

                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (zoom > 1.05f) {
                            Row(
                                modifier = Modifier
                                    .clip(CardShape)
                                    .background(p.panel.copy(alpha = 0.94f))
                                    .border(1.dp, p.line, CardShape)
                                    .clickable { zoom = 1f; pan = Offset.Zero }
                                    .padding(horizontal = 9.dp, vertical = 6.dp),
                            ) {
                                Text(String.format(Locale.US, "%.1f×", zoom), style = MaterialTheme.typography.labelSmall, color = p.blossom)
                            }
                        }
                        Row(
                            modifier = Modifier
                                .clip(CardShape)
                                .background(p.panel.copy(alpha = 0.94f))
                                .border(1.dp, p.line, CardShape)
                                .clickable {
                                    darkPages = !darkPages
                                    env.store.darkPages = darkPages
                                }
                                .padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                if (darkPages) Icons.Outlined.LightMode else Icons.Outlined.DarkMode,
                                contentDescription = "Toggle dark pages",
                                tint = p.blossom,
                                modifier = Modifier.size(15.dp),
                            )
                            Text(
                                if (darkPages) "Paper" else "Dark",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.text,
                            )
                        }
                    }
                }

                // Bottom floating page pill (tap to jump)
                Row(
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .padding(bottom = 14.dp)
                        .clip(CardShape)
                        .background(p.panel.copy(alpha = 0.95f))
                        .border(1.dp, p.line, CardShape)
                        .clickable { showJumpDialog = true }
                        .padding(horizontal = 14.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        "Page ${currentPage + 1} / ${doc.pageCount}",
                        style = MaterialTheme.typography.labelSmall,
                        color = p.text,
                    )
                    Text("· Jump", style = MaterialTheme.typography.labelMedium, color = p.blossom)
                }
            }
        }
    }

    val total = holder?.pageCount ?: 0
    if (showJumpDialog && total > 0) {
        var pageInput by remember { mutableStateOf((currentPage + 1).toString()) }
        AlertDialog(
            onDismissRequest = { showJumpDialog = false },
            containerColor = p.panel,
            title = { Text("Jump to page", color = p.text) },
            text = {
                OutlinedTextField(
                    value = pageInput,
                    onValueChange = { pageInput = it.filter(Char::isDigit) },
                    label = { Text("Page (1–$total)") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    val target = (pageInput.toIntOrNull() ?: 1).coerceIn(1, total) - 1
                    showJumpDialog = false
                    scope.launch { listState.scrollToItem(target) }
                }) { Text("Go", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showJumpDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }
}
