package com.openvibes.refgrove

import java.io.File
import java.net.ConnectException
import java.net.UnknownHostException
import kotlin.io.path.createTempDirectory
import kotlin.math.abs
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RefgroveUnitTest {

    private fun loadFixtures(): JSONObject {
        val stream = javaClass.classLoader!!.getResourceAsStream("contract_fixtures.json")
            ?: error("Missing contract_fixtures.json")
        return JSONObject(stream.bufferedReader().use { it.readText() })
    }

    // ------------------------------------------------------------------ 1. Contract JSON fixtures

    @Test
    fun parseAllContractObjectsFromFixtures() {
        val fx = loadFixtures()

        val auth = AuthState.from(fx.getJSONObject("auth_state"))
        assertFalse(auth.needsOwner)
        assertEquals("closed", auth.registration)
        assertEquals(10, auth.passwordMin)
        assertEquals("0.1.0", auth.version)

        val user = User.from(fx.getJSONObject("auth_me").getJSONObject("user"))
        assertEquals(1, user.id)
        assertEquals("you@example.com", user.email)
        assertEquals("Researcher", user.name)

        val sessions = fx.getJSONObject("sessions").arr("sessions").mapObj(SessionInfo::from)
        assertEquals(2, sessions.size)
        assertTrue(sessions[0].current)
        assertNull(sessions[1].lastUsedAt)

        val keys = fx.getJSONObject("keys").arr("keys").mapObj(ApiKeyInfo::from)
        assertEquals(2, keys.size)
        assertEquals("add", keys[0].scope)
        assertNull(keys[1].lastUsedAt)

        val papersResp = PapersResponse.from(fx.getJSONObject("papers"))
        assertEquals(2, papersResp.papers.size)
        assertEquals("cur_60", papersResp.nextCursor)
        assertEquals(1, papersResp.facets.starred)
        assertEquals(1, papersResp.facets.needsCheck)
        assertEquals(1, papersResp.facets.failed)
        val p1 = papersResp.papers[0]
        assertEquals(101, p1.id)
        assertEquals("LLM security", p1.field?.name)
        assertEquals(1, p1.hits.size)
        assertEquals(4, p1.hits[0].page)
        assertEquals(listOf(0 to 9, 23 to 29), p1.hits[0].marks)
        // Null-heavy paper does not crash
        val p2 = papersResp.papers[1]
        assertEquals("failed", p2.stage)
        assertTrue(p2.needsCheck)
        assertNull(p2.year)
        assertNull(p2.x)
        assertEquals("Scanned PDF could not be read", p2.problem)

        val detail = PaperDetail.from(fx.getJSONObject("paper_detail"))
        assertEquals(101, detail.paper.id)
        assertEquals("USENIX Security", detail.paper.publishedVersion?.venue)
        assertEquals(1, detail.files.size)
        assertEquals("my-server", detail.files[0].found[0].computer)
        assertEquals(2, detail.sections.size)
        assertEquals("Tool outputs can hijack agent instructions.", detail.summary?.problem)
        assertEquals("qwen2.5:7b", detail.summaryModel)

        val refs = ReferencesResponse.from(fx.getJSONObject("references"))
        assertEquals(1, refs.inLibrary)
        assertEquals(2, refs.total)
        assertEquals(88, refs.references[0].paperId)
        assertEquals("arxiv:2402.00001", refs.references[1].missingKey)

        val near = fx.getJSONObject("similar").arr("near").mapObj(NearPaper::from)
        assertEquals(1, near.size)
        assertEquals(11, near[0].sharedReferences)
        assertEquals("cites", near[0].linked)

        val links = PaperLinksResponse.from(fx.getJSONObject("links"))
        assertEquals(1, links.cites.size)
        assertEquals(0, links.citedBy.size)

        val map = MapResponse.from(fx.getJSONObject("map"))
        assertEquals(7, map.version)
        assertEquals(2, map.points.size)
        assertEquals(Triple(0.25f, -0.4f, 0.15f), map.points[0].p3)
        assertEquals(1, map.similar.size)
        assertEquals(0.87f, map.similar[0].score, 0.001f)
        assertEquals(1, map.cites.size)
        assertEquals(101 to 88, map.cites[0].from to map.cites[0].to)
        assertEquals(4, map.fields[0].topics[0].hull.size)
        assertEquals(2024, map.fields[0].topics[0].yearMin)
        assertEquals(2025, map.fields[0].topics[0].yearMax)

        val locate = LocateResponse.from(fx.getJSONObject("locate"))
        assertEquals(10, locate.topicId)
        assertEquals(2, locate.near.size)

        val between = BetweenResponse.from(fx.getJSONObject("between"))
        assertEquals(2, between.path.size)
        assertEquals(2, between.points.size)

        val topicDetail = TopicDetailResponse.from(fx.getJSONObject("topic_detail"))
        assertTrue(topicDetail.topic.locked)
        assertEquals(3, topicDetail.citesOut[0].count)

        val missing = MissingResponse.from(fx.getJSONObject("missing"))
        assertEquals(1, missing.missing.size)
        assertEquals(4, missing.missing[0].count)
        assertEquals(true, missing.missing[0].openPdf)

        val cite = CiteResponse.from(fx.getJSONObject("cite"))
        assertEquals(1, cite.count)
        assertEquals(1, cite.leftOut.size)
        assertEquals(1, cite.swapped.size)
        assertTrue(cite.text.contains("@inproceedings"))

        val ask = AskResponse.from(fx.getJSONObject("ask"))
        assertTrue(ask.enough)
        assertEquals(1, ask.sources.size)
        assertEquals(4, ask.sources[0].page)

        val activity = ActivityResponse.from(fx.getJSONObject("activity"))
        assertEquals(1, activity.activity.size)
        assertTrue(activity.activity[0].canUndo)
        assertFalse(activity.activity[0].undone)

        val jobs = JobsResponse.from(fx.getJSONObject("jobs"))
        assertEquals(1, jobs.running)
        assertEquals("waiting", jobs.regroup.state)

        val linkUpload = LinkUploadResponse.from(fx.getJSONObject("link_upload"))
        assertEquals(1, linkUpload.jobs.size)
        assertEquals(1, linkUpload.notOpen.size)

        val trash = fx.getJSONObject("trash").arr("items").mapObj(TrashItem::from)
        assertEquals(1, trash.size)
        assertEquals(55, trash[0].id)

        val home = HomeResponse.from(fx.getJSONObject("home"))
        assertEquals(120, home.counts.papers)
        assertEquals(14, home.counts.missing)

        val settings = SettingsResponse.from(fx.getJSONObject("settings"))
        assertTrue(settings.settings.online)
        assertEquals("0.9.1", settings.engine.grobidVersion)
        assertEquals(768, settings.engine.embedDim)
        assertEquals(420000000L, settings.storage.pdfBytes)

        val tags = fx.getJSONObject("tags").arr("tags").mapObj(TagInfo::from)
        assertEquals("security", tags[0].name)

        val search = SearchJumpResponse.from(fx.getJSONObject("search"))
        assertEquals(1, search.passages.size)
        assertEquals(4, search.passages[0].page)
    }

    @Test
    fun parseEmptyJsonObjectsSafelyWithoutCrashing() {
        val empty = JSONObject()
        val p = Paper.from(empty)
        assertEquals("Untitled", p.title)
        assertEquals("none", p.status)
        assertNull(p.year)
        val m = MapResponse.from(empty)
        assertTrue(m.points.isEmpty())
        val d = PaperDetail.from(empty)
        assertTrue(d.files.isEmpty())
        assertNull(d.summary)
    }

    // ------------------------------------------------------------------ 2. Map math: projection, zoom, 3D, labels, hit test

    @Test
    fun projection2DFlipsYUpwardsAndZoomPreservesFocalPoint() {
        val cam = Camera2D()
        val center = MapMath.project2D(0f, 0f, cam, 1000f, 1000f)
        assertEquals(500f, center.x, 0.01f)
        assertEquals(500f, center.y, 0.01f)

        val northEast = MapMath.project2D(1f, 1f, cam, 1000f, 1000f)
        assertTrue("x > center", northEast.x > 500f)
        assertTrue("y grows upwards -> smaller screen Y", northEast.y < 500f)

        // Zooming around a focal point keeps the world point under that focal point fixed
        val focalX = 720f
        val focalY = 310f
        val scale1 = MapMath.baseScale(1000f, 1000f) * cam.zoom
        val wx = (focalX - 500f - cam.panX) / scale1
        val wy = -(focalY - 500f - cam.panY) / scale1

        val zoomed = cam.zoomAround(2.5f, focalX, focalY, 1000f, 1000f)
        val after = MapMath.project2D(wx, wy, zoomed, 1000f, 1000f)
        assertEquals(focalX, after.x, 0.5f)
        assertEquals(focalY, after.y, 0.5f)
    }

    @Test
    fun projection3DRotatesAndPreservesDepthOrdering() {
        val cam0 = Camera3D(yaw = 0f, pitch = 0f, zoom = 1f)
        val front = MapMath.project3D(0f, 0f, 0.8f, cam0, 1000f, 1000f)
        val back = MapMath.project3D(0f, 0f, -0.8f, cam0, 1000f, 1000f)
        assertTrue(front.depth > back.depth)
        assertTrue(front.depthScale > back.depthScale)

        val rotated = cam0.rotateBy(200f, 0f)
        assertTrue(rotated.yaw > 0f)
    }

    @Test
    fun labelsNearTheEdgeSlideInsteadOfBeingCut() {
        val edge = LabelCandidate("edge", "Handwriting and document archives", 980f, 500f, priority = 1f, widthPx = 300f, heightPx = 24f, colorArgb = 0xFFFFFFFF)
        val placed = MapMath.placeNonOverlappingLabels(listOf(edge), 1000f, 1000f, paddingPx = 6f).single()
        assertTrue(placed.left >= 6f && placed.right <= 994f)
    }

    @Test
    fun labelPlacementRejectsOverlapsAndRespectsPriority() {
        val candidates = listOf(
            LabelCandidate("low", "Low priority", 500f, 500f, priority = 1f, widthPx = 120f, heightPx = 24f, colorArgb = 0xFFFFFFFF),
            LabelCandidate("high", "High priority", 505f, 502f, priority = 10f, widthPx = 120f, heightPx = 24f, colorArgb = 0xFFFFFFFF),
            LabelCandidate("far", "Far away", 200f, 200f, priority = 5f, widthPx = 100f, heightPx = 24f, colorArgb = 0xFFFFFFFF),
            LabelCandidate("offscreen", "Outside", -500f, -500f, priority = 99f, widthPx = 100f, heightPx = 24f, colorArgb = 0xFFFFFFFF),
        )
        val placed = MapMath.placeNonOverlappingLabels(candidates, 1000f, 1000f, paddingPx = 6f)
        val ids = placed.map { it.id }
        assertEquals(listOf("high", "far", "low"), ids)                 // the low one moves above the high one
        assertTrue(placed.last().y < 500f)

        // Verify no two placed labels overlap
        for (i in placed.indices) {
            for (j in i + 1 until placed.size) {
                val a = placed[i]
                val b = placed[j]
                val overlap = a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top
                assertFalse("Labels must not overlap", overlap)
            }
        }
    }

    @Test
    fun labelTiersAndHitTestAndDotRadius() {
        assertEquals(LabelTier.FIELD, MapMath.labelTier(1.0f, is3D = false))
        assertEquals(LabelTier.TOPIC, MapMath.labelTier(2.5f, is3D = false))
        assertEquals(LabelTier.TITLE, MapMath.labelTier(5.0f, is3D = false))

        val r0 = MapMath.dotRadiusPx(0, 1f, 3f)
        val r20 = MapMath.dotRadiusPx(20, 1f, 3f)
        assertTrue(r20 > r0)

        val pts = listOf(
            1 to ScreenPt(100f, 100f),
            2 to ScreenPt(118f, 100f),
        )
        assertEquals(1, MapMath.hitTest(104f, 100f, pts, 30f))
        assertEquals(2, MapMath.hitTest(115f, 100f, pts, 30f))
        assertNull(MapMath.hitTest(300f, 300f, pts, 30f))
    }

    // ------------------------------------------------------------------ 3. SSE parsing

    @Test
    fun sseParserHandlesEventsAskStreamCommentsAndBadLines() {
        assertNull(SseParser.parseDataLine(""))
        assertNull(SseParser.parseDataLine(": keepalive"))
        assertNull(SseParser.parseDataLine("event: ping"))
        assertNull(SseParser.parseDataLine("data: {not json"))

        val mapLine = SseParser.parseDataLine("""data: {"type":"map","version":8,"count":42}""")!!
        val mapEv = SseParser.parseServerEvent(mapLine)
        assertEquals(ServerEvent.MapUpdated(8, 42), mapEv)

        val rmLine = SseParser.parseDataLine("""data: {"type":"paper.removed","id":77}""")!!
        assertEquals(ServerEvent.PaperRemoved(77), SseParser.parseServerEvent(rmLine))

        val deltaObj = SseParser.parseDataLine("""data: {"type":"delta","text":"Hello "}""")!!
        assertEquals(AskStreamEvent.Delta("Hello "), SseParser.parseAskEvent(deltaObj))

        val doneObj = SseParser.parseDataLine("""data: {"type":"done","answer":"Hello world","enough":false}""")!!
        assertEquals(AskStreamEvent.Done("Hello world", false), SseParser.parseAskEvent(doneObj))

        val errObj = SseParser.parseDataLine("""data: {"type":"error","detail":"LLM offline"}""")!!
        assertEquals(AskStreamEvent.Error("LLM offline"), SseParser.parseAskEvent(errObj))
    }

    // ------------------------------------------------------------------ 4. Link parsing & server normalization

    @Test
    fun serverNormalizeAndNetworkErrors() {
        assertEquals("http://100.64.0.1:8960", Api.normalize("100.64.0.1:8960/"))
        assertEquals("https://papers.example.com", Api.normalize("  https://papers.example.com/  "))
        assertThrows(IllegalArgumentException::class.java) { Api.normalize("   ") }
        assertThrows(IllegalArgumentException::class.java) { Api.normalize("http://user:pass@100.64.0.1:8960") }

        val msg1 = formatNetworkError(ConnectException("failed"))
        assertTrue(msg1.contains("Tailscale/VPN"))
        val msg2 = formatNetworkError(UnknownHostException("my-server"))
        assertTrue(msg2.contains("Tailscale/VPN"))
        val msg3 = formatNetworkError(ApiError(429, "Too many attempts"))
        assertEquals("Too many attempts", msg3)
    }

    @Test
    fun linkParserExtractsArxivDoiAndPdfUrls() {
        val shared = """
            Check out this paper https://arxiv.org/pdf/2501.01234v2.pdf
            and also https://doi.org/10.1145/1234567.1234568.
            Bare arXiv: 2403.09999 and bare DOI 10.48550/arXiv.2403.09999
            Direct PDF: https://example.org/paper.pdf
        """.trimIndent()

        val parsed = LinkParser.extractAll(shared)
        assertEquals(5, parsed.size)
        assertEquals(LinkKind.ARXIV, parsed[0].kind)
        assertEquals("arXiv:2501.01234v2", parsed[0].normalized)
        assertEquals(LinkKind.DOI, parsed[1].kind)
        assertEquals("10.1145/1234567.1234568", parsed[1].normalized)
        assertEquals("arXiv:2403.09999", parsed[2].normalized)
        assertEquals("10.48550/arXiv.2403.09999", parsed[3].normalized)
        assertEquals(LinkKind.URL, parsed[4].kind)
        assertEquals("https://example.org/paper.pdf", parsed[4].normalized)

        val norm = LinkParser.normalizeForUpload("https://arxiv.org/abs/2501.01234")
        assertEquals("arXiv:2501.01234", norm)
    }

    // ------------------------------------------------------------------ 5. Cite request builder

    @Test
    fun citeRequestBuilderHandlesStylesScopeAndPublishedOnly() {
        val p1 = CiteRequestBuilder.buildParams(
            ids = listOf(10, 12, 10),
            style = "ieee",
            publishedOnly = true,
        )
        assertEquals("10,12", p1["ids"])
        assertEquals("ieee", p1["style"])
        assertEquals("1", p1["published_only"])
        assertNull(p1["topic"])

        val p2 = CiteRequestBuilder.buildParams(topicId = 7, style = "unknown_style", publishedOnly = false)
        assertEquals("7", p2["topic"])
        assertEquals("bibtex", p2["style"])
        assertEquals("0", p2["published_only"])

        val p3 = CiteRequestBuilder.buildParams(tag = "security", style = "csl", download = true)
        assertEquals("security", p3["tag"])
        assertEquals("csl", p3["style"])
        assertEquals("1", p3["download"])
    }

    // ------------------------------------------------------------------ 6. LRU Disk Cache & OfflineRepo

    @Test
    fun lruDiskCacheEvictsOldestUnpinnedAndPersistsAcrossReload() {
        val tmpDir: File = createTempDirectory("refgrove-cache-test").toFile()
        try {
            val cache = LruDiskCache(tmpDir, maxBytes = 100L)
            cache.put("a", ByteArray(40) { 1 }, nowMs = 1000L)
            cache.put("b", ByteArray(40) { 2 }, nowMs = 2000L)
            // Touch "a" so "b" becomes least recently used
            assertNotNull(cache.getBytes("a", nowMs = 3000L))
            // Adding "c" (40 bytes) exceeds 100 bytes -> must evict "b"
            cache.put("c", ByteArray(40) { 3 }, nowMs = 4000L)

            assertTrue(cache.has("a"))
            assertFalse(cache.has("b"))
            assertTrue(cache.has("c"))
            assertEquals(80L, cache.totalBytes())

            // Reload from disk index
            val reloaded = LruDiskCache(tmpDir, maxBytes = 100L)
            assertTrue(reloaded.has("a"))
            assertTrue(reloaded.has("c"))
            assertEquals(80L, reloaded.totalBytes())
        } finally {
            tmpDir.deleteRecursively()
        }
    }

    @Test
    fun offlineRepoStoresMapEtagPapersAndPdfs() {
        val tmpDir: File = createTempDirectory("refgrove-offline-test").toFile()
        try {
            val repo = OfflineRepo(tmpDir, maxBytes = 1024L * 1024L)
            repo.putMap(JSONObject("""{"version":3,"points":[]}"""), "\"etag-3\"")
            assertEquals(3, repo.getMap()?.optInt("version"))
            assertEquals("\"etag-3\"", repo.getMapEtag())

            val pdfBytes = "%PDF-1.4\nhello".toByteArray()
            val saved = repo.putPdf(101, "sha123", pdfBytes)
            assertTrue(saved.exists())
            assertArrayEquals(pdfBytes, repo.getPdf(101, "sha123")?.readBytes())
            assertArrayEquals(pdfBytes, repo.getPdf(101, null)?.readBytes())
        } finally {
            tmpDir.deleteRecursively()
        }
    }

    // ------------------------------------------------------------------ 7. Debug test hook parser

    @Test
    fun testHookParserCoversEveryRequiredHook() {
        assertEquals(TestHookTarget.Map2D, TestHookParser.parse("map"))
        assertEquals(TestHookTarget.Map3D, TestHookParser.parse("map3d"))
        assertEquals(TestHookTarget.MapPaper("101"), TestHookParser.parse("map:101"))
        assertEquals(TestHookTarget.MapThought("tool poisoning"), TestHookParser.parse("thought:tool poisoning"))
        assertEquals(TestHookTarget.Topics, TestHookParser.parse("topics"))
        assertEquals(TestHookTarget.TopicDetail("5"), TestHookParser.parse("topic:5"))
        assertEquals(TestHookTarget.TopicDetail("first"), TestHookParser.parse("topic:first"))
        assertEquals(TestHookTarget.Papers(""), TestHookParser.parse("papers"))
        assertEquals(TestHookTarget.Papers("injection"), TestHookParser.parse("papers:injection"))
        assertEquals(TestHookTarget.PaperDetail("101"), TestHookParser.parse("paper:101"))
        assertEquals(TestHookTarget.PaperDetail("first"), TestHookParser.parse("paper:first"))
        assertEquals(TestHookTarget.PdfPage("101", 4), TestHookParser.parse("pdf:101:4"))
        assertEquals(TestHookTarget.Missing, TestHookParser.parse("missing"))
        assertEquals(TestHookTarget.Ask(""), TestHookParser.parse("ask"))
        assertEquals(TestHookTarget.Ask("how does fencing work?"), TestHookParser.parse("ask:how does fencing work?"))
        assertEquals(TestHookTarget.Cite("101"), TestHookParser.parse("cite:101"))
        assertEquals(TestHookTarget.Add, TestHookParser.parse("add"))
        assertEquals(TestHookTarget.Activity, TestHookParser.parse("activity"))
        assertEquals(TestHookTarget.Trash, TestHookParser.parse("trash"))
        assertEquals(TestHookTarget.Settings, TestHookParser.parse("settings"))
        assertEquals(TestHookTarget.Keys, TestHookParser.parse("keys"))
        assertNull(TestHookParser.parse(""))
        assertNull(TestHookParser.parse(null))
    }

    @Test
    fun timesReadLikeAPersonSaysThem() {
        val now = java.time.Instant.parse("2026-03-10T12:00:00Z")
        assertEquals("just now", formatWhen("2026-03-10T11:59:30Z", now))
        assertEquals("5 min ago", formatWhen("2026-03-10T11:55:00+00:00", now))
        assertEquals("1 day ago", formatWhen("2026-03-09T10:00:00Z", now))
        assertEquals("in 26 days", formatWhen("2026-04-05T13:00:00Z", now))
        assertEquals("not a time", formatWhen("not a time", now))
    }
}
