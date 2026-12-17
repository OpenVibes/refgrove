package com.openvibes.refgrove

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import coil.request.ImageRequest
import java.util.Locale
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlin.math.abs

@Composable
fun Panel(
    modifier: Modifier = Modifier,
    padding: Dp = 14.dp,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = LocalPalette.current
    val baseMod = modifier
        .fillMaxWidth()
        .clip(CardShape)
        .background(p.panel)
        .border(1.dp, p.line, CardShape)
        .let { if (onClick != null) it.clickable(onClick = onClick) else it }
    Column(
        modifier = baseMod.padding(padding),
        verticalArrangement = Arrangement.spacedBy(10.dp),
        content = content,
    )
}

@Composable
fun SectionHeader(
    title: String,
    trailing: (@Composable () -> Unit)? = null,
) {
    val p = LocalPalette.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = title.uppercase(Locale.US),
            style = MaterialTheme.typography.labelSmall,
            color = p.muted,
        )
        trailing?.invoke()
    }
}

@Composable
fun MutedText(text: String, modifier: Modifier = Modifier, maxLines: Int = Int.MAX_VALUE) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodySmall,
        color = LocalPalette.current.muted,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
        modifier = modifier,
    )
}

@Composable
fun MonoBadge(
    text: String,
    color: Color = LocalPalette.current.muted,
    bg: Color = LocalPalette.current.raised,
    borderColor: Color = LocalPalette.current.line,
) {
    Text(
        text = text,
        style = MaterialTheme.typography.labelSmall,
        color = color,
        maxLines = 1,
        softWrap = false,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier
            .clip(ChipShape)
            .background(bg)
            .border(1.dp, borderColor, ChipShape)
            .padding(horizontal = 6.dp, vertical = 2.dp),
    )
}

@Composable
fun FilterPill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    dotColor: Color? = null,
) {
    val p = LocalPalette.current
    val bg = if (selected) p.blossomDim else p.raised
    val border = if (selected) p.blossom else p.line
    val fg = if (selected) p.blossom else p.text
    Row(
        modifier = Modifier
            .clip(ChipShape)
            .background(bg)
            .border(1.dp, border, ChipShape)
            .clickable(onClick = onClick)
            .padding(horizontal = 9.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        if (dotColor != null) {
            Box(
                modifier = Modifier
                    .size(7.dp)
                    .clip(androidx.compose.foundation.shape.CircleShape)
                    .background(dotColor)
            )
        }
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = fg,
            maxLines = 1,
            softWrap = false,
        )
    }
}

@Composable
fun ErrorBanner(message: String, modifier: Modifier = Modifier) {
    if (message.isBlank()) return
    val p = LocalPalette.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(CardShape)
            .background(p.coral.copy(alpha = 0.14f))
            .border(1.dp, p.coral.copy(alpha = 0.45f), CardShape)
            .padding(10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = p.coral, modifier = Modifier.size(18.dp))
        Text(message, style = MaterialTheme.typography.bodySmall, color = p.text)
    }
}

@Composable
fun OfflineBanner() {
    val p = LocalPalette.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(p.amber.copy(alpha = 0.16f))
            .border(0.5.dp, p.amber.copy(alpha = 0.4f))
            .padding(horizontal = 12.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.Outlined.CloudOff, contentDescription = null, tint = p.amber, modifier = Modifier.size(15.dp))
        Text(
            "Offline — showing cached library & PDFs",
            style = MaterialTheme.typography.labelMedium,
            color = p.text,
        )
    }
}

@Composable
fun EmptyBox(
    title: String,
    detail: String,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val p = LocalPalette.current
    Panel(modifier = Modifier.fillMaxWidth()) {
        Text(title, style = MaterialTheme.typography.titleMedium, color = p.text)
        MutedText(detail)
        if (actionLabel != null && onAction != null) {
            Button(
                onClick = onAction,
                shape = CardShape,
                colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
            ) {
                Text(actionLabel)
            }
        }
    }
}

@Composable
fun EmptyLibraryCard(
    serverBase: String,
    onPickFiles: () -> Unit,
    onPasteLink: () -> Unit,
    onCopyGatherer: () -> Unit,
) {
    val p = LocalPalette.current
    val gatherCmd = "uv run $serverBase/gather.py"
    Panel(modifier = Modifier.fillMaxWidth()) {
        Text("Your library is empty", style = MaterialTheme.typography.titleLarge, color = p.text)
        MutedText("Every paper lands near its kin. Add papers in any of three ways:")
        Spacer(Modifier.height(2.dp))
        Button(
            onClick = onPickFiles,
            modifier = Modifier.fillMaxWidth(),
            shape = CardShape,
            colors = ButtonDefaults.buttonColors(containerColor = p.blossom, contentColor = p.onBlossom),
        ) {
            Icon(Icons.Outlined.UploadFile, null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text("Upload PDFs")
        }
        OutlinedButton(
            onClick = onPasteLink,
            modifier = Modifier.fillMaxWidth(),
            shape = CardShape,
            border = BorderStroke(1.dp, p.line),
        ) {
            Icon(Icons.Outlined.Link, null, tint = p.blossom, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text("Paste arXiv ID, DOI, or PDF link", color = p.text)
        }
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(CardShape)
                .background(p.raised)
                .border(1.dp, p.line, CardShape)
                .clickable(onClick = onCopyGatherer)
                .padding(10.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Gather from a computer", style = MaterialTheme.typography.labelMedium, color = p.text)
                Text("Copy", style = MaterialTheme.typography.labelMedium, color = p.blossom)
            }
            Text(
                gatherCmd,
                style = MaterialTheme.typography.labelSmall,
                color = p.muted,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
fun PaperCover(
    coverUrl: String?,
    width: Dp = 44.dp,
    height: Dp = 58.dp,
    modifier: Modifier = Modifier,
) {
    val env = LocalEnv.current
    val p = LocalPalette.current
    val fullUrl = env.api.resolveUrl(coverUrl)
    Box(
        modifier = modifier
            .size(width = width, height = height)
            .clip(ChipShape)
            .background(p.raised)
            .border(1.dp, p.line, ChipShape),
        contentAlignment = Alignment.Center,
    ) {
        if (fullUrl != null) {
            AsyncImage(
                model = ImageRequest.Builder(androidx.compose.ui.platform.LocalContext.current)
                    .data(fullUrl)
                    .crossfade(true)
                    .build(),
                imageLoader = env.images,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            Icon(
                Icons.Outlined.Description,
                contentDescription = null,
                tint = p.muted.copy(alpha = 0.55f),
                modifier = Modifier.size(18.dp),
            )
        }
    }
}

fun highlightMarks(text: String, marks: List<Pair<Int, Int>>, highlightColor: Color): AnnotatedString =
    buildAnnotatedString {
        append(text)
        for ((start, end) in marks) {
            val s = start.coerceIn(0, text.length)
            val e = end.coerceIn(s, text.length)
            if (e > s) {
                addStyle(
                    SpanStyle(
                        background = highlightColor.copy(alpha = 0.25f),
                        color = highlightColor,
                        fontWeight = FontWeight.SemiBold,
                    ),
                    s,
                    e,
                )
            }
        }
    }

fun formatBytes(bytes: Long): String {
    if (bytes < 1024L) return "$bytes B"
    val kb = bytes / 1024.0
    if (kb < 1024.0) return String.format(Locale.US, "%.1f KB", kb)
    val mb = kb / 1024.0
    if (mb < 1024.0) return String.format(Locale.US, "%.1f MB", mb)
    return String.format(Locale.US, "%.2f GB", mb / 1024.0)
}

/** "5 min ago", "in 26 days", or the date, from the server's UTC time. */
fun formatWhen(iso: String, now: Instant = Instant.now()): String {
    val at = runCatching { OffsetDateTime.parse(iso).toInstant() }.recoverCatching { Instant.parse(iso + "Z") }.getOrNull() ?: return iso.take(10)
    val secs = Duration.between(at, now).seconds
    val far = abs(secs)
    fun say(n: Long, unit: String): String {
        val text = if (unit == "day") (if (n == 1L) "1 day" else "$n days") else "$n $unit"
        return if (secs < 0) "in $text" else "$text ago"
    }
    return when {
        far < 60 -> "just now"
        far < 3600 -> say(far / 60, "min")
        far < 86400 -> say(far / 3600, "h")
        far < 45 * 86400L -> say(far / 86400, "day")
        else -> at.atZone(ZoneId.systemDefault()).toLocalDate().toString()
    }
}

fun formatStatusLabel(status: String): String = when (status) {
    "to_read" -> "To read"
    "reading" -> "Reading"
    "read" -> "Read"
    else -> "Unread"
}

fun formatStageLabel(stage: String): String = when (stage) {
    "queued" -> "Queued"
    "reading" -> "Reading"
    "looking_up" -> "Looking up"
    "embedding" -> "Placing"
    "failed" -> "Failed"
    else -> "Ready"
}

fun copyToClipboard(context: Context, label: String, text: String) {
    val cm = context.getSystemService(ClipboardManager::class.java)
    cm?.setPrimaryClip(ClipData.newPlainText(label, text))
}

fun shareText(context: Context, text: String, title: String = "Share") {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, text)
    }
    context.startActivity(Intent.createChooser(intent, title))
}

fun openExternalUrl(context: Context, url: String) {
    runCatching {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}
