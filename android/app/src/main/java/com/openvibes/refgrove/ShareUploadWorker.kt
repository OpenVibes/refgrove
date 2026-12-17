package com.openvibes.refgrove

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.OpenableColumns
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.*
import java.io.File
import java.io.IOException
import kotlinx.coroutines.delay

object RefgroveNotify {
    const val CHANNEL_PROGRESS = "uploads_progress"
    const val CHANNEL_DONE = "uploads_done"

    fun ensureChannels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL_PROGRESS, "Adding papers", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "Quiet progress while shared PDFs or links upload"
                    setSound(null, null)
                },
                NotificationChannel(CHANNEL_DONE, "Placed papers", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Notification when a shared paper is placed on your map"
                },
            )
        )
    }

    fun hasPermission(context: Context): Boolean =
        Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED

    fun buildNotification(
        context: Context,
        channel: String,
        title: String,
        body: String,
        paperId: Int? = null,
        ongoing: Boolean = false,
    ): Notification {
        ensureChannels(context)
        val open = Intent(context, MainActivity::class.java).apply {
            action = "com.openvibes.refgrove.OPEN"
            if (paperId != null) putExtra("open_paper_id", paperId)
            addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        val pi = PendingIntent.getActivity(
            context,
            paperId ?: 0,
            open,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setOngoing(ongoing)
            .setSilent(ongoing)
            .setAutoCancel(!ongoing)
            .setOnlyAlertOnce(ongoing)
            .setContentIntent(pi)
            .build()
    }

    fun post(
        context: Context,
        channel: String,
        id: Int,
        title: String,
        body: String,
        paperId: Int? = null,
        ongoing: Boolean = false,
    ) {
        if (!hasPermission(context)) return
        context.getSystemService(NotificationManager::class.java)
            .notify(id, buildNotification(context, channel, title, body, paperId, ongoing))
    }

    fun cancel(context: Context, id: Int) {
        context.getSystemService(NotificationManager::class.java).cancel(id)
    }
}

object ShareUploader {
    /**
     * Copies shared PDF URIs into cache synchronously (while temporary URI permissions are valid)
     * and enqueues a WorkManager job that survives leaving the app.
     */
    fun enqueuePdfUris(context: Context, uris: List<Uri>): Int {
        val dir = File(context.cacheDir, "share_uploads").apply { mkdirs() }
        val stagedPaths = mutableListOf<String>()
        val stagedNames = mutableListOf<String>()

        for ((idx, uri) in uris.withIndex()) {
            val displayName = runCatching {
                context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val col = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (c.moveToFirst() && col >= 0) c.getString(col) else null
                }
            }.getOrNull() ?: uri.lastPathSegment?.substringAfterLast('/') ?: "shared-${idx + 1}.pdf"

            val safeName = if (displayName.endsWith(".pdf", ignoreCase = true)) displayName else "$displayName.pdf"
            val tmpFile = File(dir, "${System.currentTimeMillis()}-$idx.pdf")
            val copied = runCatching {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    tmpFile.outputStream().use { output -> input.copyTo(output) }
                    true
                } ?: false
            }.getOrDefault(false)
            if (copied && tmpFile.length() > 0L) {
                stagedPaths.add(tmpFile.absolutePath)
                stagedNames.add(safeName)
            }
        }

        if (stagedPaths.isEmpty()) return 0

        val data = workDataOf(
            ShareUploadWorker.KEY_KIND to "pdf",
            ShareUploadWorker.KEY_PATHS to stagedPaths.toTypedArray(),
            ShareUploadWorker.KEY_NAMES to stagedNames.toTypedArray(),
        )
        val req = OneTimeWorkRequestBuilder<ShareUploadWorker>()
            .setInputData(data)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueue(req)
        return stagedPaths.size
    }

    fun enqueueSharedText(context: Context, rawText: String): Boolean {
        val normalized = LinkParser.normalizeForUpload(rawText)
        if (normalized.isBlank()) return false
        val data = workDataOf(
            ShareUploadWorker.KEY_KIND to "link",
            ShareUploadWorker.KEY_LINK_TEXT to normalized,
        )
        val req = OneTimeWorkRequestBuilder<ShareUploadWorker>()
            .setInputData(data)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueue(req)
        return true
    }
}

class ShareUploadWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val c = applicationContext
        val api = Store(c).api() ?: return Result.failure()
        val notifId = 7100 + (id.hashCode() and 0x3FF)

        val kind = inputData.getString(KEY_KIND).orEmpty()
        RefgroveNotify.post(
            c,
            RefgroveNotify.CHANNEL_PROGRESS,
            notifId,
            "Adding to Refgrove…",
            if (kind == "pdf") "Uploading PDF" else "Fetching open copy",
            ongoing = true,
        )

        return try {
            val jobs: List<JobInfo>
            var notOpenNote: String? = null
            if (kind == "pdf") {
                val paths = inputData.getStringArray(KEY_PATHS).orEmpty()
                val names = inputData.getStringArray(KEY_NAMES).orEmpty()
                val parts = paths.mapIndexedNotNull { idx, p ->
                    val f = File(p)
                    if (!f.exists()) null
                    else UploadFilePart(names.getOrElse(idx) { f.name }, f.readBytes())
                }
                if (parts.isEmpty()) {
                    RefgroveNotify.cancel(c, notifId)
                    return Result.failure()
                }
                val origin = json("computer" to "Android share", "path" to parts.first().fileName).toString()
                val res = api.uploadPapers(parts, originJson = origin)
                jobs = res.arr("jobs").mapObj(JobInfo::from)
                paths.forEach { runCatching { File(it).delete() } }
            } else {
                val text = inputData.getString(KEY_LINK_TEXT).orEmpty()
                if (text.isBlank()) {
                    RefgroveNotify.cancel(c, notifId)
                    return Result.failure()
                }
                val resp = LinkUploadResponse.from(api.post("papers/link", json("text" to text)))
                jobs = resp.jobs
                if (jobs.isEmpty() && resp.notOpen.isNotEmpty()) {
                    notOpenNote = resp.notOpen.first().why
                }
            }

            if (jobs.isEmpty()) {
                RefgroveNotify.cancel(c, notifId)
                RefgroveNotify.post(
                    c,
                    RefgroveNotify.CHANNEL_DONE,
                    notifId + 1,
                    "Couldn't add link",
                    notOpenNote ?: "No open PDF was found for that link.",
                )
                return Result.success()
            }

            val paperId = jobs.firstNotNullOfOrNull { it.paperId }
            var placedTitle = jobs.first().name.ifBlank { "New paper" }
            var placedNextTo: String? = null

            // Wait briefly for embedding & placement so we can report "Placed next to …"
            if (paperId != null) {
                val deadline = System.currentTimeMillis() + 55_000L
                while (System.currentTimeMillis() < deadline) {
                    val detail = runCatching { PaperDetail.from(api.get("papers/$paperId")) }.getOrNull()
                    if (detail != null) {
                        placedTitle = detail.paper.title
                        if (detail.paper.stage == "ready" || detail.paper.x != null) {
                            val sim = runCatching {
                                api.get("papers/$paperId/similar", mapOf("limit" to "1")).arr("near").mapObj(NearPaper::from)
                            }.getOrNull()
                            placedNextTo = sim?.firstOrNull()?.paper?.title
                                ?: detail.paper.topic?.name
                            break
                        }
                        if (detail.paper.stage == "failed") break
                    }
                    delay(3000)
                }
            }

            RefgroveNotify.cancel(c, notifId)
            val headline = if (jobs.size > 1) "Added ${jobs.size} papers" else placedTitle
            val body = if (!placedNextTo.isNullOrBlank()) {
                "Placed next to $placedNextTo"
            } else {
                "Added to your library"
            }
            RefgroveNotify.post(
                c,
                RefgroveNotify.CHANNEL_DONE,
                notifId + 1,
                headline,
                body,
                paperId = paperId,
            )
            Result.success()
        } catch (e: IOException) {
            RefgroveNotify.cancel(c, notifId)
            if (runAttemptCount < 2) Result.retry() else {
                RefgroveNotify.post(
                    c,
                    RefgroveNotify.CHANNEL_DONE,
                    notifId + 1,
                    "Upload failed",
                    formatNetworkError(e, "Couldn't reach Refgrove"),
                )
                Result.failure()
            }
        } catch (e: Exception) {
            RefgroveNotify.cancel(c, notifId)
            Result.failure()
        }
    }

    companion object {
        const val KEY_KIND = "kind"
        const val KEY_PATHS = "paths"
        const val KEY_NAMES = "names"
        const val KEY_LINK_TEXT = "link_text"
    }
}
