package com.openvibes.refgrove

import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withContext
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

class ApiError(
    val code: Int,
    message: String,
    val errorCode: String? = null,
    val body: JSONObject? = null,
) : IOException(message)

data class EtagJson(
    val json: JSONObject?,
    val etag: String?,
    val notModified: Boolean,
)

data class UploadFilePart(
    val fileName: String,
    val bytes: ByteArray,
    val mime: String = "application/pdf",
)

class Api(val base: String, private val token: String? = null) {
    private val origin = base.toHttpUrl()

    val mediaClient: OkHttpClient =
        client.newBuilder()
            .addInterceptor { chain ->
                val req = chain.request()
                val url = req.url
                val local = url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
                chain.proceed(
                    if (local && token != null && url.queryParameter("sig") == null)
                        req.newBuilder().header("Authorization", "Bearer $token").build()
                    else req
                )
            }
            .build()

    fun resolveUrl(path: String?): String? {
        if (path.isNullOrBlank()) return null
        return origin.resolve(path)?.toString()
    }

    private fun request(path: String, params: Map<String, String> = emptyMap()): Request.Builder {
        val clean = path.trimStart('/')
        val url = "$base/api/v1/$clean".toHttpUrl().newBuilder()
        params.filterValues { it.isNotBlank() }.forEach { (k, v) -> url.addQueryParameter(k, v) }
        return Request.Builder().url(url.build()).apply {
            token?.let { header("Authorization", "Bearer $it") }
        }
    }

    suspend fun get(path: String, params: Map<String, String> = emptyMap()): JSONObject =
        callJson(request(path, params).build())

    suspend fun getWithEtag(path: String, etag: String? = null): EtagJson =
        withContext(Dispatchers.IO) {
            val rb = request(path)
            if (!etag.isNullOrBlank()) rb.header("If-None-Match", etag)
            client.newCall(rb.build()).execute().use { r ->
                if (r.code == 304) {
                    return@withContext EtagJson(null, r.header("ETag") ?: etag, notModified = true)
                }
                val raw = r.body?.string().orEmpty()
                if (!r.isSuccessful) throw parseError(r.code, raw)
                val obj = try {
                    if (raw.isBlank()) JSONObject() else JSONObject(raw)
                } catch (e: org.json.JSONException) {
                    throw IOException("Server returned an unreadable Refgrove response.", e)
                }
                EtagJson(obj, r.header("ETag"), notModified = false)
            }
        }

    suspend fun post(path: String, body: JSONObject = JSONObject()): JSONObject =
        write(path, body, "POST")

    suspend fun patch(path: String, body: JSONObject = JSONObject()): JSONObject =
        write(path, body, "PATCH")

    suspend fun put(path: String, body: JSONObject = JSONObject()): JSONObject =
        write(path, body, "PUT")

    suspend fun delete(path: String, params: Map<String, String> = emptyMap(), body: JSONObject? = null): JSONObject {
        val req = request(path, params)
        if (body != null) {
            req.method("DELETE", body.toString().toRequestBody(JSON_MEDIA))
        } else {
            req.delete()
        }
        return callJson(req.build())
    }

    suspend fun write(path: String, body: JSONObject = JSONObject(), method: String = "POST"): JSONObject =
        callJson(
            request(path)
                .method(method, body.toString().toRequestBody(JSON_MEDIA))
                .build()
        )

    suspend fun getBytes(path: String, params: Map<String, String> = emptyMap()): ByteArray =
        withContext(Dispatchers.IO) {
            longClient.newCall(request(path, params).build()).execute().use { r ->
                if (!r.isSuccessful) {
                    val raw = r.body?.string().orEmpty()
                    throw parseError(r.code, raw)
                }
                r.body?.bytes() ?: ByteArray(0)
            }
        }

    suspend fun getBytesAbsolute(relativeOrFullUrl: String): ByteArray =
        withContext(Dispatchers.IO) {
            val full = resolveUrl(relativeOrFullUrl) ?: throw IOException("Invalid URL")
            val req = Request.Builder().url(full).apply {
                if (token != null && !full.contains("sig=")) header("Authorization", "Bearer $token")
            }.build()
            longClient.newCall(req).execute().use { r ->
                if (!r.isSuccessful) {
                    val raw = r.body?.string().orEmpty()
                    throw parseError(r.code, raw)
                }
                r.body?.bytes() ?: ByteArray(0)
            }
        }

    suspend fun uploadPapers(
        files: List<UploadFilePart>,
        originJson: String? = null,
    ): JSONObject = withContext(Dispatchers.IO) {
        val mb = MultipartBody.Builder().setType(MultipartBody.FORM)
        for (part in files) {
            mb.addFormDataPart("file", part.fileName, part.bytes.toRequestBody(part.mime.toMediaType()))
        }
        if (!originJson.isNullOrBlank()) {
            mb.addFormDataPart("origin", originJson)
        }
        val req = request("papers").post(mb.build()).build()
        longClient.newCall(req).execute().use { r ->
            val raw = r.body?.string().orEmpty()
            if (!r.isSuccessful) throw parseError(r.code, raw)
            if (raw.isBlank()) JSONObject() else JSONObject(raw)
        }
    }

    private suspend fun callJson(req: Request): JSONObject =
        withContext(Dispatchers.IO) {
            client.newCall(req).execute().use { r ->
                val raw = r.body?.string().orEmpty()
                if (!r.isSuccessful) throw parseError(r.code, raw)
                try {
                    if (raw.isBlank()) JSONObject() else JSONObject(raw)
                } catch (e: org.json.JSONException) {
                    throw IOException("Server returned an unreadable Refgrove response.", e)
                }
            }
        }

    /** SSE live event stream: GET /api/v1/events */
    fun events(): Flow<ServerEvent> =
        callbackFlow {
            val call = streams.newCall(
                request("events").header("Accept", "text/event-stream").build()
            )
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    close(e)
                }

                override fun onResponse(call: Call, response: Response) {
                    try {
                        response.use { r ->
                            if (!r.isSuccessful) throw parseError(r.code, r.body?.string().orEmpty())
                            trySend(ServerEvent.Connected)
                            val src = r.body!!.source()
                            while (!call.isCanceled()) {
                                val line = src.readUtf8Line() ?: break
                                SseParser.parseDataLine(line)?.let { obj ->
                                    trySend(SseParser.parseServerEvent(obj))
                                }
                            }
                        }
                        close(IOException("Stream ended"))
                    } catch (e: Exception) {
                        close(e)
                    }
                }
            })
            awaitClose { call.cancel() }
        }

    /** Streaming POST /api/v1/ask with stream=true */
    fun askStream(
        question: String,
        paperIds: List<Int>? = null,
        topicId: Int? = null,
    ): Flow<AskStreamEvent> = callbackFlow {
        val body = JSONObject().apply {
            put("question", question)
            put("stream", true)
            if (!paperIds.isNullOrEmpty()) {
                val arr = org.json.JSONArray()
                paperIds.forEach { arr.put(it) }
                put("paper_ids", arr)
            }
            if (topicId != null) put("topic_id", topicId)
        }
        val req = request("ask")
            .header("Accept", "text/event-stream")
            .post(body.toString().toRequestBody(JSON_MEDIA))
            .build()
        val call = streams.newCall(req)
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                close(e)
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { r ->
                        if (!r.isSuccessful) throw parseError(r.code, r.body?.string().orEmpty())
                        val contentType = r.header("Content-Type").orEmpty()
                        if (contentType.contains("application/json", ignoreCase = true)) {
                            val raw = r.body?.string().orEmpty()
                            val resp = AskResponse.from(JSONObject(raw))
                            trySend(AskStreamEvent.Sources(resp.sources))
                            trySend(AskStreamEvent.Done(resp.answer, resp.enough))
                        } else {
                            val src = r.body!!.source()
                            while (!call.isCanceled()) {
                                val line = src.readUtf8Line() ?: break
                                SseParser.parseDataLine(line)?.let { obj ->
                                    SseParser.parseAskEvent(obj)?.let { trySend(it) }
                                }
                            }
                        }
                    }
                    close()
                } catch (e: Exception) {
                    close(e)
                }
            }
        })
        awaitClose { call.cancel() }
    }

    private fun parseError(code: Int, raw: String): ApiError {
        val obj = runCatching { JSONObject(raw) }.getOrNull()
        val detail = obj?.optStr("detail") ?: "Server returned HTTP $code"
        val errCode = obj?.optStr("code")
        return ApiError(code, detail, errCode, obj)
    }

    companion object {
        private val JSON_MEDIA = "application/json".toMediaType()

        private val client = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(45, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .callTimeout(60, TimeUnit.SECONDS)
            .build()

        private val longClient = client.newBuilder()
            .readTimeout(120, TimeUnit.SECONDS)
            .writeTimeout(120, TimeUnit.SECONDS)
            .callTimeout(180, TimeUnit.SECONDS)
            .build()

        private val streams = client.newBuilder()
            .callTimeout(0, TimeUnit.SECONDS)
            .readTimeout(90, TimeUnit.SECONDS)
            .build()

        fun normalize(raw: String): String {
            var s = raw.trim().trimEnd('/')
            if (s.isEmpty()) throw IllegalArgumentException("Enter a server address.")
            if (!s.startsWith("http://") && !s.startsWith("https://")) {
                s = "http://$s"
            }
            val url = s.toHttpUrl()
            require(
                url.username.isEmpty() &&
                    url.password.isEmpty() &&
                    url.query == null &&
                    url.fragment == null
            ) {
                "Enter the server address without credentials, query, or fragment."
            }
            return url.toString().trimEnd('/')
        }
    }
}
