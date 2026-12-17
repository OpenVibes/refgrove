package com.openvibes.refgrove

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable
fun MissingScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var items by remember { mutableStateOf<List<MissingPaper>>(emptyList()) }
    var total by remember { mutableIntStateOf(0) }
    var nextCursor by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var busyKeys by remember { mutableStateOf<Set<String>>(emptySet()) }
    var error by remember { mutableStateOf("") }

    suspend fun load(append: Boolean = false) {
        if (!append && items.isEmpty()) loading = true
        error = ""
        try {
            val params = buildMap {
                put("min", "2")
                put("limit", "60")
                if (append && !nextCursor.isNullOrBlank()) put("cursor", nextCursor!!)
            }
            val resp = MissingResponse.from(env.api.get("missing", params))
            items = if (append) (items + resp.missing).distinctBy { it.key } else resp.missing
            total = resp.total
            nextCursor = resp.nextCursor
        } catch (e: Exception) {
            if (!append) error = formatNetworkError(e, "Couldn't load missing papers")
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load(false) }

    if (loading && items.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = p.blossom)
        }
        return
    }
    if (error.isNotEmpty() && items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Missing papers unavailable", error, "Retry") { scope.launch { load(false) } }
        }
        return
    }
    if (items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox(
                title = "Nothing missing",
                detail = "Works cited by two or more of your papers that aren't in your library show up here.",
            )
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            SectionHeader("Most cited outside your library ($total)")
        }
        items(items, key = { it.key }) { item ->
            val isBusy = item.key in busyKeys
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.Top,
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(item.title, style = MaterialTheme.typography.titleMedium, color = p.text)
                        val meta = listOfNotNull(item.authorsShort, item.venue, item.year?.toString()).joinToString(" · ")
                        if (meta.isNotEmpty()) MutedText(meta, maxLines = 2)
                    }
                    Spacer(Modifier.width(8.dp))
                    MonoBadge("×${item.count}", color = p.blossom)
                }

                if (item.citedBy.isNotEmpty()) {
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        item.citedBy.forEach { citing ->
                            FilterPill(
                                label = MapMath.shortTitle(citing.title, 26),
                                selected = false,
                                onClick = { env.openPaper(citing.id, false, null) },
                            )
                        }
                    }
                }

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            busyKeys = busyKeys + item.key
                            scope.launch {
                                try {
                                    env.api.post("missing/${item.key}/get")
                                    env.showSnack("Downloading open copy…")
                                    items = items.filterNot { it.key == item.key }
                                    env.triggerRefresh()
                                } catch (e: ApiError) {
                                    if (e.code == 409) {
                                        val url = e.body?.optStr("url") ?: item.url
                                        env.showSnack("No legal open PDF found")
                                        if (!url.isNullOrBlank()) openExternalUrl(context, url)
                                    } else {
                                        env.showSnack(formatNetworkError(e))
                                    }
                                } catch (e: Exception) {
                                    env.showSnack(formatNetworkError(e))
                                } finally {
                                    busyKeys = busyKeys - item.key
                                }
                            }
                        },
                        enabled = !isBusy,
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                    ) {
                        Text(if (isBusy) "Fetching…" else "Get it")
                    }

                    if (!item.url.isNullOrBlank()) {
                        OutlinedButton(
                            onClick = { openExternalUrl(context, item.url) },
                            shape = CardShape,
                            border = BorderStroke(1.dp, p.line),
                        ) {
                            Text("Open link", color = p.text)
                        }
                    }

                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                runCatching { env.api.post("missing/${item.key}/dismiss") }
                                    .onSuccess {
                                        items = items.filterNot { it.key == item.key }
                                        total = (total - 1).coerceAtLeast(0)
                                    }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        },
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Text("Dismiss", color = p.muted)
                    }
                }
            }
        }
        if (!nextCursor.isNullOrBlank()) {
            item {
                Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                    TextButton(onClick = { scope.launch { load(true) } }) {
                        Text("Load more", color = p.blossom)
                    }
                }
            }
        }
    }
}
