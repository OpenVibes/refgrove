package com.openvibes.refgrove

import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import org.json.JSONObject

// ------------------------------------------------------------------ SSE parsing

sealed class ServerEvent {
    data object Connected : ServerEvent()
    data class PaperUpdated(val paper: Paper) : ServerEvent()
    data class PaperRemoved(val id: Int) : ServerEvent()
    data class JobUpdated(val job: JobInfo) : ServerEvent()
    data class MapUpdated(val version: Int, val count: Int) : ServerEvent()
    data class TopicsUpdated(val version: Int) : ServerEvent()
    data class ActivityAdded(val activity: ActivityItem) : ServerEvent()
    data class EngineUpdated(val engine: EngineState) : ServerEvent()
    data class Unknown(val type: String) : ServerEvent()
}

object SseParser {
    /**
     * Parse one raw SSE line. Returns JSONObject if it's a valid JSON `data:` payload,
     * or null for comments (`:...`), blank lines, `event:`/`id:` lines, or invalid JSON.
     */
    fun parseDataLine(line: String): JSONObject? {
        if (line.isEmpty() || line.startsWith(':')) return null
        if (!line.startsWith("data:")) return null
        val payload = line.substringAfter(':').trim()
        if (payload.isEmpty()) return null
        return runCatching { JSONObject(payload) }.getOrNull()
    }

    fun parseServerEvent(obj: JSONObject): ServerEvent = when (val type = obj.str("type")) {
        "connected" -> ServerEvent.Connected
        "paper" -> ServerEvent.PaperUpdated(Paper.from(obj.obj("paper")))
        "paper.removed" -> ServerEvent.PaperRemoved(obj.optInt("id"))
        "job" -> ServerEvent.JobUpdated(JobInfo.from(obj.obj("job")))
        "map" -> ServerEvent.MapUpdated(obj.optInt("version"), obj.optInt("count"))
        "topics" -> ServerEvent.TopicsUpdated(obj.optInt("version"))
        "activity" -> ServerEvent.ActivityAdded(ActivityItem.from(obj.obj("activity")))
        "engine" -> ServerEvent.EngineUpdated(EngineState.from(obj.obj("engine")))
        else -> ServerEvent.Unknown(type)
    }

    fun parseAskEvent(obj: JSONObject): AskStreamEvent? = when (obj.str("type")) {
        "sources" -> AskStreamEvent.Sources(obj.arr("sources").mapObj(AskSource::from))
        "delta" -> AskStreamEvent.Delta(obj.str("text"))
        "done" -> AskStreamEvent.Done(
            answer = obj.str("answer"),
            enough = obj.optBoolean("enough", true),
        )
        "error" -> AskStreamEvent.Error(obj.str("detail", "Ask failed"))
        else -> null
    }
}

// ------------------------------------------------------------------ Shared link / identifier parsing

enum class LinkKind { ARXIV, DOI, URL, UNKNOWN }

data class ParsedLink(
    val raw: String,
    val normalized: String,
    val kind: LinkKind,
)

object LinkParser {
    private val ARXIV_URL = Regex("""https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?:\.pdf)?""", RegexOption.IGNORE_CASE)
    private val ARXIV_ID = Regex("""\b(?:arXiv:)?([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)\b""", RegexOption.IGNORE_CASE)
    private val DOI_URL = Regex("""https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/[^\s<>"]+)""", RegexOption.IGNORE_CASE)
    private val DOI_BARE = Regex("""\b(?:doi:\s*)?(10\.\d{4,9}/[^\s<>"]+)""", RegexOption.IGNORE_CASE)
    private val ANY_URL = Regex("""https?://[^\s<>"]+""", RegexOption.IGNORE_CASE)

    fun extractAll(text: String): List<ParsedLink> {
        val seen = linkedSetOf<String>()
        val out = mutableListOf<ParsedLink>()

        fun add(raw: String, norm: String, kind: LinkKind) {
            val cleanNorm = norm.trimEnd('.', ',', ';', ')', ']')
            if (cleanNorm.isNotEmpty() && seen.add(cleanNorm.lowercase())) {
                out.add(ParsedLink(raw, cleanNorm, kind))
            }
        }

        // First look line-by-line so multi-line pasted lists preserve order
        val lines = text.lines().map { it.trim() }.filter { it.isNotEmpty() }
        for (line in lines) {
            var matched = false
            for (m in ARXIV_URL.findAll(line)) {
                add(m.value, "arXiv:${m.groupValues[1]}", LinkKind.ARXIV)
                matched = true
            }
            for (m in DOI_URL.findAll(line)) {
                add(m.value, m.groupValues[1], LinkKind.DOI)
                matched = true
            }
            if (!matched) {
                for (m in ARXIV_ID.findAll(line)) {
                    add(m.value, "arXiv:${m.groupValues[1]}", LinkKind.ARXIV)
                    matched = true
                }
                for (m in DOI_BARE.findAll(line)) {
                    add(m.value, m.groupValues[1], LinkKind.DOI)
                    matched = true
                }
            }
            if (!matched) {
                for (m in ANY_URL.findAll(line)) {
                    add(m.value, m.value, LinkKind.URL)
                    matched = true
                }
            }
        }
        return out
    }

    /** Formats shared or pasted text into newline-separated items suitable for POST /papers/link. */
    fun normalizeForUpload(text: String): String {
        val extracted = extractAll(text)
        return if (extracted.isNotEmpty()) {
            extracted.joinToString("\n") { it.normalized }
        } else {
            text.trim()
        }
    }
}

// ------------------------------------------------------------------ Cite request builder

object CiteRequestBuilder {
    val STYLES = listOf(
        "bibtex" to "BibTeX",
        "ris" to "RIS",
        "ieee" to "IEEE",
        "apa" to "APA",
        "mla" to "MLA",
        "chicago" to "Chicago",
        "csl" to "CSL-JSON",
    )

    fun buildParams(
        ids: List<Int> = emptyList(),
        topicId: Int? = null,
        tag: String? = null,
        style: String = "bibtex",
        publishedOnly: Boolean = false,
        download: Boolean = false,
    ): Map<String, String> {
        val validStyle = if (STYLES.any { it.first == style }) style else "bibtex"
        val map = linkedMapOf<String, String>()
        when {
            ids.isNotEmpty() -> map["ids"] = ids.distinct().joinToString(",")
            topicId != null -> map["topic"] = topicId.toString()
            !tag.isNullOrBlank() -> map["tag"] = tag.trim()
        }
        map["style"] = validStyle
        map["published_only"] = if (publishedOnly) "1" else "0"
        if (download) map["download"] = "1"
        return map
    }
}

// ------------------------------------------------------------------ Network error formatting

fun formatNetworkError(e: Throwable, fallback: String = "Couldn't reach server"): String {
    if (e is ApiError) return e.message ?: fallback
    val cause = generateSequence(e) { it.cause }.firstOrNull {
        it is UnknownHostException || it is ConnectException || it is SocketTimeoutException || it is NoRouteToHostException
    }
    if (cause != null) {
        return "Can't reach the server — is Tailscale/VPN on?"
    }
    return e.localizedMessage?.takeIf { it.isNotBlank() } ?: fallback
}

// ------------------------------------------------------------------ Debug test hook parser

sealed class TestHookTarget {
    data object Map2D : TestHookTarget()
    data object Map3D : TestHookTarget()
    data class MapPaper(val rawId: String) : TestHookTarget()
    data class MapThought(val text: String) : TestHookTarget()
    data object Topics : TestHookTarget()
    data class TopicDetail(val rawId: String) : TestHookTarget()
    data class Papers(val query: String) : TestHookTarget()
    data class PaperDetail(val rawId: String) : TestHookTarget()
    data class PdfPage(val rawId: String, val page: Int) : TestHookTarget()
    data object Missing : TestHookTarget()
    data class Ask(val question: String) : TestHookTarget()
    data class Cite(val rawId: String) : TestHookTarget()
    data object Add : TestHookTarget()
    data object Activity : TestHookTarget()
    data object Trash : TestHookTarget()
    data object Settings : TestHookTarget()
    data object Keys : TestHookTarget()
}

object TestHookParser {
    fun parse(raw: String?): TestHookTarget? {
        val t = raw?.trim().orEmpty()
        if (t.isEmpty()) return null
        return when {
            t == "map" -> TestHookTarget.Map2D
            t == "map3d" -> TestHookTarget.Map3D
            t.startsWith("map:") -> TestHookTarget.MapPaper(t.substringAfter(':'))
            t.startsWith("thought:") -> TestHookTarget.MapThought(t.substringAfter(':'))
            t == "topics" -> TestHookTarget.Topics
            t.startsWith("topic:") -> TestHookTarget.TopicDetail(t.substringAfter(':'))
            t == "papers" -> TestHookTarget.Papers("")
            t.startsWith("papers:") -> TestHookTarget.Papers(t.substringAfter(':'))
            t.startsWith("paper:") -> TestHookTarget.PaperDetail(t.substringAfter(':'))
            t.startsWith("pdf:") -> {
                val rest = t.substringAfter(':')
                val idPart = rest.substringBefore(':')
                val pagePart = rest.substringAfter(':', "1").toIntOrNull()?.coerceAtLeast(1) ?: 1
                TestHookTarget.PdfPage(idPart, pagePart)
            }
            t == "missing" -> TestHookTarget.Missing
            t == "ask" -> TestHookTarget.Ask("")
            t.startsWith("ask:") -> TestHookTarget.Ask(t.substringAfter(':'))
            t.startsWith("cite:") -> TestHookTarget.Cite(t.substringAfter(':'))
            t == "add" -> TestHookTarget.Add
            t == "activity" -> TestHookTarget.Activity
            t == "trash" -> TestHookTarget.Trash
            t == "settings" -> TestHookTarget.Settings
            t == "keys" -> TestHookTarget.Keys
            else -> null
        }
    }
}
