package com.openvibes.refgrove

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PaperScreen(
    paperId: Int,
    openPdfInitially: Boolean = false,
    initialPage: Int? = null,
    isTablet: Boolean = false,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var detail by remember { mutableStateOf<PaperDetail?>(null) }
    var similar by remember { mutableStateOf<List<NearPaper>>(emptyList()) }
    var links by remember { mutableStateOf<PaperLinksResponse?>(null) }
    var refs by remember { mutableStateOf<ReferencesResponse?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }

    var showPdfTab by remember(paperId, openPdfInitially) { mutableStateOf(openPdfInitially) }
    var activePdfUrl by remember(paperId) { mutableStateOf<String?>(null) }
    var activePdfKey by remember(paperId) { mutableStateOf<String?>(null) }
    var targetPage by remember(paperId, initialPage) { mutableStateOf(initialPage) }

    var showEditTitleDialog by remember { mutableStateOf(false) }
    var showNoteDialog by remember { mutableStateOf(false) }
    var showTagDialog by remember { mutableStateOf(false) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var showAllRefs by remember { mutableStateOf(false) }

    suspend fun load() {
        if (detail == null) loading = true
        error = ""
        try {
            val raw = env.api.get("papers/$paperId")
            env.store.offline.putPaperDetail(paperId, raw)
            val d = PaperDetail.from(raw)
            detail = d
            if (activePdfUrl == null) {
                val mainFile = d.files.find { it.main } ?: d.files.firstOrNull()
                activePdfUrl = mainFile?.pdfUrl ?: d.paper.pdfUrl
                activePdfKey = mainFile?.sha
            }
        } catch (e: Exception) {
            val cached = env.store.offline.getPaperDetail(paperId)
            if (cached != null) {
                val d = PaperDetail.from(cached)
                detail = d
                if (activePdfUrl == null) {
                    val mainFile = d.files.find { it.main } ?: d.files.firstOrNull()
                    activePdfUrl = mainFile?.pdfUrl ?: d.paper.pdfUrl
                    activePdfKey = mainFile?.sha
                }
            } else {
                error = formatNetworkError(e, "Couldn't load paper")
            }
        } finally {
            loading = false
        }

        // Secondary endpoints in parallel-friendly catch blocks
        runCatching { similar = env.api.get("papers/$paperId/similar", mapOf("limit" to "12")).arr("near").mapObj(NearPaper::from) }
        runCatching { links = PaperLinksResponse.from(env.api.get("papers/$paperId/links")) }
        runCatching { refs = ReferencesResponse.from(env.api.get("papers/$paperId/references")) }
    }

    LaunchedEffect(paperId, env.refreshTick) { load() }

    suspend fun patchPaper(body: JSONObject, snack: String? = null) {
        try {
            val res = env.api.patch("papers/$paperId", body)
            val updated = Paper.from(res.optObj("paper") ?: res)
            detail = detail?.copy(paper = updated)
            if (snack != null) env.showSnack(snack)
            env.triggerRefresh()
        } catch (e: Exception) {
            env.showSnack(formatNetworkError(e, "Couldn't update paper"))
        }
    }

    val d = detail
    val paper = d?.paper

    Column(modifier = Modifier.fillMaxSize().background(p.ground)) {
        // Top bar
        TopAppBar(
            colors = TopAppBarDefaults.topAppBarColors(containerColor = p.panel, titleContentColor = p.text),
            navigationIcon = {
                IconButton(onClick = env.goBack) {
                    Icon(Icons.Outlined.ArrowBack, "Back", tint = p.text)
                }
            },
            title = {
                Text(
                    paper?.title ?: "Paper",
                    style = MaterialTheme.typography.titleMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            },
            actions = {
                if (paper != null) {
                    IconButton(onClick = {
                        scope.launch { patchPaper(json("starred" to !paper.starred)) }
                    }) {
                        Icon(
                            if (paper.starred) Icons.Outlined.Star else Icons.Outlined.StarBorder,
                            "Star",
                            tint = if (paper.starred) p.amber else p.muted,
                        )
                    }
                    IconButton(onClick = {
                        env.openCite(CiteRequest(ids = listOf(paper.id), label = "Cite paper"))
                    }) {
                        Icon(Icons.Outlined.FormatQuote, "Cite", tint = p.text)
                    }
                    Box {
                        IconButton(onClick = { showMoreMenu = true }) {
                            Icon(Icons.Outlined.MoreVert, "More", tint = p.text)
                        }
                        DropdownMenu(showMoreMenu, { showMoreMenu = false }) {
                            DropdownMenuItem(
                                text = { Text("Show on map") },
                                onClick = {
                                    showMoreMenu = false
                                    env.navigate(Route.Map(focusPaperId = paper.id))
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Ask this paper") },
                                onClick = {
                                    showMoreMenu = false
                                    env.navigate(Route.Ask(paperId = paper.id, scopeLabel = paper.title))
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Edit title") },
                                onClick = { showMoreMenu = false; showEditTitleDialog = true },
                            )
                            DropdownMenuItem(
                                text = { Text(if (paper.mine) "Unmark as yours" else "Mark as yours") },
                                onClick = {
                                    showMoreMenu = false
                                    scope.launch { patchPaper(json("mine" to !paper.mine)) }
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Re-read & re-summarise") },
                                onClick = {
                                    showMoreMenu = false
                                    scope.launch {
                                        runCatching { env.api.post("papers/$paperId/again", json("step" to "all")) }
                                            .onSuccess { env.showSnack("Queued to re-process") }
                                            .onFailure { env.showSnack(formatNetworkError(it)) }
                                    }
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Move to trash", color = p.coral) },
                                onClick = {
                                    showMoreMenu = false
                                    scope.launch {
                                        runCatching { env.api.delete("papers/$paperId") }
                                            .onSuccess {
                                                env.showSnack("Moved to trash")
                                                env.triggerRefresh()
                                                env.goBack()
                                            }
                                            .onFailure { env.showSnack(formatNetworkError(it)) }
                                    }
                                },
                            )
                        }
                    }
                }
            },
        )

        // Phone segment switcher (Details | PDF)
        if (!isTablet && paper != null) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(p.panel)
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                FilterPill("Details", !showPdfTab, onClick = { showPdfTab = false })
                FilterPill("PDF (${paper.pages} p.)", showPdfTab, onClick = { showPdfTab = true })
            }
            HorizontalDivider(color = p.line)
        }

        if (loading && d == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = p.blossom)
            }
            return@Column
        }
        if (error.isNotEmpty() && d == null) {
            Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.Center) {
                EmptyBox("Paper unavailable", error, "Retry") { scope.launch { load() } }
            }
            return@Column
        }
        if (d == null || paper == null) return@Column

        @Composable
        fun DetailsPane(modifier: Modifier) {
            Column(
                modifier = modifier
                    .verticalScroll(rememberScrollState())
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                // Check-the-title banner with one-tap alternatives
                if (paper.needsCheck) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(CardShape)
                            .background(p.amber.copy(alpha = 0.14f))
                            .border(1.dp, p.amber.copy(alpha = 0.45f), CardShape)
                            .padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text("Check the title", style = MaterialTheme.typography.titleSmall, color = p.amber)
                        MutedText("Title came from ${paper.titleSource} (${(paper.titleConfidence * 100).toInt()}% confidence). Pick an option or type your own:")
                        paper.titleOptions.forEach { opt ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(ChipShape)
                                    .background(p.panel)
                                    .border(1.dp, p.line, ChipShape)
                                    .clickable { scope.launch { patchPaper(json("title" to opt), "Title updated") } }
                                    .padding(8.dp),
                            ) {
                                Text(opt, style = MaterialTheme.typography.bodySmall, color = p.text)
                            }
                        }
                        TextButton(onClick = { showEditTitleDialog = true }) {
                            Text("Edit title manually", color = p.blossom)
                        }
                    }
                }

                // Header panel
                Panel {
                    Text(
                        paper.title,
                        style = MaterialTheme.typography.headlineMedium.copy(fontFamily = SerifFont),
                        color = p.text,
                    )
                    if (paper.authors.isNotEmpty()) {
                        Text(
                            paper.authors.joinToString(", ") { it.name },
                            style = MaterialTheme.typography.bodyMedium,
                            color = p.muted,
                        )
                    } else if (paper.authorsShort.isNotBlank()) {
                        MutedText(paper.authorsShort)
                    }
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        paper.venue?.let { MonoBadge(it) }
                        paper.year?.let { MonoBadge(it.toString()) }
                        if (paper.published == "preprint") MonoBadge("preprint", color = p.amber)
                        if (paper.mine) MonoBadge("yours", color = p.blossom)
                        paper.worldCitations?.let { MonoBadge("$it world cites") }
                        paper.topic?.let { t ->
                            FilterPill(
                                label = t.name,
                                selected = false,
                                dotColor = parseHexColor(t.color, p.blossom),
                                onClick = { env.navigate(Route.TopicView(t.id)) },
                            )
                        }
                    }

                    // Status selector
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("none", "to_read", "reading", "read").forEach { st ->
                            FilterPill(
                                label = formatStatusLabel(st),
                                selected = paper.status == st,
                                onClick = { scope.launch { patchPaper(json("status" to st)) } },
                            )
                        }
                    }

                    if (!isTablet) {
                        Button(
                            onClick = { showPdfTab = true },
                            modifier = Modifier.fillMaxWidth(),
                            shape = CardShape,
                            colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                        ) {
                            Icon(Icons.Outlined.PictureAsPdf, null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Text("Read PDF (${paper.pages} pages)")
                        }
                    }
                }

                // One sentence + five structured fields
                val sum = d.summary
                if (!paper.tldr.isNullOrBlank() || (sum != null && !sum.isEmpty) || !paper.abstractText.isNullOrBlank()) {
                    Panel {
                        SectionHeader("Summary")
                        if (!paper.tldr.isNullOrBlank()) {
                            Text(paper.tldr, style = MaterialTheme.typography.bodyLarge, color = p.text)
                        }
                        if (sum != null && !sum.isEmpty) {
                            listOf(
                                "Problem" to sum.problem,
                                "Approach" to sum.approach,
                                "Data" to sum.data,
                                "Findings" to sum.findings,
                                "Limits" to sum.limits,
                            ).forEach { (label, value) ->
                                if (!value.isNullOrBlank()) {
                                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Text(label, style = MaterialTheme.typography.labelMedium, color = p.blossom)
                                        Text(value, style = MaterialTheme.typography.bodyMedium, color = p.text)
                                    }
                                }
                            }
                        } else if (!paper.abstractText.isNullOrBlank()) {
                            MutedText("Abstract")
                            Text(paper.abstractText, style = MaterialTheme.typography.bodyMedium, color = p.text)
                        }
                    }
                }

                // External links & published version
                if (paper.links.isNotEmpty() || paper.publishedVersion != null) {
                    Panel {
                        SectionHeader("Links")
                        paper.publishedVersion?.let { pv ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(ChipShape)
                                    .background(p.leaf.copy(alpha = 0.12f))
                                    .border(1.dp, p.leaf.copy(alpha = 0.4f), ChipShape)
                                    .clickable { pv.url?.let { openExternalUrl(context, it) } }
                                    .padding(8.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text("Published version available", style = MaterialTheme.typography.labelMedium, color = p.leaf)
                                    MutedText(listOfNotNull(pv.venue, pv.year?.toString(), pv.doi).joinToString(" · "))
                                }
                                Icon(Icons.Outlined.OpenInNew, null, tint = p.leaf, modifier = Modifier.size(16.dp))
                            }
                        }
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            paper.links.forEach { link ->
                                FilterPill(
                                    label = link.label.ifBlank { link.kind.uppercase() },
                                    selected = false,
                                    onClick = { openExternalUrl(context, link.url) },
                                )
                            }
                        }
                    }
                }

                // Similar with reasons
                if (similar.isNotEmpty()) {
                    Panel {
                        SectionHeader("Similar papers (${similar.size})")
                        similar.forEach { near ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(ChipShape)
                                    .background(p.raised)
                                    .clickable { env.openPaper(near.paper.id, false, null) }
                                    .padding(9.dp),
                                verticalArrangement = Arrangement.spacedBy(3.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        near.paper.title,
                                        style = MaterialTheme.typography.titleSmall,
                                        color = p.text,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f),
                                    )
                                    Spacer(Modifier.width(8.dp))
                                    MonoBadge("${(near.score * 100).toInt()}%", color = p.blossom)
                                }
                                val reason = near.why ?: buildString {
                                    if (near.sharedReferences > 0) append("Shares ${near.sharedReferences} references")
                                    if (near.linked != null) {
                                        if (isNotEmpty()) append(" · ")
                                        append(if (near.linked == "cites") "cites" else "cited by")
                                    }
                                }
                                if (reason.isNotBlank()) MutedText(reason)
                            }
                        }
                    }
                }

                // Cites & Cited by inside library
                links?.let { l ->
                    if (l.cites.isNotEmpty() || l.citedBy.isNotEmpty()) {
                        Panel {
                            SectionHeader("Links in your library")
                            if (l.cites.isNotEmpty()) {
                                Text("Cites (${l.cites.size})", style = MaterialTheme.typography.labelMedium, color = p.leaf)
                                l.cites.forEach { b ->
                                    Text(
                                        "${b.title} (${b.year ?: "—"})",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = p.text,
                                        modifier = Modifier.fillMaxWidth().clickable { env.openPaper(b.id, false, null) }.padding(vertical = 3.dp),
                                    )
                                }
                            }
                            if (l.citedBy.isNotEmpty()) {
                                Text("Cited by (${l.citedBy.size})", style = MaterialTheme.typography.labelMedium, color = p.blossom)
                                l.citedBy.forEach { b ->
                                    Text(
                                        "${b.title} (${b.year ?: "—"})",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = p.text,
                                        modifier = Modifier.fillMaxWidth().clickable { env.openPaper(b.id, false, null) }.padding(vertical = 3.dp),
                                    )
                                }
                            }
                        }
                    }
                }

                // References as links
                refs?.let { r ->
                    if (r.references.isNotEmpty()) {
                        Panel {
                            SectionHeader("References (${r.inLibrary} in library · ${r.total} total)")
                            val shown = if (showAllRefs) r.references else r.references.take(15)
                            shown.forEach { ref ->
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(ChipShape)
                                        .background(p.raised)
                                        .clickable {
                                            when {
                                                ref.paperId != null -> env.openPaper(ref.paperId, false, null)
                                                !ref.url.isNullOrBlank() -> openExternalUrl(context, ref.url)
                                                !ref.doi.isNullOrBlank() -> openExternalUrl(context, "https://doi.org/${ref.doi}")
                                                !ref.arxivId.isNullOrBlank() -> openExternalUrl(context, "https://arxiv.org/abs/${ref.arxivId}")
                                                else -> {
                                                    val q = android.net.Uri.encode(ref.title ?: ref.raw)
                                                    openExternalUrl(context, "https://scholar.google.com/scholar?q=$q")
                                                }
                                            }
                                        }
                                        .padding(8.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.Top,
                                ) {
                                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Text(
                                            "[${ref.n}] ${ref.title ?: ref.raw}",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = if (ref.paperId != null) p.blossom else p.text,
                                            maxLines = 3,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                        val sub = listOfNotNull(ref.authorsShort, ref.venue, ref.year?.toString()).joinToString(" · ")
                                        if (sub.isNotEmpty()) MutedText(sub, maxLines = 1)
                                    }
                                    Spacer(Modifier.width(6.dp))
                                    when {
                                        ref.paperId != null -> MonoBadge("In library", color = p.leaf)
                                        !ref.missingKey.isNullOrBlank() -> {
                                            Text(
                                                "Get it",
                                                style = MaterialTheme.typography.labelMedium,
                                                color = p.blossom,
                                                modifier = Modifier
                                                    .clip(ChipShape)
                                                    .background(p.blossomDim)
                                                    .clickable {
                                                        scope.launch {
                                                            try {
                                                                env.api.post("missing/${ref.missingKey}/get")
                                                                env.showSnack("Downloading open copy…")
                                                            } catch (e: ApiError) {
                                                                if (e.code == 409) {
                                                                    env.showSnack("No open copy found")
                                                                    e.body?.optStr("url")?.let { openExternalUrl(context, it) }
                                                                } else {
                                                                    env.showSnack(formatNetworkError(e))
                                                                }
                                                            } catch (e: Exception) {
                                                                env.showSnack(formatNetworkError(e))
                                                            }
                                                        }
                                                    }
                                                    .padding(horizontal = 7.dp, vertical = 3.dp),
                                            )
                                        }
                                        else -> Icon(Icons.Outlined.OpenInNew, null, tint = p.muted, modifier = Modifier.size(14.dp))
                                    }
                                }
                            }
                            if (r.references.size > 15 && !showAllRefs) {
                                TextButton(onClick = { showAllRefs = true }) {
                                    Text("Show all ${r.references.size} references", color = p.blossom)
                                }
                            }
                        }
                    }
                }

                // Notes
                Panel {
                    SectionHeader(
                        "Notes",
                        trailing = {
                            Text(
                                if (paper.note.isBlank()) "Add note" else "Edit",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.blossom,
                                modifier = Modifier.clickable { showNoteDialog = true },
                            )
                        },
                    )
                    if (paper.note.isBlank()) {
                        MutedText("No notes yet.")
                    } else {
                        Text(paper.note, style = MaterialTheme.typography.bodyMedium, color = p.text)
                    }
                }

                // Tags
                Panel {
                    SectionHeader(
                        "Tags",
                        trailing = {
                            Text(
                                "+ Add",
                                style = MaterialTheme.typography.labelMedium,
                                color = p.blossom,
                                modifier = Modifier.clickable { showTagDialog = true },
                            )
                        },
                    )
                    if (paper.tags.isEmpty()) {
                        MutedText("No tags.")
                    } else {
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            paper.tags.forEach { t ->
                                FilterPill(
                                    label = "#$t ×",
                                    selected = false,
                                    onClick = {
                                        val next = paper.tags - t
                                        scope.launch { patchPaper(json("tags" to JSONArray(next))) }
                                    },
                                )
                            }
                        }
                    }
                }

                // Files & where found
                Panel {
                    SectionHeader("Files (${d.files.size.coerceAtLeast(1)})")
                    if (d.files.isEmpty()) {
                        MutedText("${paper.fileName} · ${formatBytes(paper.bytes)}")
                    } else {
                        d.files.forEach { f ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(ChipShape)
                                    .background(p.raised)
                                    .clickable {
                                        activePdfUrl = f.pdfUrl ?: paper.pdfUrl
                                        activePdfKey = f.sha
                                        showPdfTab = true
                                    }
                                    .padding(9.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(f.name, style = MaterialTheme.typography.bodySmall, color = p.text, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    if (f.main) MonoBadge("main", color = p.leaf)
                                }
                                MutedText("${f.pages} pages · ${formatBytes(f.bytes)}")
                                f.found.forEach { orig ->
                                    MutedText("Found on ${orig.computer}: ${orig.path}", maxLines = 2)
                                }
                                if (d.files.size > 1) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                        if (!f.main) {
                                            Text(
                                                "Make main",
                                                style = MaterialTheme.typography.labelMedium,
                                                color = p.blossom,
                                                modifier = Modifier.clickable {
                                                    scope.launch {
                                                        runCatching { env.api.post("papers/$paperId/main-file", json("file_id" to f.id)) }
                                                            .onSuccess { load() }
                                                            .onFailure { env.showSnack(formatNetworkError(it)) }
                                                    }
                                                },
                                            )
                                        }
                                        Text(
                                            "Split out",
                                            style = MaterialTheme.typography.labelMedium,
                                            color = p.muted,
                                            modifier = Modifier.clickable {
                                                scope.launch {
                                                    runCatching { env.api.post("papers/$paperId/split", json("file_id" to f.id)) }
                                                        .onSuccess { env.showSnack("Split into new paper"); load(); env.triggerRefresh() }
                                                        .onFailure { env.showSnack(formatNetworkError(it)) }
                                                }
                                            },
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        if (isTablet) {
            Row(modifier = Modifier.fillMaxSize()) {
                Box(modifier = Modifier.weight(1.1f).fillMaxHeight()) {
                    PdfReaderPane(
                        paperId = paperId,
                        pdfUrl = activePdfUrl ?: paper.pdfUrl,
                        cacheKey = activePdfKey,
                        starred = paper.starred,
                        sections = d.sections,
                        initialPage = targetPage,
                    )
                }
                VerticalDivider(color = p.line)
                DetailsPane(Modifier.weight(0.9f).fillMaxHeight())
            }
        } else if (showPdfTab) {
            Box(modifier = Modifier.fillMaxSize()) {
                PdfReaderPane(
                    paperId = paperId,
                    pdfUrl = activePdfUrl ?: paper.pdfUrl,
                    cacheKey = activePdfKey,
                    starred = paper.starred,
                    sections = d.sections,
                    initialPage = targetPage,
                )
            }
        } else {
            DetailsPane(Modifier.fillMaxSize())
        }
    }

    if (showEditTitleDialog && paper != null) {
        var titleInput by remember(paper.title) { mutableStateOf(paper.title) }
        AlertDialog(
            onDismissRequest = { showEditTitleDialog = false },
            containerColor = p.panel,
            title = { Text("Edit title", color = p.text) },
            text = {
                OutlinedTextField(value = titleInput, onValueChange = { titleInput = it }, label = { Text("Title") }, maxLines = 4)
            },
            confirmButton = {
                TextButton(onClick = {
                    val trimmed = titleInput.trim()
                    showEditTitleDialog = false
                    if (trimmed.isNotEmpty()) scope.launch { patchPaper(json("title" to trimmed), "Title saved") }
                }) { Text("Save", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showEditTitleDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    if (showNoteDialog && paper != null) {
        var noteInput by remember(paper.note) { mutableStateOf(paper.note) }
        AlertDialog(
            onDismissRequest = { showNoteDialog = false },
            containerColor = p.panel,
            title = { Text("Notes (Markdown)", color = p.text) },
            text = {
                OutlinedTextField(
                    value = noteInput,
                    onValueChange = { noteInput = it },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 140.dp),
                    placeholder = { Text("Write notes about this paper…") },
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    showNoteDialog = false
                    scope.launch { patchPaper(json("note" to noteInput), "Note saved") }
                }) { Text("Save", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showNoteDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }

    if (showTagDialog && paper != null) {
        var tagInput by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showTagDialog = false },
            containerColor = p.panel,
            title = { Text("Add tag", color = p.text) },
            text = {
                OutlinedTextField(value = tagInput, onValueChange = { tagInput = it }, label = { Text("Tag") }, singleLine = true)
            },
            confirmButton = {
                TextButton(onClick = {
                    val t = tagInput.trim()
                    showTagDialog = false
                    if (t.isNotEmpty()) {
                        val next = (paper.tags + t).distinct()
                        scope.launch { patchPaper(json("tags" to JSONArray(next)), "Added #$t") }
                    }
                }) { Text("Add", color = p.blossom) }
            },
            dismissButton = { TextButton(onClick = { showTagDialog = false }) { Text("Cancel", color = p.muted) } },
        )
    }
}
