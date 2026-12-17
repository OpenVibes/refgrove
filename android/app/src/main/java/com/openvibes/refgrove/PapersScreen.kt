package com.openvibes.refgrove

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray

@Composable
fun PapersScreen(
    initialQuery: String = "",
    initialTopicId: Int? = null,
    initialFieldId: Int? = null,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var query by remember(initialQuery) { mutableStateOf(initialQuery) }
    var searchMode by remember { mutableStateOf("words") } // words | meaning | text
    var sort by remember { mutableStateOf("added") }       // added | title | year | cited | relevance | read
    var statusFilter by remember { mutableStateOf<String?>(null) }
    var publishedFilter by remember { mutableStateOf<String?>(null) }
    var tagFilter by remember { mutableStateOf<String?>(null) }
    var fieldFilter by remember(initialFieldId) { mutableStateOf(initialFieldId) }
    var topicFilter by remember(initialTopicId) { mutableStateOf(initialTopicId) }
    var starredOnly by remember { mutableStateOf(false) }
    var mineOnly by remember { mutableStateOf(false) }
    var needsCheckOnly by remember { mutableStateOf(false) }
    var showFilters by remember { mutableStateOf(false) }
    var showSortMenu by remember { mutableStateOf(false) }

    var papers by remember { mutableStateOf<List<Paper>>(emptyList()) }
    var facets by remember { mutableStateOf(Facets()) }
    var total by remember { mutableIntStateOf(0) }
    var nextCursor by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var loadingMore by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    // Multi-select
    var selectedIds by remember { mutableStateOf<Set<Int>>(emptySet()) }
    var showTagDialog by remember { mutableStateOf(false) }
    var showStatusDialog by remember { mutableStateOf(false) }
    var showMoveDialog by remember { mutableStateOf(false) }
    var allTopics by remember { mutableStateOf<List<Topic>>(emptyList()) }

    fun buildParams(cursor: String? = null): Map<String, String> = buildMap {
        if (query.isNotBlank()) {
            put("q", query.trim())
            put("mode", searchMode)
        }
        fieldFilter?.let { put("field", it.toString()) }
        topicFilter?.let { put("topic", it.toString()) }
        statusFilter?.let { put("status", it) }
        publishedFilter?.let { put("published", it) }
        tagFilter?.let { put("tag", it) }
        if (starredOnly) put("starred", "1")
        if (mineOnly) put("mine", "1")
        if (needsCheckOnly) put("needs_check", "1")
        put("sort", if (query.isNotBlank() && sort == "added") "relevance" else sort)
        put("limit", "60")
        if (!cursor.isNullOrBlank()) put("cursor", cursor)
    }

    val isDefaultQuery = query.isBlank() && fieldFilter == null && topicFilter == null &&
        statusFilter == null && publishedFilter == null && tagFilter == null &&
        !starredOnly && !mineOnly && !needsCheckOnly && sort == "added"

    suspend fun load(append: Boolean = false) {
        if (append) {
            if (loadingMore || nextCursor.isNullOrBlank()) return
            loadingMore = true
        } else {
            if (papers.isEmpty()) loading = true
            error = ""
        }
        try {
            val raw = env.api.get("papers", buildParams(cursor = if (append) nextCursor else null))
            if (!append && isDefaultQuery) env.store.offline.putPapersList(raw)
            val resp = PapersResponse.from(raw)
            papers = if (append) (papers + resp.papers).distinctBy { it.id } else resp.papers
            facets = resp.facets
            total = resp.total
            nextCursor = resp.nextCursor
        } catch (e: Exception) {
            if (!append) {
                val cached = env.store.offline.getPapersList()
                if (cached != null) {
                    val resp = PapersResponse.from(cached)
                    papers = resp.papers.filter {
                        query.isBlank() || it.title.contains(query, ignoreCase = true) ||
                            it.authorsShort.contains(query, ignoreCase = true)
                    }
                    facets = resp.facets
                    total = papers.size
                    nextCursor = null
                } else {
                    error = formatNetworkError(e, "Couldn't load papers")
                }
            } else {
                env.showSnack(formatNetworkError(e, "Couldn't load more"))
            }
        } finally {
            loading = false
            loadingMore = false
        }
    }

    LaunchedEffect(
        query, searchMode, sort, statusFilter, publishedFilter, tagFilter,
        fieldFilter, topicFilter, starredOnly, mineOnly, needsCheckOnly, env.refreshTick,
    ) {
        if (query.isNotBlank()) delay(250)
        load(append = false)
    }

    LaunchedEffect(showMoveDialog) {
        if (showMoveDialog && allTopics.isEmpty()) {
            runCatching { allTopics = TopicsResponse.from(env.api.get("topics")).fields.flatMap { it.topics } }
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Multi-select action bar
        if (selectedIds.isNotEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(p.raised)
                    .border(0.5.dp, p.line)
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    IconButton(onClick = { selectedIds = emptySet() }) {
                        Icon(Icons.Outlined.Close, "Clear selection", tint = p.text)
                    }
                    Text("${selectedIds.size} selected", style = MaterialTheme.typography.titleSmall, color = p.blossom)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                    IconButton(onClick = {
                        env.openCite(CiteRequest(ids = selectedIds.toList(), label = "Cite ${selectedIds.size} papers"))
                    }) { Icon(Icons.Outlined.FormatQuote, "Cite", tint = p.text) }
                    IconButton(onClick = { showTagDialog = true }) {
                        Icon(Icons.Outlined.Label, "Tag", tint = p.text)
                    }
                    IconButton(onClick = { showStatusDialog = true }) {
                        Icon(Icons.Outlined.BookmarkBorder, "Status", tint = p.text)
                    }
                    IconButton(onClick = { showMoveDialog = true }) {
                        Icon(Icons.Outlined.DriveFileMove, "Move to topic", tint = p.text)
                    }
                    IconButton(onClick = {
                        val ids = selectedIds.toList()
                        selectedIds = emptySet()
                        scope.launch {
                            runCatching { env.api.post("papers/trash", json("ids" to JSONArray(ids))) }
                                .onSuccess { env.showSnack("Moved ${ids.size} to trash"); env.triggerRefresh() }
                                .onFailure { env.showSnack(formatNetworkError(it, "Couldn't trash papers")) }
                        }
                    }) { Icon(Icons.Outlined.DeleteOutline, "Trash", tint = p.coral) }
                }
            }
        }

        // Search bar + mode selector + sort/filter buttons
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.panel)
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    modifier = Modifier.weight(1f),
                    placeholder = { Text("Search papers…", style = MaterialTheme.typography.bodyMedium) },
                    leadingIcon = { Icon(Icons.Outlined.Search, null, tint = p.muted, modifier = Modifier.size(18.dp)) },
                    trailingIcon = {
                        if (query.isNotEmpty()) {
                            IconButton(onClick = { query = "" }) {
                                Icon(Icons.Outlined.Close, "Clear", tint = p.muted, modifier = Modifier.size(18.dp))
                            }
                        }
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { scope.launch { load(false) } }),
                )
                Box {
                    IconButton(onClick = { showSortMenu = true }) {
                        Icon(Icons.Outlined.Sort, "Sort", tint = p.text)
                    }
                    DropdownMenu(showSortMenu, { showSortMenu = false }) {
                        listOf(
                            "added" to "Recently added",
                            "title" to "Title",
                            "year" to "Year",
                            "cited" to "Most cited",
                            "relevance" to "Relevance",
                            "read" to "Reading status",
                        ).forEach { (key, label) ->
                            DropdownMenuItem(
                                text = { Text(label, color = if (sort == key) p.blossom else p.text) },
                                onClick = { sort = key; showSortMenu = false },
                            )
                        }
                    }
                }
                IconButton(onClick = { showFilters = !showFilters }) {
                    Icon(
                        Icons.Outlined.FilterList,
                        "Filters",
                        tint = if (showFilters || statusFilter != null || publishedFilter != null || starredOnly || mineOnly || needsCheckOnly || tagFilter != null) p.blossom else p.text,
                    )
                }
            }

            // Three search modes
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("words" to "Words", "meaning" to "Meaning", "text" to "Inside PDF").forEach { (m, label) ->
                        FilterPill(label = label, selected = searchMode == m, onClick = { searchMode = m })
                    }
                }
                Text("$total", style = MaterialTheme.typography.labelSmall, color = p.muted)
            }

            if (showFilters) {
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    FilterPill("Starred", starredOnly, onClick = { starredOnly = !starredOnly })
                    FilterPill("Yours", mineOnly, onClick = { mineOnly = !mineOnly })
                    FilterPill("Check title", needsCheckOnly, onClick = { needsCheckOnly = !needsCheckOnly })
                    FilterPill("Published", publishedFilter == "published", onClick = {
                        publishedFilter = if (publishedFilter == "published") null else "published"
                    })
                    FilterPill("Preprint", publishedFilter == "preprint", onClick = {
                        publishedFilter = if (publishedFilter == "preprint") null else "preprint"
                    })
                    listOf("to_read", "reading", "read").forEach { st ->
                        FilterPill(formatStatusLabel(st), statusFilter == st, onClick = {
                            statusFilter = if (statusFilter == st) null else st
                        })
                    }
                }
                if (facets.tags.isNotEmpty()) {
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        facets.tags.entries.take(12).forEach { (tag, cnt) ->
                            FilterPill("#$tag ($cnt)", tagFilter == tag, onClick = {
                                tagFilter = if (tagFilter == tag) null else tag
                            })
                        }
                    }
                }
            }
        }
        HorizontalDivider(color = p.line)

        when {
            loading && papers.isEmpty() -> {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = p.blossom)
                }
            }
            error.isNotEmpty() && papers.isEmpty() -> {
                Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                    EmptyBox("Papers unavailable", error, "Retry") { scope.launch { load(false) } }
                }
            }
            papers.isEmpty() -> {
                Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                    EmptyBox(
                        title = if (query.isBlank()) "No papers match" else "No results for \"$query\"",
                        detail = if (query.isBlank()) "Clear filters or add PDFs to your library." else "Try switching search mode to Meaning or Inside PDF.",
                        actionLabel = if (query.isBlank()) "Add papers" else "Clear search",
                        onAction = {
                            if (query.isBlank()) env.navigate(Route.Add)
                            else {
                                query = ""
                                statusFilter = null
                                publishedFilter = null
                                tagFilter = null
                                starredOnly = false
                                mineOnly = false
                                needsCheckOnly = false
                            }
                        },
                    )
                }
            }
            else -> {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    items(papers, key = { it.id }) { paper ->
                        val isSel = paper.id in selectedIds
                        PaperRowCard(
                            paper = paper,
                            selected = isSel,
                            onClick = {
                                if (selectedIds.isNotEmpty()) {
                                    selectedIds = if (isSel) selectedIds - paper.id else selectedIds + paper.id
                                } else {
                                    env.openPaper(paper.id, false, null)
                                }
                            },
                            onLongClick = {
                                selectedIds = if (isSel) selectedIds - paper.id else selectedIds + paper.id
                            },
                            onHitClick = { page -> env.openPaper(paper.id, true, page) },
                        )
                    }
                    if (!nextCursor.isNullOrBlank()) {
                        item {
                            Box(Modifier.fillMaxWidth().padding(vertical = 8.dp), contentAlignment = Alignment.Center) {
                                if (loadingMore) {
                                    CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = p.blossom)
                                } else {
                                    TextButton(onClick = { scope.launch { load(append = true) } }) {
                                        Text("Load more", color = p.blossom)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Batch tag dialog
    if (showTagDialog) {
        var tagInput by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showTagDialog = false },
            containerColor = p.panel,
            title = { Text("Add tag to ${selectedIds.size} papers", color = p.text) },
            text = {
                OutlinedTextField(value = tagInput, onValueChange = { tagInput = it }, label = { Text("Tag name") }, singleLine = true)
            },
            confirmButton = {
                TextButton(onClick = {
                    val t = tagInput.trim()
                    val ids = selectedIds.toList()
                    showTagDialog = false
                    if (t.isNotEmpty()) {
                        scope.launch {
                            runCatching {
                                env.api.post(
                                    "papers/batch",
                                    json("ids" to JSONArray(ids), "set" to json("add_tags" to JSONArray(listOf(t)))),
                                )
                            }.onSuccess { selectedIds = emptySet(); env.showSnack("Tagged #$t"); env.triggerRefresh() }
                                .onFailure { env.showSnack(formatNetworkError(it)) }
                        }
                    }
                }) { Text("Apply", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showTagDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    // Batch status dialog
    if (showStatusDialog) {
        AlertDialog(
            onDismissRequest = { showStatusDialog = false },
            containerColor = p.panel,
            title = { Text("Set status", color = p.text) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    listOf("none", "to_read", "reading", "read").forEach { st ->
                        TextButton(
                            onClick = {
                                val ids = selectedIds.toList()
                                showStatusDialog = false
                                scope.launch {
                                    runCatching {
                                        env.api.post("papers/batch", json("ids" to JSONArray(ids), "set" to json("status" to st)))
                                    }.onSuccess { selectedIds = emptySet(); env.triggerRefresh() }
                                        .onFailure { env.showSnack(formatNetworkError(it)) }
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text(formatStatusLabel(st), color = p.text) }
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { showStatusDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    // Batch move to topic dialog
    if (showMoveDialog) {
        AlertDialog(
            onDismissRequest = { showMoveDialog = false },
            containerColor = p.panel,
            title = { Text("Move ${selectedIds.size} papers to topic", color = p.text) },
            text = {
                LazyColumn(modifier = Modifier.heightIn(max = 260.dp)) {
                    items(allTopics, key = { it.id }) { t ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    val ids = selectedIds.toList()
                                    showMoveDialog = false
                                    scope.launch {
                                        runCatching {
                                            env.api.post("topics/${t.id}/papers", json("paper_ids" to JSONArray(ids)))
                                        }.onSuccess {
                                            selectedIds = emptySet()
                                            env.showSnack("Moved to ${t.name}")
                                            env.triggerRefresh()
                                        }.onFailure { env.showSnack(formatNetworkError(it)) }
                                    }
                                }
                                .padding(vertical = 10.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(t.name, color = p.text, style = MaterialTheme.typography.bodyMedium)
                            MonoBadge("${t.papers}")
                        }
                        HorizontalDivider(color = p.line)
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { showMoveDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun PaperRowCard(
    paper: Paper,
    selected: Boolean,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
    onHitClick: ((page: Int) -> Unit)? = null,
) {
    val p = LocalPalette.current
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(if (selected) p.blossomDim else p.panel)
            .border(1.dp, if (selected) p.blossom else p.line, CardShape)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick)
            .padding(11.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Top) {
            PaperCover(paper.coverUrl, width = 44.dp, height = 58.dp)
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.Top,
                ) {
                    Text(
                        paper.title,
                        style = MaterialTheme.typography.titleMedium,
                        color = p.text,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (paper.starred) {
                        Icon(Icons.Outlined.Star, "Starred", tint = p.amber, modifier = Modifier.size(16.dp).padding(start = 4.dp))
                    }
                }
                val meta = listOfNotNull(
                    paper.authorsShort.takeIf { it.isNotBlank() },
                    paper.venue,
                    paper.year?.toString(),
                ).joinToString(" · ")
                if (meta.isNotEmpty()) MutedText(meta, maxLines = 1)

                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (paper.stage != "ready") {
                        MonoBadge(
                            formatStageLabel(paper.stage),
                            color = if (paper.stage == "failed") p.coral else p.blossom,
                        )
                    }
                    if (paper.needsCheck) MonoBadge("check title", color = p.amber)
                    if (!paper.doi.isNullOrBlank()) MonoBadge("DOI")
                    if (paper.published == "preprint") MonoBadge("preprint", color = p.amber)
                    if (paper.mine) MonoBadge("yours", color = p.blossom)
                    if (paper.status != "none") MonoBadge(formatStatusLabel(paper.status), color = p.leaf)
                    val linksTotal = paper.cites + paper.citedBy
                    if (linksTotal > 0) MonoBadge("$linksTotal links")
                }
            }
        }

        if (paper.hits.isNotEmpty()) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                paper.hits.take(3).forEach { hit ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(ChipShape)
                            .background(p.raised)
                            .clickable { onHitClick?.invoke(hit.page) }
                            .padding(8.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        MonoBadge("p.${hit.page}", color = p.blossom)
                        Text(
                            highlightMarks(hit.text, hit.marks, p.blossom),
                            style = MaterialTheme.typography.bodySmall,
                            color = p.text,
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}
