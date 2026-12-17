package com.openvibes.refgrove

import java.io.File
import java.security.MessageDigest
import org.json.JSONArray
import org.json.JSONObject

/**
 * Disk-backed LRU cache for offline PDFs, map snapshots, and library lists.
 * Enforces [maxBytes] by evicting least-recently-used entries.
 */
class LruDiskCache(
    private val dir: File,
    @Volatile var maxBytes: Long = DEFAULT_MAX_BYTES,
) {
    private val indexFile = File(dir, "index.json")
    private val lock = Any()

    data class Entry(
        val key: String,
        val fileName: String,
        val size: Long,
        var lastUsedMs: Long,
        val pinned: Boolean = false,
    )

    private val entries = linkedMapOf<String, Entry>()

    init {
        dir.mkdirs()
        loadIndex()
    }

    private fun safeFileName(key: String): String {
        val md = MessageDigest.getInstance("SHA-256").digest(key.toByteArray())
        return md.joinToString("") { "%02x".format(it) }
    }

    private fun loadIndex() {
        synchronized(lock) {
            entries.clear()
            if (!indexFile.exists()) return
            runCatching {
                val arr = JSONArray(indexFile.readText())
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val key = o.str("key")
                    val fn = o.str("file")
                    val f = File(dir, fn)
                    if (key.isNotEmpty() && f.exists()) {
                        entries[key] = Entry(
                            key = key,
                            fileName = fn,
                            size = f.length(),
                            lastUsedMs = o.optLong("used", f.lastModified()),
                            pinned = o.optBoolean("pinned"),
                        )
                    }
                }
            }
        }
    }

    private fun saveIndexLocked() {
        val arr = JSONArray()
        for (e in entries.values) {
            arr.put(
                json(
                    "key" to e.key,
                    "file" to e.fileName,
                    "size" to e.size,
                    "used" to e.lastUsedMs,
                    "pinned" to e.pinned,
                )
            )
        }
        val tmp = File(dir, "index.json.tmp")
        tmp.writeText(arr.toString())
        tmp.renameTo(indexFile)
    }

    fun put(key: String, bytes: ByteArray, pinned: Boolean = false, nowMs: Long = System.currentTimeMillis()): File =
        synchronized(lock) {
            dir.mkdirs()
            val fn = safeFileName(key)
            val target = File(dir, fn)
            target.writeBytes(bytes)
            entries[key] = Entry(
                key = key,
                fileName = fn,
                size = bytes.size.toLong(),
                lastUsedMs = nowMs,
                pinned = pinned || (entries[key]?.pinned == true),
            )
            evictLocked(protectedKey = key)
            saveIndexLocked()
            target
        }

    fun getFile(key: String, nowMs: Long = System.currentTimeMillis()): File? =
        synchronized(lock) {
            val e = entries[key] ?: return null
            val f = File(dir, e.fileName)
            if (!f.exists()) {
                entries.remove(key)
                saveIndexLocked()
                return null
            }
            e.lastUsedMs = nowMs
            saveIndexLocked()
            f
        }

    fun getBytes(key: String, nowMs: Long = System.currentTimeMillis()): ByteArray? =
        getFile(key, nowMs)?.readBytes()

    fun has(key: String): Boolean = synchronized(lock) {
        val e = entries[key] ?: return false
        File(dir, e.fileName).exists()
    }

    fun totalBytes(): Long = synchronized(lock) { entries.values.sumOf { it.size } }

    fun pdfBytes(): Long = synchronized(lock) {
        entries.values.filter { it.key.startsWith("pdf:") }.sumOf { it.size }
    }

    fun pdfCount(): Int = synchronized(lock) {
        entries.values.count { it.key.startsWith("pdf:") }
    }

    fun entryCount(): Int = synchronized(lock) { entries.size }

    fun setLimit(bytes: Long) = synchronized(lock) {
        maxBytes = bytes.coerceAtLeast(1L)
        evictLocked(protectedKey = null)
        saveIndexLocked()
    }

    fun clear() = synchronized(lock) {
        for (e in entries.values) File(dir, e.fileName).delete()
        entries.clear()
        saveIndexLocked()
    }

    private fun evictLocked(protectedKey: String?) {
        var total = entries.values.sumOf { it.size }
        if (total <= maxBytes) return
        val unpinned = entries.values
            .filter { !it.pinned && it.key != protectedKey }
            .sortedBy { it.lastUsedMs }
        for (e in unpinned) {
            if (total <= maxBytes) break
            File(dir, e.fileName).delete()
            entries.remove(e.key)
            total -= e.size
        }
        if (total > maxBytes) {
            val pinned = entries.values
                .filter { it.pinned && it.key != protectedKey }
                .sortedBy { it.lastUsedMs }
            for (e in pinned) {
                if (total <= maxBytes) break
                File(dir, e.fileName).delete()
                entries.remove(e.key)
                total -= e.size
            }
        }
    }

    companion object {
        const val DEFAULT_MAX_BYTES = 500L * 1024L * 1024L
    }
}

class OfflineRepo(rootDir: File, maxBytes: Long = LruDiskCache.DEFAULT_MAX_BYTES) {
    val cache = LruDiskCache(File(rootDir, "lru"), maxBytes)

    fun putJson(key: String, json: JSONObject, pinned: Boolean = false) {
        cache.put("json:$key", json.toString().toByteArray(Charsets.UTF_8), pinned = pinned)
    }

    fun getJson(key: String): JSONObject? =
        cache.getBytes("json:$key")?.let { runCatching { JSONObject(String(it, Charsets.UTF_8)) }.getOrNull() }

    fun putMap(json: JSONObject, etag: String?) {
        putJson("map", json, pinned = true)
        if (!etag.isNullOrBlank()) {
            cache.put("meta:map_etag", etag.toByteArray(Charsets.UTF_8), pinned = true)
        }
    }

    fun getMap(): JSONObject? = getJson("map")

    fun getMapEtag(): String? = cache.getBytes("meta:map_etag")?.toString(Charsets.UTF_8)

    fun putPapersList(json: JSONObject) = putJson("papers_list", json, pinned = true)
    fun getPapersList(): JSONObject? = getJson("papers_list")

    fun putTopics(json: JSONObject) = putJson("topics", json, pinned = true)
    fun getTopics(): JSONObject? = getJson("topics")

    fun putPaperDetail(paperId: Int, json: JSONObject) = putJson("paper_$paperId", json, pinned = false)
    fun getPaperDetail(paperId: Int): JSONObject? = getJson("paper_$paperId")

    fun putPdf(paperId: Int, fileKey: String?, bytes: ByteArray, pinned: Boolean = false): File {
        val key = "pdf:$paperId:${fileKey ?: "main"}"
        val file = cache.put(key, bytes, pinned = pinned)
        cache.put("pdf_latest:$paperId", key.toByteArray(Charsets.UTF_8), pinned = pinned)
        return file
    }

    fun getPdf(paperId: Int, fileKey: String? = null): File? {
        if (!fileKey.isNullOrBlank()) {
            cache.getFile("pdf:$paperId:$fileKey")?.let { return it }
        }
        val latestKey = cache.getBytes("pdf_latest:$paperId")?.toString(Charsets.UTF_8) ?: return null
        return cache.getFile(latestKey)
    }

    fun clearAll() {
        cache.clear()
    }
}
