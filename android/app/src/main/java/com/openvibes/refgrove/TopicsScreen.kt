package com.openvibes.refgrove

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray

@Composable
fun TopicsScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var fields by remember { mutableStateOf<List<Field>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var editingField by remember { mutableStateOf<Field?>(null) }

    suspend fun load() {
        if (fields.isEmpty()) loading = true
        error = ""
        try {
            val raw = env.api.get("topics")
            env.store.offline.putTopics(raw)
            fields = TopicsResponse.from(raw).fields
        } catch (e: Exception) {
            val cached = env.store.offline.getTopics()
            if (cached != null) {
                fields = TopicsResponse.from(cached).fields
            } else {
                error = formatNetworkError(e, "Couldn't load topics")
            }
        } finally {
            loading = false
        }
    }

    LaunchedEffect(env.refreshTick, env.mapVersionTick) { load() }

    if (loading && fields.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = p.blossom)
        }
        return
    }

    if (error.isNotEmpty() && fields.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Topics unavailable", error, "Retry") { scope.launch { load() } }
        }
        return
    }

    if (fields.isEmpty()) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox(
                title = "No topics yet",
                detail = "Add a few papers and Refgrove groups them into fields and topics automatically.",
                actionLabel = "Add papers",
                onAction = { env.navigate(Route.Add) },
            )
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        fields.forEach { field ->
            item(key = "field-${field.id}") {
                val fColor = parseHexColor(field.color, p.blossom)
                Row(
                    modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Box(Modifier.size(10.dp).clip(CircleShape).background(fColor))
                        Text(field.name, style = MaterialTheme.typography.titleLarge, color = p.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        MonoBadge("${field.papers}")
                    }
                    IconButton(onClick = { editingField = field }) {
                        Icon(Icons.Outlined.Edit, "Edit field", tint = p.muted, modifier = Modifier.size(18.dp))
                    }
                }
            }
            items(field.topics, key = { "topic-${it.id}" }) { topic ->
                val tColor = parseHexColor(topic.color, parseHexColor(field.color, p.blossom))
                Panel(onClick = { env.navigate(Route.TopicView(topic.id)) }) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.Top,
                    ) {
                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Box(Modifier.size(8.dp).clip(CircleShape).background(tColor))
                                Text(topic.name, style = MaterialTheme.typography.titleMedium, color = p.text)
                                if (topic.locked) {
                                    Icon(Icons.Outlined.Lock, "Pinned name", tint = p.muted, modifier = Modifier.size(13.dp))
                                }
                            }
                            if (!topic.about.isNullOrBlank()) {
                                MutedText(topic.about, maxLines = 2)
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                MonoBadge("${topic.papers} papers")
                                if (topic.yearMin != null && topic.yearMax != null) {
                                    MonoBadge(
                                        if (topic.yearMin == topic.yearMax) "${topic.yearMin}" else "${topic.yearMin}–${topic.yearMax}"
                                    )
                                }
                            }
                        }
                        if (topic.covers.isNotEmpty()) {
                            Spacer(Modifier.width(10.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                topic.covers.take(3).forEach { cover ->
                                    PaperCover(cover, width = 34.dp, height = 46.dp)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    editingField?.let { f ->
        var name by remember(f.id) { mutableStateOf(f.name) }
        var color by remember(f.id) { mutableStateOf(f.color) }
        AlertDialog(
            onDismissRequest = { editingField = null },
            containerColor = p.panel,
            title = { Text("Edit field", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Name") }, singleLine = true)
                    ColorPickerRow(selectedHex = color, onSelect = { color = it })
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val trimmed = name.trim()
                    if (trimmed.isNotEmpty()) {
                        editingField = null
                        scope.launch {
                            runCatching { env.api.patch("fields/${f.id}", json("name" to trimmed, "color" to color)) }
                                .onSuccess { load(); env.triggerRefresh() }
                                .onFailure { env.showSnack(formatNetworkError(it, "Couldn't update field")) }
                        }
                    }
                }) { Text("Save", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { editingField = null }) { Text("Cancel", color = p.muted) } },
        )
    }
}

@Composable
fun TopicDetailScreen(topicId: Int) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var detail by remember { mutableStateOf<TopicDetailResponse?>(null) }
    var allTopics by remember { mutableStateOf<List<Topic>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showEditDialog by remember { mutableStateOf(false) }
    var showMergeDialog by remember { mutableStateOf(false) }

    suspend fun load() {
        if (detail == null) loading = true
        error = ""
        try {
            detail = TopicDetailResponse.from(env.api.get("topics/$topicId"))
            runCatching {
                allTopics = TopicsResponse.from(env.api.get("topics")).fields.flatMap { it.topics }
            }
        } catch (e: Exception) {
            error = formatNetworkError(e, "Couldn't load topic")
        } finally {
            loading = false
        }
    }

    LaunchedEffect(topicId, env.refreshTick) { load() }

    if (loading && detail == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = p.blossom)
        }
        return
    }
    if (error.isNotEmpty() && detail == null) {
        Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
            EmptyBox("Topic unavailable", error, "Retry") { scope.launch { load() } }
        }
        return
    }

    val d = detail ?: return
    val topic = d.topic
    val tColor = parseHexColor(topic.color, p.blossom)

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.size(10.dp).clip(CircleShape).background(tColor))
                    d.field?.let { MutedText(it.name) }
                }
                Text(topic.name, style = MaterialTheme.typography.headlineMedium, color = p.text)
                if (!topic.about.isNullOrBlank()) {
                    Text(topic.about, style = MaterialTheme.typography.bodyMedium, color = p.text)
                }
                if (topic.keywords.isNotEmpty()) {
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        topic.keywords.forEach { kw -> MonoBadge(kw) }
                    }
                }
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = { env.navigate(Route.Ask(topicId = topic.id, scopeLabel = topic.name)) },
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                    ) {
                        Icon(Icons.Outlined.QuestionAnswer, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Ask topic")
                    }
                    OutlinedButton(
                        onClick = { env.openCite(CiteRequest(topicId = topic.id, label = "Cite ${topic.name}")) },
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Text("Cite", color = p.text)
                    }
                    OutlinedButton(
                        onClick = { showEditDialog = true },
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Text("Edit", color = p.text)
                    }
                    if (allTopics.size > 1) {
                        OutlinedButton(
                            onClick = { showMergeDialog = true },
                            shape = CardShape,
                            border = BorderStroke(1.dp, p.line),
                        ) {
                            Text("Merge", color = p.text)
                        }
                    }
                    if (topic.locked) {
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    runCatching { env.api.post("topics/${topic.id}/unlock") }
                                        .onSuccess { env.showSnack("Topic unlocked"); load() }
                                        .onFailure { env.showSnack(formatNetworkError(it)) }
                                }
                            },
                            shape = CardShape,
                            border = BorderStroke(1.dp, p.line),
                        ) {
                            Text("Unlock", color = p.muted)
                        }
                    }
                }
            }
        }

        if (d.near.isNotEmpty()) {
            item {
                SectionHeader("Nearby topics")
                Spacer(Modifier.height(6.dp))
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    d.near.forEach { nt ->
                        FilterPill(
                            label = "${nt.topic.name} (${nt.topic.papers})",
                            selected = false,
                            dotColor = parseHexColor(nt.topic.color, p.blossom),
                            onClick = { env.navigate(Route.TopicView(nt.topic.id)) },
                        )
                    }
                }
            }
        }

        item { SectionHeader("Papers (${d.papers.size})") }
        items(d.papers, key = { it.id }) { paper ->
            PaperRowCard(
                paper = paper,
                selected = false,
                onClick = { env.openPaper(paper.id, false, null) },
                onLongClick = {},
            )
        }
    }

    if (showEditDialog) {
        var name by remember(topic.id) { mutableStateOf(topic.name) }
        var about by remember(topic.id) { mutableStateOf(topic.about.orEmpty()) }
        var color by remember(topic.id) { mutableStateOf(topic.color) }
        AlertDialog(
            onDismissRequest = { showEditDialog = false },
            containerColor = p.panel,
            title = { Text("Edit topic", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Name") }, singleLine = true)
                    OutlinedTextField(value = about, onValueChange = { about = it }, label = { Text("One-line summary") }, maxLines = 3)
                    ColorPickerRow(selectedHex = color, onSelect = { color = it })
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val trimmed = name.trim()
                    if (trimmed.isNotEmpty()) {
                        showEditDialog = false
                        scope.launch {
                            runCatching {
                                env.api.patch(
                                    "topics/${topic.id}",
                                    json("name" to trimmed, "about" to about.trim().ifBlank { null }, "color" to color),
                                )
                            }.onSuccess { load(); env.triggerRefresh() }
                                .onFailure { env.showSnack(formatNetworkError(it, "Couldn't update topic")) }
                        }
                    }
                }) { Text("Save", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showEditDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    if (showMergeDialog) {
        val others = allTopics.filter { it.id != topic.id }
        AlertDialog(
            onDismissRequest = { showMergeDialog = false },
            containerColor = p.panel,
            title = { Text("Merge \"${topic.name}\" into…", color = p.text) },
            text = {
                LazyColumn(modifier = Modifier.heightIn(max = 260.dp)) {
                    items(others, key = { it.id }) { target ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    showMergeDialog = false
                                    scope.launch {
                                        runCatching {
                                            env.api.post(
                                                "topics/merge",
                                                json("ids" to JSONArray(listOf(topic.id, target.id)), "into" to target.id),
                                            )
                                        }.onSuccess {
                                            env.showSnack("Merged into ${target.name}")
                                            env.triggerRefresh()
                                            env.goBack()
                                        }.onFailure { env.showSnack(formatNetworkError(it, "Merge failed")) }
                                    }
                                }
                                .padding(vertical = 10.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(target.name, color = p.text, style = MaterialTheme.typography.bodyMedium)
                            MonoBadge("${target.papers}")
                        }
                        HorizontalDivider(color = p.line)
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { showMergeDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }
}

@Composable
fun ColorPickerRow(selectedHex: String, onSelect: (String) -> Unit) {
    val swatches = listOf(
        "#FF9DB0", "#7FC8F8", "#F2C14E", "#8FD694",
        "#C9A6FF", "#FF9F6B", "#5FD6C4", "#E6E08A",
        "#F58BD0", "#9DB2FF", "#B9C4A8", "#D9A07C",
    )
    Row(
        modifier = Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        swatches.forEach { hex ->
            val selected = hex.equals(selectedHex, ignoreCase = true)
            Box(
                modifier = Modifier
                    .size(28.dp)
                    .clip(CircleShape)
                    .background(parseHexColor(hex))
                    .border(if (selected) 2.5.dp else 1.dp, if (selected) Color.White else LocalPalette.current.line, CircleShape)
                    .clickable { onSelect(hex) }
            )
        }
    }
}
