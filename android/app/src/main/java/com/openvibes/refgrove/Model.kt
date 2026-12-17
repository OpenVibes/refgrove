package com.openvibes.refgrove

import org.json.JSONArray
import org.json.JSONObject

// ------------------------------------------------------------------ JSON helpers (null-safe)

fun json(vararg pairs: Pair<String, Any?>): JSONObject = JSONObject().apply {
    for ((k, v) in pairs) {
        if (v != null) put(k, v)
    }
}

fun JSONObject.str(key: String, default: String = ""): String =
    if (!has(key) || isNull(key)) default else optString(key, default)

fun JSONObject.optStr(key: String): String? =
    if (!has(key) || isNull(key)) null else optString(key).takeIf { it.isNotEmpty() }

fun JSONObject.optIntOrNull(key: String): Int? =
    if (!has(key) || isNull(key)) null else runCatching { getInt(key) }.getOrNull()

fun JSONObject.optLongOrNull(key: String): Long? =
    if (!has(key) || isNull(key)) null else runCatching { getLong(key) }.getOrNull()

fun JSONObject.optDoubleOrNull(key: String): Double? =
    if (!has(key) || isNull(key)) null else runCatching { getDouble(key) }.getOrNull()?.takeIf { !it.isNaN() }

fun JSONObject.optFloatOrNull(key: String): Float? = optDoubleOrNull(key)?.toFloat()

fun JSONObject.optBoolOrNull(key: String): Boolean? =
    if (!has(key) || isNull(key)) null else runCatching { getBoolean(key) }.getOrNull()

fun JSONObject.obj(key: String): JSONObject = optJSONObject(key) ?: JSONObject()

fun JSONObject.optObj(key: String): JSONObject? = if (!has(key) || isNull(key)) null else optJSONObject(key)

fun JSONObject.arr(key: String): JSONArray = optJSONArray(key) ?: JSONArray()

fun JSONObject.strings(key: String): List<String> = arr(key).let { a ->
    (0 until a.length()).mapNotNull { idx -> if (a.isNull(idx)) null else a.optString(idx) }
}

fun JSONObject.ints(key: String): List<Int> = arr(key).let { a ->
    (0 until a.length()).mapNotNull { idx -> if (a.isNull(idx)) null else runCatching { a.getInt(idx) }.getOrNull() }
}

fun JSONObject.intMap(key: String): Map<String, Int> {
    val o = optObj(key) ?: return emptyMap()
    val out = linkedMapOf<String, Int>()
    val it = o.keys()
    while (it.hasNext()) {
        val k = it.next()
        out[k] = o.optInt(k)
    }
    return out
}

inline fun <T> JSONArray.mapObj(fn: (JSONObject) -> T): List<T> =
    (0 until length()).mapNotNull { idx -> optJSONObject(idx)?.let(fn) }

fun parsePointPairs(a: JSONArray?): List<Pair<Float, Float>> {
    if (a == null) return emptyList()
    val out = ArrayList<Pair<Float, Float>>(a.length())
    for (i in 0 until a.length()) {
        val pt = a.optJSONArray(i) ?: continue
        if (pt.length() >= 2) {
            val x = pt.optDouble(0, Double.NaN).toFloat()
            val y = pt.optDouble(1, Double.NaN).toFloat()
            if (!x.isNaN() && !y.isNaN()) out.add(x to y)
        }
    }
    return out
}

fun parsePoint3(a: JSONArray?): Triple<Float, Float, Float> {
    if (a == null || a.length() < 3) return Triple(0f, 0f, 0f)
    val x = a.optDouble(0, 0.0).toFloat().takeIf { !it.isNaN() } ?: 0f
    val y = a.optDouble(1, 0.0).toFloat().takeIf { !it.isNaN() } ?: 0f
    val z = a.optDouble(2, 0.0).toFloat().takeIf { !it.isNaN() } ?: 0f
    return Triple(x, y, z)
}

fun parseMarks(a: JSONArray?): List<Pair<Int, Int>> {
    if (a == null) return emptyList()
    val out = ArrayList<Pair<Int, Int>>(a.length())
    for (i in 0 until a.length()) {
        val pair = a.optJSONArray(i) ?: continue
        if (pair.length() >= 2) {
            out.add(pair.optInt(0) to pair.optInt(1))
        }
    }
    return out
}

// ------------------------------------------------------------------ Auth

data class AuthState(
    val needsOwner: Boolean,
    val registration: String,
    val passwordMin: Int,
    val version: String,
) {
    companion object {
        fun from(j: JSONObject) = AuthState(
            needsOwner = j.optBoolean("needs_owner", false),
            registration = j.str("registration", "closed"),
            passwordMin = j.optInt("password_min", 10).coerceAtLeast(1),
            version = j.str("version"),
        )
    }
}

data class User(
    val id: Int,
    val email: String,
    val name: String,
    val createdAt: String,
) {
    companion object {
        fun from(j: JSONObject) = User(
            id = j.optInt("id"),
            email = j.str("email"),
            name = j.str("name"),
            createdAt = j.str("created_at"),
        )
    }
}

data class SessionInfo(
    val id: Int,
    val name: String,
    val createdAt: String,
    val lastUsedAt: String?,
    val current: Boolean,
) {
    companion object {
        fun from(j: JSONObject) = SessionInfo(
            id = j.optInt("id"),
            name = j.str("name", "Device"),
            createdAt = j.str("created_at"),
            lastUsedAt = j.optStr("last_used_at"),
            current = j.optBoolean("current", false),
        )
    }
}

data class ApiKeyInfo(
    val id: Int,
    val name: String,
    val scope: String,
    val prefix: String,
    val createdAt: String,
    val lastUsedAt: String?,
) {
    companion object {
        fun from(j: JSONObject) = ApiKeyInfo(
            id = j.optInt("id"),
            name = j.str("name"),
            scope = j.str("scope", "read"),
            prefix = j.str("prefix"),
            createdAt = j.str("created_at"),
            lastUsedAt = j.optStr("last_used_at"),
        )
    }
}

// ------------------------------------------------------------------ Papers

data class ColorGroupRef(
    val id: Int,
    val name: String,
    val color: String,
) {
    companion object {
        fun from(j: JSONObject) = ColorGroupRef(
            id = j.optInt("id"),
            name = j.str("name"),
            color = j.str("color", "#FF9DB0"),
        )
    }
}

data class Author(
    val name: String,
    val orcid: String?,
) {
    companion object {
        fun from(j: JSONObject) = Author(
            name = j.str("name"),
            orcid = j.optStr("orcid"),
        )
    }
}

data class PublishedVersion(
    val doi: String?,
    val title: String?,
    val venue: String?,
    val year: Int?,
    val url: String?,
) {
    companion object {
        fun from(j: JSONObject) = PublishedVersion(
            doi = j.optStr("doi"),
            title = j.optStr("title"),
            venue = j.optStr("venue"),
            year = j.optIntOrNull("year"),
            url = j.optStr("url"),
        )
    }
}

data class PaperLink(
    val kind: String,
    val label: String,
    val url: String,
) {
    companion object {
        fun from(j: JSONObject) = PaperLink(
            kind = j.str("kind"),
            label = j.str("label", j.str("kind")),
            url = j.str("url"),
        )
    }
}

data class SearchHit(
    val page: Int,
    val text: String,
    val marks: List<Pair<Int, Int>>,
) {
    companion object {
        fun from(j: JSONObject) = SearchHit(
            page = j.optInt("page", 1),
            text = j.str("text"),
            marks = parseMarks(j.optJSONArray("marks")),
        )
    }
}

data class PaperBrief(
    val id: Int,
    val title: String,
    val authorsShort: String,
    val year: Int?,
    val venue: String?,
    val field: ColorGroupRef?,
    val topic: ColorGroupRef?,
    val coverUrl: String?,
    val published: String,
    val mine: Boolean,
    val stage: String,
) {
    companion object {
        fun from(j: JSONObject) = PaperBrief(
            id = j.optInt("id"),
            title = j.str("title", "Untitled"),
            authorsShort = j.str("authors_short"),
            year = j.optIntOrNull("year"),
            venue = j.optStr("venue"),
            field = j.optObj("field")?.let(ColorGroupRef::from),
            topic = j.optObj("topic")?.let(ColorGroupRef::from),
            coverUrl = j.optStr("cover_url"),
            published = j.str("published", "unknown"),
            mine = j.optBoolean("mine", false),
            stage = j.str("stage", "ready"),
        )
    }
}

data class Paper(
    val id: Int,
    val title: String,
    val authorsShort: String,
    val year: Int?,
    val venue: String?,
    val field: ColorGroupRef?,
    val topic: ColorGroupRef?,
    val coverUrl: String?,
    val published: String,
    val mine: Boolean,
    val stage: String,
    val titleSource: String,
    val titleConfidence: Double,
    val needsCheck: Boolean,
    val titleOptions: List<String>,
    val authors: List<Author>,
    val kind: String,
    val doi: String?,
    val arxivId: String?,
    val publishedVersion: PublishedVersion?,
    val links: List<PaperLink>,
    val abstractText: String?,
    val tldr: String?,
    val keywords: List<String>,
    val language: String?,
    val pages: Int,
    val words: Int,
    val bytes: Long,
    val filesCount: Int,
    val fileName: String,
    val pdfUrl: String?,
    val starred: Boolean,
    val status: String,
    val tags: List<String>,
    val note: String,
    val cites: Int,
    val citedBy: Int,
    val referencesCount: Int,
    val worldCitations: Int?,
    val x: Float?,
    val y: Float?,
    val stageAt: String?,
    val problem: String?,
    val addedAt: String,
    val addedBy: String,
    val updatedAt: String,
    val hits: List<SearchHit> = emptyList(),
) {
    fun toBrief() = PaperBrief(
        id = id,
        title = title,
        authorsShort = authorsShort,
        year = year,
        venue = venue,
        field = field,
        topic = topic,
        coverUrl = coverUrl,
        published = published,
        mine = mine,
        stage = stage,
    )

    companion object {
        fun from(j: JSONObject) = Paper(
            id = j.optInt("id"),
            title = j.str("title", "Untitled"),
            authorsShort = j.str("authors_short"),
            year = j.optIntOrNull("year"),
            venue = j.optStr("venue"),
            field = j.optObj("field")?.let(ColorGroupRef::from),
            topic = j.optObj("topic")?.let(ColorGroupRef::from),
            coverUrl = j.optStr("cover_url"),
            published = j.str("published", "unknown"),
            mine = j.optBoolean("mine", false),
            stage = j.str("stage", "ready"),
            titleSource = j.str("title_source", "filename"),
            titleConfidence = j.optDoubleOrNull("title_confidence") ?: 1.0,
            needsCheck = j.optBoolean("needs_check", false),
            titleOptions = j.strings("title_options"),
            authors = j.arr("authors").mapObj(Author::from),
            kind = j.str("kind", "other"),
            doi = j.optStr("doi"),
            arxivId = j.optStr("arxiv_id"),
            publishedVersion = j.optObj("published_version")?.let(PublishedVersion::from),
            links = j.arr("links").mapObj(PaperLink::from),
            abstractText = j.optStr("abstract"),
            tldr = j.optStr("tldr"),
            keywords = j.strings("keywords"),
            language = j.optStr("language"),
            pages = j.optInt("pages", 0),
            words = j.optInt("words", 0),
            bytes = j.optLong("bytes", 0L),
            filesCount = j.optInt("files_count", 1),
            fileName = j.str("file_name"),
            pdfUrl = j.optStr("pdf_url"),
            starred = j.optBoolean("starred", false),
            status = j.str("status", "none"),
            tags = j.strings("tags"),
            note = j.str("note"),
            cites = j.optInt("cites", 0),
            citedBy = j.optInt("cited_by", 0),
            referencesCount = j.optInt("references", 0),
            worldCitations = j.optIntOrNull("world_citations"),
            x = j.optFloatOrNull("x"),
            y = j.optFloatOrNull("y"),
            stageAt = j.optStr("stage_at"),
            problem = j.optStr("problem"),
            addedAt = j.str("added_at"),
            addedBy = j.str("added_by"),
            updatedAt = j.str("updated_at"),
            hits = j.arr("hits").mapObj(SearchHit::from),
        )
    }
}

data class FileOrigin(
    val computer: String,
    val path: String,
) {
    companion object {
        fun from(j: JSONObject) = FileOrigin(
            computer = j.str("computer"),
            path = j.str("path"),
        )
    }
}

data class PaperFile(
    val id: Int,
    val name: String,
    val sha: String,
    val bytes: Long,
    val pages: Int,
    val main: Boolean,
    val pdfUrl: String?,
    val found: List<FileOrigin>,
) {
    companion object {
        fun from(j: JSONObject) = PaperFile(
            id = j.optInt("id"),
            name = j.str("name"),
            sha = j.str("sha"),
            bytes = j.optLong("bytes", 0L),
            pages = j.optInt("pages", 0),
            main = j.optBoolean("main", false),
            pdfUrl = j.optStr("pdf_url"),
            found = j.arr("found").mapObj(FileOrigin::from),
        )
    }
}

data class PaperSection(
    val title: String,
    val page: Int?,
) {
    companion object {
        fun from(j: JSONObject) = PaperSection(
            title = j.str("title"),
            page = j.optIntOrNull("page"),
        )
    }
}

data class PaperSummary(
    val problem: String?,
    val approach: String?,
    val data: String?,
    val findings: String?,
    val limits: String?,
) {
    val isEmpty: Boolean
        get() = problem.isNullOrBlank() && approach.isNullOrBlank() &&
            data.isNullOrBlank() && findings.isNullOrBlank() && limits.isNullOrBlank()

    companion object {
        fun from(j: JSONObject) = PaperSummary(
            problem = j.optStr("problem"),
            approach = j.optStr("approach"),
            data = j.optStr("data"),
            findings = j.optStr("findings"),
            limits = j.optStr("limits"),
        )
    }
}

data class PaperDetail(
    val paper: Paper,
    val files: List<PaperFile>,
    val sections: List<PaperSection>,
    val summary: PaperSummary?,
    val summaryModel: String?,
) {
    companion object {
        fun from(j: JSONObject): PaperDetail {
            val root = j.optObj("paper") ?: j
            return PaperDetail(
                paper = Paper.from(root),
                files = root.arr("files").mapObj(PaperFile::from),
                sections = root.arr("sections").mapObj(PaperSection::from),
                summary = root.optObj("summary")?.let(PaperSummary::from),
                summaryModel = root.optStr("summary_model"),
            )
        }
    }
}

data class Reference(
    val n: Int,
    val raw: String,
    val title: String?,
    val authorsShort: String?,
    val year: Int?,
    val venue: String?,
    val doi: String?,
    val arxivId: String?,
    val preprint: Boolean?,
    val paperId: Int?,
    val matchedBy: String?,
    val url: String?,
    val pagesCited: List<Int>,
    val missingKey: String?,
) {
    companion object {
        fun from(j: JSONObject) = Reference(
            n = j.optInt("n"),
            raw = j.str("raw"),
            title = j.optStr("title"),
            authorsShort = j.optStr("authors_short"),
            year = j.optIntOrNull("year"),
            venue = j.optStr("venue"),
            doi = j.optStr("doi"),
            arxivId = j.optStr("arxiv_id"),
            preprint = j.optBoolOrNull("preprint"),
            paperId = j.optIntOrNull("paper_id"),
            matchedBy = j.optStr("matched_by"),
            url = j.optStr("url"),
            pagesCited = j.ints("pages_cited"),
            missingKey = j.optStr("missing_key"),
        )
    }
}

data class ReferencesResponse(
    val references: List<Reference>,
    val inLibrary: Int,
    val total: Int,
) {
    companion object {
        fun from(j: JSONObject) = ReferencesResponse(
            references = j.arr("references").mapObj(Reference::from),
            inLibrary = j.optInt("in_library"),
            total = j.optInt("total"),
        )
    }
}

data class NearPaper(
    val paper: PaperBrief,
    val score: Double,
    val sharedReferences: Int,
    val linked: String?,
    val why: String?,
) {
    companion object {
        fun from(j: JSONObject) = NearPaper(
            paper = PaperBrief.from(j.obj("paper")),
            score = j.optDoubleOrNull("score") ?: 0.0,
            sharedReferences = j.optInt("shared_references"),
            linked = j.optStr("linked"),
            why = j.optStr("why"),
        )
    }
}

data class PaperLinksResponse(
    val cites: List<PaperBrief>,
    val citedBy: List<PaperBrief>,
) {
    companion object {
        fun from(j: JSONObject) = PaperLinksResponse(
            cites = j.arr("cites").mapObj(PaperBrief::from),
            citedBy = j.arr("cited_by").mapObj(PaperBrief::from),
        )
    }
}

// ------------------------------------------------------------------ Fields & Topics

data class Topic(
    val id: Int,
    val fieldId: Int,
    val name: String,
    val color: String,
    val about: String?,
    val keywords: List<String>,
    val papers: Int,
    val yearMin: Int?,
    val yearMax: Int?,
    val x: Float,
    val y: Float,
    val hull: List<Pair<Float, Float>>,
    val covers: List<String>,
    val namedBy: String,
    val locked: Boolean,
) {
    companion object {
        fun from(j: JSONObject): Topic {
            val yrs = j.optJSONArray("years")
            val yMin = if (yrs != null && yrs.length() >= 1 && !yrs.isNull(0)) yrs.optInt(0) else null
            val yMax = if (yrs != null && yrs.length() >= 2 && !yrs.isNull(1)) yrs.optInt(1) else null
            return Topic(
                id = j.optInt("id"),
                fieldId = j.optInt("field_id"),
                name = j.str("name", "Topic"),
                color = j.str("color", "#FF9DB0"),
                about = j.optStr("about"),
                keywords = j.strings("keywords"),
                papers = j.optInt("papers"),
                yearMin = yMin,
                yearMax = yMax,
                x = j.optFloatOrNull("x") ?: 0f,
                y = j.optFloatOrNull("y") ?: 0f,
                hull = parsePointPairs(j.optJSONArray("hull")),
                covers = j.strings("covers"),
                namedBy = j.str("named_by", "words"),
                locked = j.optBoolean("locked", false),
            )
        }
    }
}

data class Field(
    val id: Int,
    val name: String,
    val color: String,
    val papers: Int,
    val x: Float,
    val y: Float,
    val namedBy: String,
    val topics: List<Topic>,
) {
    companion object {
        fun from(j: JSONObject) = Field(
            id = j.optInt("id"),
            name = j.str("name", "Field"),
            color = j.str("color", "#FF9DB0"),
            papers = j.optInt("papers"),
            x = j.optFloatOrNull("x") ?: 0f,
            y = j.optFloatOrNull("y") ?: 0f,
            namedBy = j.str("named_by", "words"),
            topics = j.arr("topics").mapObj(Topic::from),
        )
    }
}

data class TopicsResponse(
    val fields: List<Field>,
    val version: Int,
) {
    companion object {
        fun from(j: JSONObject) = TopicsResponse(
            fields = j.arr("fields").mapObj(Field::from),
            version = j.optInt("version"),
        )
    }
}

data class NearTopic(
    val topic: Topic,
    val score: Double,
) {
    companion object {
        fun from(j: JSONObject) = NearTopic(
            topic = Topic.from(j.obj("topic")),
            score = j.optDoubleOrNull("score") ?: 0.0,
        )
    }
}

data class TopicCiteOut(
    val topicId: Int,
    val count: Int,
) {
    companion object {
        fun from(j: JSONObject) = TopicCiteOut(
            topicId = j.optInt("topic_id"),
            count = j.optInt("count"),
        )
    }
}

data class TopicDetailResponse(
    val topic: Topic,
    val field: Field?,
    val papers: List<Paper>,
    val near: List<NearTopic>,
    val citesOut: List<TopicCiteOut>,
) {
    companion object {
        fun from(j: JSONObject) = TopicDetailResponse(
            topic = Topic.from(j.obj("topic")),
            field = j.optObj("field")?.let(Field::from),
            papers = j.arr("papers").mapObj(Paper::from),
            near = j.arr("near").mapObj(NearTopic::from),
            citesOut = j.arr("cites_out").mapObj(TopicCiteOut::from),
        )
    }
}

// ------------------------------------------------------------------ Map

data class MapPoint(
    val id: Int,
    val x: Float,
    val y: Float,
    val p3: Triple<Float, Float, Float>,
    val field: Int?,
    val topic: Int?,
    val year: Int?,
    val citedBy: Int,
    val title: String,
    val first: String?,
    val mine: Boolean,
    val status: String,
    val published: String,
) {
    companion object {
        fun from(j: JSONObject) = MapPoint(
            id = j.optInt("id"),
            x = j.optFloatOrNull("x") ?: 0f,
            y = j.optFloatOrNull("y") ?: 0f,
            p3 = parsePoint3(j.optJSONArray("p3")),
            field = j.optIntOrNull("field"),
            topic = j.optIntOrNull("topic"),
            year = j.optIntOrNull("year"),
            citedBy = j.optInt("cited_by", 0),
            title = j.str("title", "Untitled"),
            first = j.optStr("first"),
            mine = j.optBoolean("mine", false),
            status = j.str("status", "none"),
            published = j.str("published", "unknown"),
        )
    }
}

data class SimilarEdge(
    val a: Int,
    val b: Int,
    val score: Float,
)

data class CiteEdge(
    val from: Int,
    val to: Int,
)

data class MapResponse(
    val version: Int,
    val builtAt: String?,
    val count: Int,
    val points: List<MapPoint>,
    val similar: List<SimilarEdge>,
    val cites: List<CiteEdge>,
    val fields: List<Field>,
    val waiting: Int,
) {
    companion object {
        fun from(j: JSONObject): MapResponse {
            val simArr = j.arr("similar")
            val simList = ArrayList<SimilarEdge>(simArr.length())
            for (i in 0 until simArr.length()) {
                val e = simArr.optJSONArray(i) ?: continue
                if (e.length() >= 3) {
                    simList.add(SimilarEdge(e.optInt(0), e.optInt(1), e.optDouble(2, 0.5).toFloat()))
                }
            }
            val citesArr = j.arr("cites")
            val citesList = ArrayList<CiteEdge>(citesArr.length())
            for (i in 0 until citesArr.length()) {
                val e = citesArr.optJSONArray(i) ?: continue
                if (e.length() >= 2) {
                    citesList.add(CiteEdge(e.optInt(0), e.optInt(1)))
                }
            }
            return MapResponse(
                version = j.optInt("version"),
                builtAt = j.optStr("built_at"),
                count = j.optInt("count"),
                points = j.arr("points").mapObj(MapPoint::from),
                similar = simList,
                cites = citesList,
                fields = j.arr("fields").mapObj(Field::from),
                waiting = j.optInt("waiting"),
            )
        }
    }
}

data class LocateNear(
    val id: Int,
    val score: Float,
) {
    companion object {
        fun from(j: JSONObject) = LocateNear(
            id = j.optInt("id"),
            score = j.optFloatOrNull("score") ?: 0f,
        )
    }
}

data class LocateResponse(
    val x: Float,
    val y: Float,
    val p3: Triple<Float, Float, Float>,
    val near: List<LocateNear>,
    val topicId: Int?,
) {
    companion object {
        fun from(j: JSONObject) = LocateResponse(
            x = j.optFloatOrNull("x") ?: 0f,
            y = j.optFloatOrNull("y") ?: 0f,
            p3 = parsePoint3(j.optJSONArray("p3")),
            near = j.arr("near").mapObj(LocateNear::from),
            topicId = j.optIntOrNull("topic_id"),
        )
    }
}

data class BetweenResponse(
    val path: List<PaperBrief>,
    val points: List<Pair<Float, Float>>,
) {
    companion object {
        fun from(j: JSONObject) = BetweenResponse(
            path = j.arr("path").mapObj(PaperBrief::from),
            points = parsePointPairs(j.optJSONArray("points")),
        )
    }
}

// ------------------------------------------------------------------ List, Facets, Missing, Cite, Ask, Activity, Jobs, Trash, Settings

data class Facets(
    val years: Map<String, Int> = emptyMap(),
    val statuses: Map<String, Int> = emptyMap(),
    val tags: Map<String, Int> = emptyMap(),
    val published: Map<String, Int> = emptyMap(),
    val mine: Int = 0,
    val starred: Int = 0,
    val needsCheck: Int = 0,
    val failed: Int = 0,
) {
    companion object {
        fun from(j: JSONObject) = Facets(
            years = j.intMap("years"),
            statuses = j.intMap("statuses"),
            tags = j.intMap("tags"),
            published = j.intMap("published"),
            mine = j.optInt("mine"),
            starred = j.optInt("starred"),
            needsCheck = j.optInt("needs_check"),
            failed = j.optInt("failed"),
        )
    }
}

data class PapersResponse(
    val papers: List<Paper>,
    val nextCursor: String?,
    val total: Int,
    val facets: Facets,
) {
    companion object {
        fun from(j: JSONObject) = PapersResponse(
            papers = j.arr("papers").mapObj(Paper::from),
            nextCursor = j.optStr("next_cursor"),
            total = j.optInt("total"),
            facets = Facets.from(j.obj("facets")),
        )
    }
}

data class MissingPaper(
    val key: String,
    val title: String,
    val authorsShort: String?,
    val year: Int?,
    val venue: String?,
    val doi: String?,
    val arxivId: String?,
    val preprint: Boolean?,
    val url: String?,
    val openPdf: Boolean?,
    val count: Int,
    val citedBy: List<PaperBrief>,
) {
    companion object {
        fun from(j: JSONObject) = MissingPaper(
            key = j.str("key"),
            title = j.str("title", "Untitled"),
            authorsShort = j.optStr("authors_short"),
            year = j.optIntOrNull("year"),
            venue = j.optStr("venue"),
            doi = j.optStr("doi"),
            arxivId = j.optStr("arxiv_id"),
            preprint = j.optBoolOrNull("preprint"),
            url = j.optStr("url"),
            openPdf = j.optBoolOrNull("open_pdf"),
            count = j.optInt("count"),
            citedBy = j.arr("cited_by").mapObj(PaperBrief::from),
        )
    }
}

data class MissingResponse(
    val missing: List<MissingPaper>,
    val total: Int,
    val nextCursor: String?,
) {
    companion object {
        fun from(j: JSONObject) = MissingResponse(
            missing = j.arr("missing").mapObj(MissingPaper::from),
            total = j.optInt("total"),
            nextCursor = j.optStr("next_cursor"),
        )
    }
}

data class CiteLeftOut(
    val id: Int,
    val title: String,
    val why: String,
) {
    companion object {
        fun from(j: JSONObject) = CiteLeftOut(
            id = j.optInt("id"),
            title = j.str("title"),
            why = j.str("why"),
        )
    }
}

data class CiteSwapped(
    val id: Int,
    val title: String,
    val venue: String?,
) {
    companion object {
        fun from(j: JSONObject) = CiteSwapped(
            id = j.optInt("id"),
            title = j.str("title"),
            venue = j.optStr("venue"),
        )
    }
}

data class CiteResponse(
    val text: String,
    val count: Int,
    val leftOut: List<CiteLeftOut>,
    val swapped: List<CiteSwapped>,
) {
    companion object {
        fun from(j: JSONObject) = CiteResponse(
            text = j.str("text"),
            count = j.optInt("count"),
            leftOut = j.arr("left_out").mapObj(CiteLeftOut::from),
            swapped = j.arr("swapped").mapObj(CiteSwapped::from),
        )
    }
}

data class AskSource(
    val n: Int,
    val paper: PaperBrief,
    val page: Int,
    val quote: String,
) {
    companion object {
        fun from(j: JSONObject) = AskSource(
            n = j.optInt("n"),
            paper = PaperBrief.from(j.obj("paper")),
            page = j.optInt("page", 1).coerceAtLeast(1),
            quote = j.str("quote"),
        )
    }
}

data class AskResponse(
    val answer: String,
    val sources: List<AskSource>,
    val model: String?,
    val enough: Boolean,
) {
    companion object {
        fun from(j: JSONObject) = AskResponse(
            answer = j.str("answer"),
            sources = j.arr("sources").mapObj(AskSource::from),
            model = j.optStr("model"),
            enough = j.optBoolean("enough", true),
        )
    }
}

sealed class AskStreamEvent {
    data class Sources(val sources: List<AskSource>) : AskStreamEvent()
    data class Delta(val text: String) : AskStreamEvent()
    data class Done(val answer: String, val enough: Boolean) : AskStreamEvent()
    data class Error(val detail: String) : AskStreamEvent()
}

data class ActivityItem(
    val id: Int,
    val at: String,
    val who: String,
    val via: String,
    val action: String,
    val label: String,
    val paperId: Int?,
    val topicId: Int?,
    val canUndo: Boolean,
    val undone: Boolean,
) {
    companion object {
        fun from(j: JSONObject) = ActivityItem(
            id = j.optInt("id"),
            at = j.str("at"),
            who = j.str("who"),
            via = j.str("via", "app"),
            action = j.str("action"),
            label = j.str("label"),
            paperId = j.optIntOrNull("paper_id"),
            topicId = j.optIntOrNull("topic_id"),
            canUndo = j.optBoolean("can_undo", false),
            undone = j.optBoolean("undone", false),
        )
    }
}

data class ActivityResponse(
    val activity: List<ActivityItem>,
    val nextCursor: String?,
) {
    companion object {
        fun from(j: JSONObject) = ActivityResponse(
            activity = j.arr("activity").mapObj(ActivityItem::from),
            nextCursor = j.optStr("next_cursor"),
        )
    }
}

data class JobInfo(
    val id: Int,
    val name: String,
    val paperId: Int?,
    val stage: String,
    val state: String,
    val note: String?,
    val at: String,
) {
    val isActive: Boolean get() = state == "waiting" || state == "running"

    companion object {
        fun from(j: JSONObject) = JobInfo(
            id = j.optInt("id"),
            name = j.str("name"),
            paperId = j.optIntOrNull("paper_id"),
            stage = j.str("stage"),
            state = j.str("state", "waiting"),
            note = j.optStr("note"),
            at = j.str("at"),
        )
    }
}

data class RegroupInfo(
    val state: String,
    val at: String?,
) {
    companion object {
        fun from(j: JSONObject) = RegroupInfo(
            state = j.str("state", "idle"),
            at = j.optStr("at"),
        )
    }
}

data class JobsResponse(
    val jobs: List<JobInfo>,
    val waiting: Int,
    val running: Int,
    val regroup: RegroupInfo,
) {
    companion object {
        fun from(j: JSONObject) = JobsResponse(
            jobs = j.arr("jobs").mapObj(JobInfo::from),
            waiting = j.optInt("waiting"),
            running = j.optInt("running"),
            regroup = RegroupInfo.from(j.obj("regroup")),
        )
    }
}

data class NotOpenLink(
    val text: String,
    val title: String?,
    val url: String?,
    val why: String,
) {
    companion object {
        fun from(j: JSONObject) = NotOpenLink(
            text = j.str("text"),
            title = j.optStr("title"),
            url = j.optStr("url"),
            why = j.str("why", "No open PDF available"),
        )
    }
}

data class LinkUploadResponse(
    val jobs: List<JobInfo>,
    val notOpen: List<NotOpenLink>,
) {
    companion object {
        fun from(j: JSONObject) = LinkUploadResponse(
            jobs = j.arr("jobs").mapObj(JobInfo::from),
            notOpen = j.arr("not_open").mapObj(NotOpenLink::from),
        )
    }
}

data class TrashItem(
    val id: Int,
    val title: String,
    val files: Int,
    val bytes: Long,
    val deletedAt: String,
    val expiresAt: String,
) {
    companion object {
        fun from(j: JSONObject) = TrashItem(
            id = j.optInt("id"),
            title = j.str("title", "Untitled"),
            files = j.optInt("files"),
            bytes = j.optLong("bytes"),
            deletedAt = j.str("deleted_at"),
            expiresAt = j.str("expires_at"),
        )
    }
}

data class HomeCounts(
    val papers: Int = 0,
    val files: Int = 0,
    val fields: Int = 0,
    val topics: Int = 0,
    val links: Int = 0,
    val references: Int = 0,
    val missing: Int = 0,
    val needsCheck: Int = 0,
    val failed: Int = 0,
    val mine: Int = 0,
    val published: Int = 0,
    val preprints: Int = 0,
) {
    companion object {
        fun from(j: JSONObject) = HomeCounts(
            papers = j.optInt("papers"),
            files = j.optInt("files"),
            fields = j.optInt("fields"),
            topics = j.optInt("topics"),
            links = j.optInt("links"),
            references = j.optInt("references"),
            missing = j.optInt("missing"),
            needsCheck = j.optInt("needs_check"),
            failed = j.optInt("failed"),
            mine = j.optInt("mine"),
            published = j.optInt("published"),
            preprints = j.optInt("preprints"),
        )
    }
}

data class HomeResponse(
    val counts: HomeCounts,
    val recent: List<Paper>,
    val reading: List<Paper>,
) {
    companion object {
        fun from(j: JSONObject) = HomeResponse(
            counts = HomeCounts.from(j.obj("counts")),
            recent = j.arr("recent").mapObj(Paper::from),
            reading = j.arr("reading").mapObj(Paper::from),
        )
    }
}

data class ServerSettings(
    val online: Boolean,
    val contact: String?,
    val summaries: Boolean,
    val ocr: Boolean,
    val regroupAfterS: Int,
    val theme: String,
) {
    companion object {
        fun from(j: JSONObject) = ServerSettings(
            online = j.optBoolean("online", false),
            contact = j.optStr("contact"),
            summaries = j.optBoolean("summaries", true),
            ocr = j.optBoolean("ocr", true),
            regroupAfterS = j.optInt("regroup_after_s", 45),
            theme = j.str("theme", "system"),
        )
    }
}

data class EngineState(
    val grobidReady: Boolean,
    val grobidVersion: String?,
    val ollamaReady: Boolean,
    val embedModel: String,
    val embedReady: Boolean,
    val embedDim: Int?,
    val llmModel: String,
    val llmReady: Boolean,
    val ocr: Boolean,
    val online: Boolean,
    val queueWaiting: Int,
    val queueRunning: Int,
) {
    companion object {
        fun from(j: JSONObject): EngineState {
            val g = j.obj("grobid")
            val o = j.obj("ollama")
            val e = j.obj("embed")
            val l = j.obj("llm")
            val q = j.obj("queue")
            return EngineState(
                grobidReady = g.optBoolean("ready", false),
                grobidVersion = g.optStr("version"),
                ollamaReady = o.optBoolean("ready", false),
                embedModel = e.str("model"),
                embedReady = e.optBoolean("ready", false),
                embedDim = e.optIntOrNull("loaded_dim"),
                llmModel = l.str("model"),
                llmReady = l.optBoolean("ready", false),
                ocr = j.optBoolean("ocr", false),
                online = j.optBoolean("online", false),
                queueWaiting = q.optInt("waiting"),
                queueRunning = q.optInt("running"),
            )
        }
    }
}

data class StorageInfo(
    val papers: Int,
    val files: Int,
    val pdfBytes: Long,
    val dataBytes: Long,
    val freeBytes: Long,
    val folder: String,
) {
    companion object {
        fun from(j: JSONObject) = StorageInfo(
            papers = j.optInt("papers"),
            files = j.optInt("files"),
            pdfBytes = j.optLong("pdf_bytes"),
            dataBytes = j.optLong("data_bytes"),
            freeBytes = j.optLong("free_bytes"),
            folder = j.str("folder"),
        )
    }
}

data class SettingsResponse(
    val settings: ServerSettings,
    val engine: EngineState,
    val storage: StorageInfo,
) {
    companion object {
        fun from(j: JSONObject) = SettingsResponse(
            settings = ServerSettings.from(j.obj("settings")),
            engine = EngineState.from(j.obj("engine")),
            storage = StorageInfo.from(j.obj("storage")),
        )
    }
}

data class TagInfo(
    val name: String,
    val papers: Int,
) {
    companion object {
        fun from(j: JSONObject) = TagInfo(
            name = j.str("name"),
            papers = j.optInt("papers"),
        )
    }
}

data class SearchPassage(
    val paper: PaperBrief,
    val page: Int,
    val text: String,
    val marks: List<Pair<Int, Int>>,
) {
    companion object {
        fun from(j: JSONObject) = SearchPassage(
            paper = PaperBrief.from(j.obj("paper")),
            page = j.optInt("page", 1),
            text = j.str("text"),
            marks = parseMarks(j.optJSONArray("marks")),
        )
    }
}

data class SearchJumpResponse(
    val papers: List<Paper>,
    val topics: List<Topic>,
    val passages: List<SearchPassage>,
) {
    companion object {
        fun from(j: JSONObject) = SearchJumpResponse(
            papers = j.arr("papers").mapObj(Paper::from),
            topics = j.arr("topics").mapObj(Topic::from),
            passages = j.arr("passages").mapObj(SearchPassage::from),
        )
    }
}
