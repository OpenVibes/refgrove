package com.openvibes.refgrove

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable
fun MoreHubScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current

    var home by remember { mutableStateOf<HomeResponse?>(null) }

    LaunchedEffect(env.refreshTick) {
        runCatching { home = HomeResponse.from(env.api.get("home")) }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        home?.counts?.let { c ->
            Panel {
                SectionHeader("Library overview")
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    StatCell("Papers", c.papers)
                    StatCell("Topics", c.topics)
                    StatCell("Links", c.links)
                    StatCell("Missing", c.missing)
                }
                if (c.needsCheck > 0 || c.failed > 0) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (c.needsCheck > 0) MonoBadge("${c.needsCheck} check title", color = p.amber)
                        if (c.failed > 0) MonoBadge("${c.failed} failed", color = p.coral)
                    }
                }
            }
        }

        Panel(padding = 6.dp) {
            HubRow(
                icon = Icons.Outlined.AddCircleOutline,
                title = "Add papers",
                subtitle = "Upload PDFs, paste arXiv/DOI links, or copy gatherer",
                onClick = { env.navigate(Route.Add) },
            )
            HorizontalDivider(color = p.line)
            HubRow(
                icon = Icons.Outlined.FindInPage,
                title = "Missing papers",
                subtitle = home?.counts?.let { "${it.missing} cited works you don't have yet" } ?: "Most cited works outside your library",
                onClick = { env.navigate(Route.Missing) },
            )
            HorizontalDivider(color = p.line)
            HubRow(
                icon = Icons.Outlined.History,
                title = "Activity & undo",
                subtitle = "Recent changes with one-tap undo",
                onClick = { env.navigate(Route.Activity) },
            )
            HorizontalDivider(color = p.line)
            HubRow(
                icon = Icons.Outlined.DeleteOutline,
                title = "Trash",
                subtitle = "Kept for 30 days before permanent removal",
                onClick = { env.navigate(Route.Trash) },
            )
            HorizontalDivider(color = p.line)
            HubRow(
                icon = Icons.Outlined.Settings,
                title = "Settings",
                subtitle = "Server, account, sessions, API keys, lookups, engine, cache, theme",
                onClick = { env.navigate(Route.Settings(scrollToKeys = false)) },
            )
        }
    }
}

@Composable
private fun StatCell(label: String, value: Int) {
    val p = LocalPalette.current
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(value.toString(), style = MaterialTheme.typography.titleLarge, color = p.text)
        MutedText(label)
    }
}

@Composable
private fun HubRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(icon, null, tint = p.blossom, modifier = Modifier.size(22.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = p.text)
            MutedText(subtitle, maxLines = 1)
        }
        Icon(Icons.Outlined.ChevronRight, null, tint = p.muted, modifier = Modifier.size(18.dp))
    }
}

// ------------------------------------------------------------------ Activity + Undo

@Composable
fun ActivityScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var items by remember { mutableStateOf<List<ActivityItem>>(emptyList()) }
    var nextCursor by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    suspend fun load(append: Boolean = false) {
        if (!append && items.isEmpty()) loading = true
        error = ""
        try {
            val params = buildMap {
                put("limit", "50")
                if (append && !nextCursor.isNullOrBlank()) put("cursor", nextCursor!!)
            }
            val resp = ActivityResponse.from(env.api.get("activity", params))
            items = if (append) (items + resp.activity).distinctBy { it.id } else resp.activity
            nextCursor = resp.nextCursor
        } catch (e: Exception) {
            if (!append) error = formatNetworkError(e, "Couldn't load activity")
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load(false) }

    if (loading && items.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = p.blossom) }
        return
    }
    if (error.isNotEmpty() && items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Activity unavailable", error, "Retry") { scope.launch { load(false) } }
        }
        return
    }
    if (items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("No activity yet", "Additions, edits, topic merges, and deletions appear here.")
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        items(items, key = { it.id }) { item ->
            Panel(
                onClick = {
                    when {
                        item.paperId != null -> env.openPaper(item.paperId, false, null)
                        item.topicId != null -> env.navigate(Route.TopicView(item.topicId))
                    }
                },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.Top,
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(item.label.ifBlank { item.action }, style = MaterialTheme.typography.titleSmall, color = p.text)
                        MutedText("${item.who} via ${item.via} · ${formatWhen(item.at)}")
                    }
                    if (item.undone) {
                        MonoBadge("Undone", color = p.muted)
                    } else if (item.canUndo) {
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    runCatching { env.api.post("activity/${item.id}/undo") }
                                        .onSuccess {
                                            env.showSnack("Undone")
                                            load(false)
                                            env.triggerRefresh()
                                        }
                                        .onFailure { env.showSnack(formatNetworkError(it, "Undo failed")) }
                                }
                            },
                            shape = CardShape,
                            border = BorderStroke(1.dp, p.line),
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        ) {
                            Text("Undo", color = p.blossom, style = MaterialTheme.typography.labelMedium)
                        }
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

// ------------------------------------------------------------------ Trash

@Composable
fun TrashScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var items by remember { mutableStateOf<List<TrashItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var confirmEmpty by remember { mutableStateOf(false) }

    suspend fun load() {
        if (items.isEmpty()) loading = true
        error = ""
        try {
            items = env.api.get("trash").arr("items").mapObj(TrashItem::from)
        } catch (e: Exception) {
            error = formatNetworkError(e, "Couldn't load trash")
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick) { load() }

    if (loading && items.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = p.blossom) }
        return
    }
    if (error.isNotEmpty() && items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Trash unavailable", error, "Retry") { scope.launch { load() } }
        }
        return
    }
    if (items.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Trash is empty", "Trashed papers stay here for 30 days before they are removed.")
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            SectionHeader("${items.size} trashed") {
                TextButton(onClick = { confirmEmpty = true }) {
                    Text("Empty trash", color = p.coral)
                }
            }
        }
        items(items, key = { it.id }) { item ->
            Panel {
                Text(item.title, style = MaterialTheme.typography.titleMedium, color = p.text)
                MutedText("${if (item.files == 1) "1 file" else "${item.files} files"} · ${formatBytes(item.bytes)} · goes ${formatWhen(item.expiresAt)}")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            scope.launch {
                                runCatching { env.api.post("trash/${item.id}/restore") }
                                    .onSuccess {
                                        env.showSnack("Restored")
                                        items = items.filterNot { it.id == item.id }
                                        env.triggerRefresh()
                                    }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        },
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                    ) { Text("Restore") }
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                runCatching { env.api.delete("trash/${item.id}") }
                                    .onSuccess { items = items.filterNot { it.id == item.id } }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        },
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) { Text("Delete permanently", color = p.coral) }
                }
            }
        }
    }

    if (confirmEmpty) {
        AlertDialog(
            onDismissRequest = { confirmEmpty = false },
            containerColor = p.panel,
            title = { Text("Empty trash?", color = p.text) },
            text = { Text("All ${items.size} trashed papers will be permanently deleted.", color = p.muted) },
            confirmButton = {
                TextButton(onClick = {
                    confirmEmpty = false
                    scope.launch {
                        runCatching { env.api.delete("trash") }
                            .onSuccess { items = emptyList(); env.showSnack("Trash emptied") }
                            .onFailure { env.showSnack(formatNetworkError(it)) }
                    }
                }) { Text("Empty", color = p.coral) }
            },
            dismissButton = { TextButton(onClick = { confirmEmpty = false }) { Text("Cancel", color = p.muted) } },
        )
    }
}

// ------------------------------------------------------------------ Settings (Server, Account, Sessions, API Keys, Lookups, Engine, Storage, Theme)

@Composable
fun SettingsScreen(scrollToKeys: Boolean = false) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val scrollState = rememberScrollState()

    var settingsResp by remember { mutableStateOf<SettingsResponse?>(null) }
    var user by remember { mutableStateOf<User?>(null) }
    var sessions by remember { mutableStateOf<List<SessionInfo>>(emptyList()) }
    var keys by remember { mutableStateOf<List<ApiKeyInfo>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    var showNameDialog by remember { mutableStateOf(false) }
    var showPasswordDialog by remember { mutableStateOf(false) }
    var showNewKeyDialog by remember { mutableStateOf(false) }
    var createdKeyToken by remember { mutableStateOf<String?>(null) }
    var cacheBytes by remember { mutableLongStateOf(env.store.offline.cache.totalBytes()) }
    var cacheLimitMb by remember { mutableIntStateOf(env.store.offlineLimitMb) }

    suspend fun loadAll() {
        if (settingsResp == null) loading = true
        error = ""
        try {
            settingsResp = SettingsResponse.from(env.api.get("settings"))
            runCatching {
                val u = User.from(env.api.get("auth/me").obj("user"))
                user = u
                env.store.updateUser(u)
            }
            runCatching { sessions = env.api.get("auth/sessions").arr("sessions").mapObj(SessionInfo::from) }
            runCatching { keys = env.api.get("keys").arr("keys").mapObj(ApiKeyInfo::from) }
            cacheBytes = env.store.offline.cache.totalBytes()
        } catch (e: Exception) {
            error = formatNetworkError(e, "Couldn't load settings")
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick, env.engineState) { loadAll() }

    LaunchedEffect(scrollToKeys, loading) {
        if (scrollToKeys && !loading) {
            scrollState.animateScrollTo(scrollState.maxValue / 2)
        }
    }

    val liveEngine = env.engineState ?: settingsResp?.engine

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(scrollState)
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ErrorBanner(error)

        // 1. Server & Account
        Panel {
            SectionHeader("Server & account")
            Text(env.store.server, style = MaterialTheme.typography.labelSmall, color = p.text)
            Text(
                listOfNotNull(
                    (user?.name ?: env.store.userName).takeIf { it.isNotBlank() },
                    user?.email ?: env.store.email,
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium,
                color = p.muted,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = { showNameDialog = true },
                    shape = CardShape,
                    border = BorderStroke(1.dp, p.line),
                ) { Text("Edit name", color = p.text) }
                OutlinedButton(
                    onClick = { showPasswordDialog = true },
                    shape = CardShape,
                    border = BorderStroke(1.dp, p.line),
                ) { Text("Password", color = p.text) }
                OutlinedButton(
                    onClick = {
                        scope.launch {
                            runCatching { env.api.post("auth/logout") }
                            env.logout()
                        }
                    },
                    shape = CardShape,
                    border = BorderStroke(1.dp, p.line),
                ) { Text("Sign out", color = p.coral) }
            }
        }

        // 2. Theme
        Panel {
            SectionHeader("Appearance")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("system" to "System", "dark" to "Dark", "light" to "Light").forEach { (mode, label) ->
                    FilterPill(label = label, selected = env.themeMode == mode, onClick = { env.setTheme(mode) })
                }
            }
        }

        // 3. Online lookups & server switches
        settingsResp?.settings?.let { s ->
            var online by remember(s.online) { mutableStateOf(s.online) }
            var summaries by remember(s.summaries) { mutableStateOf(s.summaries) }
            var ocr by remember(s.ocr) { mutableStateOf(s.ocr) }

            Panel {
                SectionHeader("Library & lookups")
                SwitchRow(
                    title = "Online lookups",
                    subtitle = "Look up DOIs, venues, and citation counts via Crossref, OpenAlex, and arXiv (sends only titles/DOIs).",
                    checked = online,
                    onCheckedChange = { next ->
                        online = next
                        scope.launch {
                            runCatching { env.api.patch("settings", json("online" to next)) }
                                .onFailure { online = !next; env.showSnack(formatNetworkError(it)) }
                        }
                    },
                )
                HorizontalDivider(color = p.line)
                SwitchRow(
                    title = "Local summaries",
                    subtitle = "Generate one-sentence TL;DR and five structured fields locally.",
                    checked = summaries,
                    onCheckedChange = { next ->
                        summaries = next
                        scope.launch {
                            runCatching { env.api.patch("settings", json("summaries" to next)) }
                                .onFailure { summaries = !next; env.showSnack(formatNetworkError(it)) }
                        }
                    },
                )
                HorizontalDivider(color = p.line)
                SwitchRow(
                    title = "OCR scanned pages",
                    subtitle = "Run Tesseract locally on scanned or garbled PDFs.",
                    checked = ocr,
                    onCheckedChange = { next ->
                        ocr = next
                        scope.launch {
                            runCatching { env.api.patch("settings", json("ocr" to next)) }
                                .onFailure { ocr = !next; env.showSnack(formatNetworkError(it)) }
                        }
                    },
                )
            }
        }

        // 4. Engine state
        liveEngine?.let { eng ->
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    SectionHeader("Engine state")
                    MonoBadge("Queue: ${eng.queueRunning} running · ${eng.queueWaiting} waiting")
                }
                EngineRow("GROBID", eng.grobidReady, eng.grobidVersion ?: "offline")
                EngineRow("Ollama", eng.ollamaReady, if (eng.ollamaReady) "connected" else "offline")
                EngineRow("Embedder", eng.embedReady, eng.embedModel.ifBlank { "not set" })
                EngineRow("LLM", eng.llmReady, eng.llmModel.ifBlank { "not set" })
                EngineRow("OCR", eng.ocr, if (eng.ocr) "ready" else "unavailable")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                runCatching { env.api.post("map/regroup", json("names" to true)) }
                                    .onSuccess { env.showSnack("Regroup started") }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        },
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) { Text("Regroup map now", color = p.text) }
                    if (!eng.embedReady || !eng.llmReady) {
                        OutlinedButton(
                            onClick = {
                                val which = if (!eng.embedReady) "embed" else "llm"
                                scope.launch {
                                    runCatching { env.api.post("engine/pull", json("which" to which)) }
                                        .onSuccess { env.showSnack("Pulling $which model…") }
                                        .onFailure { env.showSnack(formatNetworkError(it)) }
                                }
                            },
                            shape = CardShape,
                            border = BorderStroke(1.dp, p.line),
                        ) { Text("Pull model", color = p.blossom) }
                    }
                }
            }
        }

        // 5. API Keys (AI / MCP / Gatherer access)
        Panel {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                SectionHeader("API keys (${keys.size})")
                Text(
                    "+ New key",
                    style = MaterialTheme.typography.labelMedium,
                    color = p.blossom,
                    modifier = Modifier.clickable { showNewKeyDialog = true },
                )
            }
            if (keys.isEmpty()) {
                MutedText("No API keys yet. Create keys for the gatherer or MCP agents.")
            } else {
                keys.forEach { k ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(ChipShape)
                            .background(p.raised)
                            .padding(9.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(k.name, style = MaterialTheme.typography.titleSmall, color = p.text)
                                MonoBadge(k.scope, color = p.blossom)
                            }
                            MutedText("${k.prefix}… · ${k.lastUsedAt?.let { "used ${formatWhen(it)}" } ?: "never used"}")
                        }
                        IconButton(onClick = {
                            scope.launch {
                                runCatching { env.api.delete("keys/${k.id}") }
                                    .onSuccess { keys = keys.filterNot { it.id == k.id }; env.showSnack("Key revoked") }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        }) { Icon(Icons.Outlined.DeleteOutline, "Revoke", tint = p.coral, modifier = Modifier.size(18.dp)) }
                    }
                }
            }
            MutedText("MCP endpoint: ${env.store.server}/mcp")
        }

        // 6. Active Sessions
        Panel {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                SectionHeader("Sessions (${sessions.size})")
                if (sessions.size > 1) {
                    Text(
                        "Sign out everywhere",
                        style = MaterialTheme.typography.labelMedium,
                        color = p.coral,
                        modifier = Modifier.clickable {
                            scope.launch {
                                runCatching { env.api.post("auth/logout-all") }
                                env.logout()
                            }
                        },
                    )
                }
            }
            sessions.forEach { s ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(ChipShape)
                        .background(p.raised)
                        .padding(9.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(s.name, style = MaterialTheme.typography.titleSmall, color = p.text)
                            if (s.current) MonoBadge("this device", color = p.leaf)
                        }
                        MutedText("Active ${formatWhen(s.lastUsedAt ?: s.createdAt)}")
                    }
                    if (!s.current) {
                        IconButton(onClick = {
                            scope.launch {
                                runCatching { env.api.delete("auth/sessions/${s.id}") }
                                    .onSuccess { sessions = sessions.filterNot { it.id == s.id } }
                                    .onFailure { env.showSnack(formatNetworkError(it)) }
                            }
                        }) { Icon(Icons.Outlined.Close, "Revoke session", tint = p.coral, modifier = Modifier.size(18.dp)) }
                    }
                }
            }
        }

        // 7. Storage (Server + Local Offline LRU 500 MB)
        Panel {
            SectionHeader("Storage & offline cache")
            settingsResp?.storage?.let { st ->
                MutedText("Server: ${st.papers} papers · ${st.files} files · ${formatBytes(st.pdfBytes)} PDFs · ${formatBytes(st.freeBytes)} free")
            }
            Text(
                "On this device: ${formatBytes(cacheBytes)} / $cacheLimitMb MB (${env.store.offline.cache.pdfCount()} cached PDFs)",
                style = MaterialTheme.typography.bodySmall,
                color = p.text,
            )
            Slider(
                value = cacheLimitMb.toFloat(),
                onValueChange = { cacheLimitMb = (it / 50f).toInt() * 50 },
                onValueChangeFinished = {
                    env.store.offlineLimitMb = cacheLimitMb
                    cacheBytes = env.store.offline.cache.totalBytes()
                },
                valueRange = 100f..2000f,
                colors = SliderDefaults.colors(thumbColor = p.blossom, activeTrackColor = p.blossom),
            )
            OutlinedButton(
                onClick = {
                    env.store.offline.clearAll()
                    cacheBytes = env.store.offline.cache.totalBytes()
                    env.showSnack("Offline cache cleared")
                },
                shape = CardShape,
                border = BorderStroke(1.dp, p.line),
            ) { Text("Clear offline cache", color = p.text) }
        }
    }

    // Dialogs
    if (showNameDialog) {
        var nameInput by remember { mutableStateOf(user?.name ?: env.store.userName) }
        AlertDialog(
            onDismissRequest = { showNameDialog = false },
            containerColor = p.panel,
            title = { Text("Edit name", color = p.text) },
            text = { OutlinedTextField(value = nameInput, onValueChange = { nameInput = it }, label = { Text("Name") }, singleLine = true) },
            confirmButton = {
                TextButton(onClick = {
                    showNameDialog = false
                    scope.launch {
                        runCatching { env.api.patch("auth/me", json("name" to nameInput.trim())) }
                            .onSuccess { loadAll(); env.showSnack("Name updated") }
                            .onFailure { env.showSnack(formatNetworkError(it)) }
                    }
                }) { Text("Save", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showNameDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    if (showPasswordDialog) {
        var cur by remember { mutableStateOf("") }
        var next by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showPasswordDialog = false },
            containerColor = p.panel,
            title = { Text("Change password", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = cur,
                        onValueChange = { cur = it },
                        label = { Text("Current password") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = next,
                        onValueChange = { next = it },
                        label = { Text("New password") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    showPasswordDialog = false
                    scope.launch {
                        runCatching { env.api.post("auth/password", json("current" to cur, "new" to next)) }
                            .onSuccess { res ->
                                res.optStr("token")?.let { env.store.updateToken(it) }
                                env.showSnack("Password updated")
                            }
                            .onFailure { env.showSnack(formatNetworkError(it, "Couldn't change password")) }
                    }
                }) { Text("Update", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showPasswordDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    if (showNewKeyDialog) {
        var keyName by remember { mutableStateOf("") }
        var scopeVal by remember { mutableStateOf("read") }
        AlertDialog(
            onDismissRequest = { showNewKeyDialog = false },
            containerColor = p.panel,
            title = { Text("Create API key", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(value = keyName, onValueChange = { keyName = it }, label = { Text("Name") }, singleLine = true)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("read", "full", "add").forEach { sc ->
                            FilterPill(sc, scopeVal == sc, onClick = { scopeVal = sc })
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val trimmed = keyName.trim()
                    if (trimmed.isNotEmpty()) {
                        showNewKeyDialog = false
                        scope.launch {
                            runCatching { env.api.post("keys", json("name" to trimmed, "scope" to scopeVal)) }
                                .onSuccess { res ->
                                    createdKeyToken = res.optStr("token")
                                    loadAll()
                                }
                                .onFailure { env.showSnack(formatNetworkError(it)) }
                        }
                    }
                }) { Text("Create", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showNewKeyDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    createdKeyToken?.let { tok ->
        AlertDialog(
            onDismissRequest = { createdKeyToken = null },
            containerColor = p.panel,
            title = { Text("Copy your new API key", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    MutedText("Shown once. Store it somewhere safe.")
                    Text(tok, style = MaterialTheme.typography.labelSmall, color = p.blossom)
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    copyToClipboard(context, "Refgrove API key", tok)
                    env.showSnack("API key copied")
                    createdKeyToken = null
                }) { Text("Copy & close", color = p.blossom) }
            },
        )
    }
}

@Composable
private fun SwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 10.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = p.text)
            MutedText(subtitle)
        }
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            colors = SwitchDefaults.colors(checkedThumbColor = p.onBlossom, checkedTrackColor = p.blossom),
        )
    }
}

@Composable
private fun EngineRow(label: String, ready: Boolean, detail: String) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = p.text)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            MutedText(detail, maxLines = 1)
            MonoBadge(if (ready) "ready" else "off", color = if (ready) p.leaf else p.amber)
        }
    }
}
