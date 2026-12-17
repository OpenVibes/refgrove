package com.openvibes.refgrove

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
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
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.launch

@Composable
fun AskScreen(
    initialQuestion: String = "",
    initialPaperId: Int? = null,
    initialTopicId: Int? = null,
    initialScopeLabel: String? = null,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var question by remember(initialQuestion) { mutableStateOf(initialQuestion) }
    var scopePaperId by remember(initialPaperId) { mutableStateOf(initialPaperId) }
    var scopeTopicId by remember(initialTopicId) { mutableStateOf(initialTopicId) }
    var scopeLabel by remember(initialScopeLabel) { mutableStateOf(initialScopeLabel) }

    var streaming by remember { mutableStateOf(false) }
    var answer by remember { mutableStateOf("") }
    var sources by remember { mutableStateOf<List<AskSource>>(emptyList()) }
    var enough by remember { mutableStateOf<Boolean?>(null) }
    var error by remember { mutableStateOf("") }
    var activeJob by remember { mutableStateOf<Job?>(null) }

    fun submit(qText: String = question) {
        val trimmed = qText.trim()
        if (trimmed.isEmpty()) return
        activeJob?.cancel()
        streaming = true
        answer = ""
        sources = emptyList()
        enough = null
        error = ""

        activeJob = scope.launch {
            val paperIds = scopePaperId?.let { listOf(it) }
            env.api.askStream(trimmed, paperIds = paperIds, topicId = scopeTopicId)
                .catch { e ->
                    error = formatNetworkError(e, "Ask failed")
                    streaming = false
                }
                .collect { ev ->
                    when (ev) {
                        is AskStreamEvent.Sources -> sources = ev.sources
                        is AskStreamEvent.Delta -> answer += ev.text
                        is AskStreamEvent.Done -> {
                            if (ev.answer.isNotBlank()) answer = ev.answer
                            enough = ev.enough
                            streaming = false
                        }
                        is AskStreamEvent.Error -> {
                            error = ev.detail
                            streaming = false
                        }
                    }
                }
            streaming = false
        }
    }

    LaunchedEffect(initialQuestion) {
        if (initialQuestion.isNotBlank()) {
            question = initialQuestion
            submit(initialQuestion)
        }
    }

    DisposableEffect(Unit) {
        onDispose { activeJob?.cancel() }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Panel {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Ask your library", style = MaterialTheme.typography.titleLarge, color = p.text)
                if (scopePaperId != null || scopeTopicId != null) {
                    FilterPill(
                        label = "${scopeLabel ?: "Scoped"} ×",
                        selected = true,
                        onClick = {
                            scopePaperId = null
                            scopeTopicId = null
                            scopeLabel = null
                        },
                    )
                } else {
                    MonoBadge("All papers")
                }
            }

            OutlinedTextField(
                value = question,
                onValueChange = { question = it },
                modifier = Modifier.fillMaxWidth(),
                placeholder = { Text("Ask a question grounded in your papers…") },
                minLines = 2,
                maxLines = 4,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { submit() }),
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                MutedText("Every claim links to a retrieved PDF page.")
                if (streaming) {
                    OutlinedButton(
                        onClick = { activeJob?.cancel(); streaming = false },
                        shape = CardShape,
                    ) {
                        Text("Stop", color = p.coral)
                    }
                } else {
                    Button(
                        onClick = { submit() },
                        enabled = question.isNotBlank(),
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                    ) {
                        Icon(Icons.Outlined.Send, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Ask")
                    }
                }
            }
        }

        ErrorBanner(error)

        if (streaming && answer.isEmpty()) {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp, color = p.blossom)
                    MutedText("Searching passages and drafting answer…")
                }
            }
        }

        if (enough == false) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(CardShape)
                    .background(p.amber.copy(alpha = 0.14f))
                    .border(1.dp, p.amber.copy(alpha = 0.45f), CardShape)
                    .padding(10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(Icons.Outlined.Info, null, tint = p.amber, modifier = Modifier.size(18.dp))
                Text(
                    "Your papers don't directly answer this question.",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.text,
                )
            }
        }

        // only what the answer cites counts as a source; a refusal lists what came closest
        val cited = Regex("\\[(\\d+)]").findAll(answer).mapNotNull { it.groupValues[1].toIntOrNull() }.toSet()
        val shown = sources.filter { it.n in cited }.ifEmpty { sources }

        if (answer.isNotEmpty() && enough != false) {
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    SectionHeader("Answer")
                    if (streaming) {
                        CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 1.5.dp, color = p.blossom)
                    }
                }
                Text(answer, style = MaterialTheme.typography.bodyLarge, color = p.text)
                if (shown.isNotEmpty()) {
                    Row(
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        shown.forEach { src ->
                            FilterPill(
                                label = "[${src.n}] p.${src.page}",
                                selected = false,
                                onClick = { env.openPaper(src.paper.id, true, src.page) },
                            )
                        }
                    }
                }
            }
        }

        if (sources.isNotEmpty()) {
            SectionHeader(if (enough == false) "The closest passages" else "Sources (${shown.size})")
            shown.forEach { src ->
                Panel(onClick = { env.openPaper(src.paper.id, true, src.page) }) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.Top,
                    ) {
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.weight(1f),
                        ) {
                            MonoBadge("[${src.n}]", color = p.blossom)
                            Text(
                                src.paper.title,
                                style = MaterialTheme.typography.titleSmall,
                                color = p.text,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        Spacer(Modifier.width(8.dp))
                        MonoBadge("p. ${src.page}", color = p.leaf)
                    }
                    if (src.quote.isNotBlank()) {
                        Text(
                            "\"${src.quote}\"",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.muted,
                            maxLines = 4,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}
