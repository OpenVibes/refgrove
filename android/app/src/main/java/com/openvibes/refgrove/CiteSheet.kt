package com.openvibes.refgrove

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CiteBottomSheet(
    request: CiteRequest,
    onDismiss: () -> Unit,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val context = LocalContext.current

    var style by remember { mutableStateOf("bibtex") }
    var publishedOnly by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var result by remember { mutableStateOf<CiteResponse?>(null) }

    LaunchedEffect(request, style, publishedOnly) {
        loading = true
        error = ""
        try {
            val params = CiteRequestBuilder.buildParams(
                ids = request.ids,
                topicId = request.topicId,
                tag = request.tag,
                style = style,
                publishedOnly = publishedOnly,
            )
            result = CiteResponse.from(env.api.get("cite", params))
        } catch (e: Exception) {
            error = formatNetworkError(e, "Couldn't format citation")
        } finally {
            loading = false
        }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = p.panel,
        contentColor = p.text,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(request.label, style = MaterialTheme.typography.titleLarge, color = p.text)
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Outlined.Close, "Close", tint = p.muted)
                }
            }

            // Style pills
            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                CiteRequestBuilder.STYLES.forEach { (key, label) ->
                    FilterPill(label = label, selected = style == key, onClick = { style = key })
                }
            }

            // Published-only switch
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(CardShape)
                    .background(p.raised)
                    .border(1.dp, p.line, CardShape)
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Published work only", style = MaterialTheme.typography.titleSmall, color = p.text)
                    MutedText("Omits preprints and swaps in published versions when known.")
                }
                Switch(
                    checked = publishedOnly,
                    onCheckedChange = { publishedOnly = it },
                    colors = SwitchDefaults.colors(checkedThumbColor = p.onBlossom, checkedTrackColor = p.blossom),
                )
            }

            ErrorBanner(error)

            if (loading) {
                Box(Modifier.fillMaxWidth().padding(vertical = 20.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = p.blossom)
                }
            } else if (result != null) {
                val r = result!!
                if (r.swapped.isNotEmpty()) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(ChipShape)
                            .background(p.leaf.copy(alpha = 0.12f))
                            .border(1.dp, p.leaf.copy(alpha = 0.35f), ChipShape)
                            .padding(9.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text("Swapped to published version (${r.swapped.size})", style = MaterialTheme.typography.labelMedium, color = p.leaf)
                        r.swapped.forEach { sw ->
                            MutedText("${sw.title}${sw.venue?.let { " · $it" }.orEmpty()}")
                        }
                    }
                }
                if (r.leftOut.isNotEmpty()) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(ChipShape)
                            .background(p.amber.copy(alpha = 0.12f))
                            .border(1.dp, p.amber.copy(alpha = 0.35f), ChipShape)
                            .padding(9.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text("Left out (${r.leftOut.size})", style = MaterialTheme.typography.labelMedium, color = p.amber)
                        r.leftOut.forEach { lo ->
                            MutedText("${lo.title} — ${lo.why}")
                        }
                    }
                }

                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 80.dp, max = 260.dp)
                        .clip(CardShape)
                        .background(p.ground)
                        .border(1.dp, p.line, CardShape)
                        .verticalScroll(rememberScrollState())
                        .padding(12.dp),
                ) {
                    Text(
                        r.text.ifBlank { "(Nothing to cite with current options.)" },
                        style = MaterialTheme.typography.labelSmall,
                        color = p.text,
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = {
                            copyToClipboard(context, "Refgrove citation", r.text)
                            env.showSnack("Copied ${r.count} citation${if (r.count == 1) "" else "s"}")
                        },
                        enabled = r.text.isNotBlank(),
                        modifier = Modifier.weight(1f),
                        shape = CardShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
                    ) {
                        Icon(Icons.Outlined.ContentCopy, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Copy")
                    }
                    OutlinedButton(
                        onClick = { shareText(context, r.text, "Share citation") },
                        enabled = r.text.isNotBlank(),
                        modifier = Modifier.weight(1f),
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Icon(Icons.Outlined.Share, null, tint = p.text, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Share", color = p.text)
                    }
                }
            }
            Spacer(Modifier.height(14.dp))
        }
    }
}
