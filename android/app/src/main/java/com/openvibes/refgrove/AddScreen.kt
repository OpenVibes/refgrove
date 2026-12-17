package com.openvibes.refgrove

import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun AddScreen() {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var linksInput by remember { mutableStateOf("") }
    var uploading by remember { mutableStateOf(false) }
    var uploadProgress by remember { mutableStateOf("") }
    var linkBusy by remember { mutableStateOf(false) }
    var notOpen by remember { mutableStateOf<List<NotOpenLink>>(emptyList()) }
    var jobsResp by remember { mutableStateOf<JobsResponse?>(null) }
    var error by remember { mutableStateOf("") }

    suspend fun loadJobs() {
        runCatching { jobsResp = JobsResponse.from(env.api.get("jobs", mapOf("limit" to "50"))) }
    }

    LaunchedEffect(env.refreshTick, env.activeJobs) { loadJobs() }

    val filePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments()
    ) { uris: List<Uri> ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        uploading = true
        error = ""
        uploadProgress = "Preparing ${uris.size} PDF${if (uris.size == 1) "" else "s"}…"
        scope.launch {
            try {
                var uploaded = 0
                for ((idx, uri) in uris.withIndex()) {
                    val fileName = context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                        val col = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (c.moveToFirst() && col >= 0) c.getString(col) else null
                    } ?: uri.lastPathSegment?.substringAfterLast('/') ?: "paper-${idx + 1}.pdf"

                    uploadProgress = "Uploading ${idx + 1}/${uris.size}: $fileName"
                    val bytes = withContext(Dispatchers.IO) {
                        context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    } ?: continue
                    val origin = json("computer" to "Android", "path" to fileName).toString()
                    env.api.uploadPapers(listOf(UploadFilePart(fileName, bytes)), originJson = origin)
                    uploaded++
                }
                env.showSnack("Uploaded $uploaded PDF${if (uploaded == 1) "" else "s"}")
                env.triggerRefresh()
                loadJobs()
            } catch (e: Exception) {
                error = formatNetworkError(e, "Upload failed")
            } finally {
                uploading = false
                uploadProgress = ""
            }
        }
    }

    val gatherCmd = "uv run ${env.api.base}/gather.py"

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // 1. Upload PDFs
        Panel {
            SectionHeader("Upload PDFs")
            MutedText("Pick one or many PDF files from your phone. They appear immediately and fill in live.")
            Button(
                onClick = { filePicker.launch(arrayOf("application/pdf")) },
                enabled = !uploading,
                modifier = Modifier.fillMaxWidth(),
                shape = CardShape,
                colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
            ) {
                Icon(Icons.Outlined.UploadFile, null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text(if (uploading) uploadProgress.ifBlank { "Uploading…" } else "Choose PDFs")
            }
        }

        // 2. Paste IDs / links
        Panel {
            SectionHeader("Paste arXiv IDs, DOIs, or PDF links")
            OutlinedTextField(
                value = linksInput,
                onValueChange = { linksInput = it },
                modifier = Modifier.fillMaxWidth(),
                placeholder = { Text("2405.12345\n10.1145/...\nhttps://arxiv.org/abs/...") },
                minLines = 3,
                maxLines = 6,
            )
            OutlinedButton(
                onClick = {
                    val normalized = LinkParser.normalizeForUpload(linksInput)
                    if (normalized.isBlank()) return@OutlinedButton
                    linkBusy = true
                    error = ""
                    notOpen = emptyList()
                    scope.launch {
                        try {
                            val resp = LinkUploadResponse.from(env.api.post("papers/link", json("text" to normalized)))
                            notOpen = resp.notOpen
                            if (resp.jobs.isNotEmpty()) {
                                env.showSnack("Queued ${resp.jobs.size} paper${if (resp.jobs.size == 1) "" else "s"}")
                                linksInput = ""
                                env.triggerRefresh()
                                loadJobs()
                            } else if (resp.notOpen.isNotEmpty()) {
                                env.showSnack("No open PDF found for ${resp.notOpen.size} link(s)")
                            }
                        } catch (e: Exception) {
                            error = formatNetworkError(e, "Couldn't add link")
                        } finally {
                            linkBusy = false
                        }
                    }
                },
                enabled = !linkBusy && linksInput.isNotBlank(),
                modifier = Modifier.fillMaxWidth(),
                shape = CardShape,
                border = BorderStroke(1.dp, p.line),
            ) {
                Text(if (linkBusy) "Resolving…" else "Add from links", color = p.blossom)
            }

            if (notOpen.isNotEmpty()) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Not open access", style = MaterialTheme.typography.labelMedium, color = p.amber)
                    notOpen.forEach { item ->
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(ChipShape)
                                .background(p.raised)
                                .clickable { item.url?.let { openExternalUrl(context, it) } }
                                .padding(8.dp),
                        ) {
                            Text(item.title ?: item.text, style = MaterialTheme.typography.bodySmall, color = p.text)
                            MutedText(item.why)
                        }
                    }
                }
            }
        }

        // 3. Gatherer command
        Panel {
            SectionHeader("Gather from your computer")
            MutedText("Walks your folders, filters out non-papers, and sends what you confirm.")
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(ChipShape)
                    .background(p.raised)
                    .border(1.dp, p.line, ChipShape)
                    .clickable {
                        copyToClipboard(context, "Refgrove gatherer", gatherCmd)
                        env.showSnack("Command copied")
                    }
                    .padding(10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(gatherCmd, style = MaterialTheme.typography.labelSmall, color = p.text, modifier = Modifier.weight(1f), maxLines = 2)
                Icon(Icons.Outlined.ContentCopy, "Copy", tint = p.blossom, modifier = Modifier.size(16.dp))
            }
        }

        ErrorBanner(error)

        // 4. Progress queue
        val mergedJobs = remember(jobsResp, env.activeJobs) {
            val map = linkedMapOf<Int, JobInfo>()
            env.activeJobs.values.forEach { map[it.id] = it }
            jobsResp?.jobs?.forEach { if (it.id !in map) map[it.id] = it }
            map.values.sortedByDescending { it.id }.take(25)
        }
        if (mergedJobs.isNotEmpty()) {
            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    SectionHeader("Recent progress")
                    jobsResp?.regroup?.let { rg ->
                        if (rg.state != "idle") MonoBadge("Regroup: ${rg.state}", color = p.blossom)
                    }
                }
                mergedJobs.forEach { job ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(ChipShape)
                            .background(p.raised)
                            .clickable(enabled = job.paperId != null) {
                                job.paperId?.let { env.openPaper(it, false, null) }
                            }
                            .padding(8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(job.name.ifBlank { "Paper #${job.paperId ?: job.id}" }, style = MaterialTheme.typography.bodySmall, color = p.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            MutedText(listOfNotNull(job.stage.takeIf { it.isNotBlank() }, job.note).joinToString(" · "), maxLines = 1)
                        }
                        Spacer(Modifier.width(8.dp))
                        val badgeColor = when (job.state) {
                            "done" -> p.leaf
                            "failed" -> p.coral
                            "skipped" -> p.amber
                            else -> p.blossom
                        }
                        MonoBadge(job.state, color = badgeColor)
                    }
                }
            }
        }
    }
}
