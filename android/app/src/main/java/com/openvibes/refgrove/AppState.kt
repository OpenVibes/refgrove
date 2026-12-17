package com.openvibes.refgrove

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import coil.ImageLoader

sealed class Route {
    data class Map(
        val start3D: Boolean = false,
        val focusPaperId: Int? = null,
        val initialThought: String? = null,
    ) : Route()

    data object Topics : Route()
    data class TopicView(val topicId: Int) : Route()
    data class Papers(
        val initialQuery: String = "",
        val filterTopicId: Int? = null,
        val filterFieldId: Int? = null,
    ) : Route()

    data class PaperView(
        val paperId: Int,
        val openPdf: Boolean = false,
        val initialPage: Int? = null,
    ) : Route()

    data class Ask(
        val initialQuestion: String = "",
        val paperId: Int? = null,
        val topicId: Int? = null,
        val scopeLabel: String? = null,
    ) : Route()

    data object More : Route()
    data object Missing : Route()
    data object Add : Route()
    data object Activity : Route()
    data object Trash : Route()
    data class Settings(val scrollToKeys: Boolean = false) : Route()
}

data class CiteRequest(
    val ids: List<Int> = emptyList(),
    val topicId: Int? = null,
    val tag: String? = null,
    val label: String = "Cite",
)

@Immutable
data class RefgroveEnv(
    val api: Api,
    val store: Store,
    val images: ImageLoader,
    val offlineMode: Boolean,
    val refreshTick: Int,
    val mapVersionTick: Int,
    val themeMode: String,
    val activeJobs: Map<Int, JobInfo>,
    val engineState: EngineState?,
    val navigate: (Route) -> Unit,
    val goBack: () -> Unit,
    val openPaper: (paperId: Int, openPdf: Boolean, page: Int?) -> Unit,
    val openCite: (CiteRequest) -> Unit,
    val setTheme: (String) -> Unit,
    val showSnack: (String) -> Unit,
    val triggerRefresh: () -> Unit,
    val logout: () -> Unit,
)

val LocalEnv = staticCompositionLocalOf<RefgroveEnv> {
    error("LocalEnv not provided")
}
