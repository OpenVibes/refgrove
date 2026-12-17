package com.openvibes.refgrove

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import coil.ImageLoader
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.retryWhen
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private var pendingIntent by mutableStateOf<Intent?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) pendingIntent = intent

        setContent {
            val store = remember { Store(this) }
            var themeMode by remember {
                mutableStateOf(
                    if (BuildConfig.DEBUG) {
                        intent?.getStringExtra("test_theme")?.takeIf { it in listOf("dark", "light", "system") }
                            ?: store.themeMode
                    } else store.themeMode
                )
            }

            LaunchedEffect(pendingIntent) {
                if (BuildConfig.DEBUG) {
                    pendingIntent?.getStringExtra("test_theme")?.let { t ->
                        if (t in listOf("dark", "light", "system")) themeMode = t
                    }
                }
            }

            RefgroveTheme(themeMode) {
                val p = LocalPalette.current
                Surface(modifier = Modifier.fillMaxSize(), color = p.ground) {
                    var api by remember { mutableStateOf(store.api()) }

                    LaunchedEffect(pendingIntent) {
                        if (BuildConfig.DEBUG && api != null && pendingIntent?.hasExtra("test_server") == true) {
                            val ts = runCatching { Api.normalize(pendingIntent?.getStringExtra("test_server").orEmpty()) }.getOrNull()
                            val te = pendingIntent?.getStringExtra("test_email").orEmpty().trim()
                            if ((ts != null && ts != store.server) || (te.isNotEmpty() && te != store.email)) {
                                store.clearSession()
                                api = null
                            }
                        }
                    }

                    if (api == null) {
                        SignInScreen(store, pendingIntent) { base, result ->
                            store.saveSession(base, result)
                            api = store.api()
                        }
                    } else {
                        key(api) {
                            RefgroveShell(
                                api = api!!,
                                store = store,
                                themeMode = themeMode,
                                setTheme = {
                                    themeMode = it
                                    store.themeMode = it
                                },
                                incomingIntent = pendingIntent,
                                onIntentConsumed = { pendingIntent = null },
                                onLogout = {
                                    store.clearSession()
                                    api = null
                                    pendingIntent = null
                                },
                            )
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingIntent = intent
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RefgroveShell(
    api: Api,
    store: Store,
    themeMode: String,
    setTheme: (String) -> Unit,
    incomingIntent: Intent?,
    onIntentConsumed: () -> Unit,
    onLogout: () -> Unit,
) {
    val context = LocalContext.current
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val snackbar = remember { SnackbarHostState() }

    val images = remember(api) {
        ImageLoader.Builder(context)
            .okHttpClient(api.mediaClient)
            .respectCacheHeaders(false)
            .build()
    }
    DisposableEffect(images) { onDispose { images.shutdown() } }

    fun signOut() {
        images.memoryCache?.clear()
        runCatching { images.diskCache?.clear() }
        onLogout()
    }

    val backStack = remember { mutableStateListOf<Route>(Route.Map()) }
    val currentRoute = backStack.lastOrNull() ?: Route.Map()

    var offlineMode by remember { mutableStateOf(false) }
    var refreshTick by remember { mutableIntStateOf(0) }
    var mapVersionTick by remember { mutableIntStateOf(0) }
    var citeRequest by remember { mutableStateOf<CiteRequest?>(null) }
    val activeJobs = remember { mutableStateMapOf<Int, JobInfo>() }
    var engineState by remember { mutableStateOf<EngineState?>(null) }

    val notifPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {}

    fun showSnack(msg: String) {
        scope.launch { snackbar.showSnackbar(msg, duration = SnackbarDuration.Short) }
    }

    fun isTopTabRoute(r: Route): Boolean =
        r is Route.Map || r is Route.Topics || r is Route.Papers || r is Route.Ask || r is Route.More

    fun navigate(route: Route) {
        if (isTopTabRoute(route)) {
            backStack.clear()
            backStack.add(route)
        } else {
            if (backStack.lastOrNull() != route) backStack.add(route)
        }
    }

    fun goBack() {
        if (backStack.size > 1) {
            backStack.removeAt(backStack.lastIndex)
        } else if (currentRoute !is Route.Map) {
            backStack.clear()
            backStack.add(Route.Map())
        }
    }

    // Live SSE event stream: GET /api/v1/events
    LaunchedEffect(api) {
        RefgroveNotify.ensureChannels(context)
        var connectedBefore = false
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            api.events()
                .retryWhen { cause, _ ->
                    if (cause is ApiError && cause.code == 401) {
                        signOut()
                        false
                    } else {
                        offlineMode = true
                        delay(3000)
                        true
                    }
                }
                .catch { }
                .collect { ev ->
                    if (offlineMode) offlineMode = false
                    when (ev) {
                        ServerEvent.Connected -> if (connectedBefore) {
                            refreshTick++
                            mapVersionTick++
                        } else connectedBefore = true
                        is ServerEvent.PaperUpdated -> {
                            refreshTick++
                        }
                        is ServerEvent.PaperRemoved -> {
                            refreshTick++
                            mapVersionTick++
                        }
                        is ServerEvent.JobUpdated -> {
                            activeJobs[ev.job.id] = ev.job
                            if (ev.job.state == "done" || ev.job.state == "failed") refreshTick++
                        }
                        is ServerEvent.MapUpdated -> {
                            mapVersionTick++
                            refreshTick++
                        }
                        is ServerEvent.TopicsUpdated -> {
                            refreshTick++
                            mapVersionTick++
                        }
                        is ServerEvent.ActivityAdded -> {
                            refreshTick++
                        }
                        is ServerEvent.EngineUpdated -> {
                            engineState = ev.engine
                        }
                        is ServerEvent.Unknown -> Unit
                    }
                }
        }
    }

    // Handle incoming intents: notification tap, Share target (PDFs / links), and Debug test hooks
    LaunchedEffect(incomingIntent, api) {
        val intent = incomingIntent ?: return@LaunchedEffect

        // Notification open
        val openPaperId = intent.getIntExtra("open_paper_id", -1)
        if (openPaperId > 0) {
            navigate(Route.PaperView(openPaperId, openPdf = false))
            onIntentConsumed()
            return@LaunchedEffect
        }

        // Share target: ACTION_SEND / ACTION_SEND_MULTIPLE / ACTION_VIEW
        when (intent.action) {
            Intent.ACTION_VIEW -> {
                val uri = intent.data
                if (uri != null) {
                    if (!store.askedNotifications && Build.VERSION.SDK_INT >= 33 && !RefgroveNotify.hasPermission(context)) {
                        store.askedNotifications = true
                        notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }
                    val count = ShareUploader.enqueuePdfUris(context, listOf(uri))
                    if (count > 0) showSnack("Uploading PDF in background…")
                    onIntentConsumed()
                    return@LaunchedEffect
                }
            }
            Intent.ACTION_SEND -> {
                if (!store.askedNotifications && Build.VERSION.SDK_INT >= 33 && !RefgroveNotify.hasPermission(context)) {
                    store.askedNotifications = true
                    notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
                @Suppress("DEPRECATION")
                val streamUri: Uri? = intent.getParcelableExtra(Intent.EXTRA_STREAM)
                val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT)
                if (streamUri != null) {
                    val count = ShareUploader.enqueuePdfUris(context, listOf(streamUri))
                    if (count > 0) showSnack("Uploading PDF in background…")
                    onIntentConsumed()
                    return@LaunchedEffect
                } else if (!sharedText.isNullOrBlank()) {
                    if (ShareUploader.enqueueSharedText(context, sharedText)) {
                        showSnack("Adding link in background…")
                    }
                    onIntentConsumed()
                    return@LaunchedEffect
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                if (!store.askedNotifications && Build.VERSION.SDK_INT >= 33 && !RefgroveNotify.hasPermission(context)) {
                    store.askedNotifications = true
                    notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
                @Suppress("DEPRECATION")
                val uris: ArrayList<Uri>? = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)
                if (!uris.isNullOrEmpty()) {
                    val count = ShareUploader.enqueuePdfUris(context, uris)
                    if (count > 0) showSnack("Uploading $count PDFs in background…")
                    onIntentConsumed()
                    return@LaunchedEffect
                }
            }
        }

        // Debug-only test hooks
        if (BuildConfig.DEBUG) {
            val target = TestHookParser.parse(intent.getStringExtra("test_open"))
            if (target != null) {
                suspend fun resolvePaperId(raw: String): Int? {
                    if (raw.isBlank() || raw == "first") {
                        return runCatching {
                            PapersResponse.from(api.get("papers", mapOf("limit" to "5"))).papers.firstOrNull()?.id
                        }.getOrNull()
                    }
                    return raw.toIntOrNull()
                }

                suspend fun resolveTopicId(raw: String): Int? {
                    if (raw.isBlank() || raw == "first") {
                        return runCatching {
                            TopicsResponse.from(api.get("topics")).fields.flatMap { it.topics }.firstOrNull()?.id
                        }.getOrNull()
                    }
                    return raw.toIntOrNull()
                }

                when (target) {
                    TestHookTarget.Map2D -> navigate(Route.Map(start3D = false))
                    TestHookTarget.Map3D -> navigate(Route.Map(start3D = true))
                    is TestHookTarget.MapPaper -> {
                        val pid = resolvePaperId(target.rawId)
                        navigate(Route.Map(focusPaperId = pid))
                    }
                    is TestHookTarget.MapThought -> navigate(Route.Map(initialThought = target.text))
                    TestHookTarget.Topics -> navigate(Route.Topics)
                    is TestHookTarget.TopicDetail -> {
                        val tid = resolveTopicId(target.rawId)
                        if (tid != null) navigate(Route.TopicView(tid))
                    }
                    is TestHookTarget.Papers -> navigate(Route.Papers(initialQuery = target.query))
                    is TestHookTarget.PaperDetail -> {
                        val pid = resolvePaperId(target.rawId)
                        if (pid != null) navigate(Route.PaperView(pid, openPdf = false))
                    }
                    is TestHookTarget.PdfPage -> {
                        val pid = resolvePaperId(target.rawId)
                        if (pid != null) navigate(Route.PaperView(pid, openPdf = true, initialPage = target.page))
                    }
                    TestHookTarget.Missing -> navigate(Route.Missing)
                    is TestHookTarget.Ask -> navigate(Route.Ask(initialQuestion = target.question))
                    is TestHookTarget.Cite -> {
                        val pid = resolvePaperId(target.rawId)
                        if (pid != null) {
                            citeRequest = CiteRequest(ids = listOf(pid), label = "Cite paper")
                        }
                    }
                    TestHookTarget.Add -> navigate(Route.Add)
                    TestHookTarget.Activity -> navigate(Route.Activity)
                    TestHookTarget.Trash -> navigate(Route.Trash)
                    TestHookTarget.Settings -> navigate(Route.Settings(scrollToKeys = false))
                    TestHookTarget.Keys -> navigate(Route.Settings(scrollToKeys = true))
                }
            }
        }
        onIntentConsumed()
    }

    BackHandler(enabled = backStack.size > 1 || currentRoute !is Route.Map) { goBack() }

    val env = remember(
        api, store, images, offlineMode, refreshTick, mapVersionTick, themeMode,
        activeJobs.toMap(), engineState,
    ) {
        RefgroveEnv(
            api = api,
            store = store,
            images = images,
            offlineMode = offlineMode,
            refreshTick = refreshTick,
            mapVersionTick = mapVersionTick,
            themeMode = themeMode,
            activeJobs = activeJobs.toMap(),
            engineState = engineState,
            navigate = ::navigate,
            goBack = ::goBack,
            openPaper = { pid, openPdf, page -> navigate(Route.PaperView(pid, openPdf, page)) },
            openCite = { req -> citeRequest = req },
            setTheme = setTheme,
            showSnack = ::showSnack,
            triggerRefresh = { refreshTick++ },
            logout = ::signOut,
        )
    }

    val isTopTab = isTopTabRoute(currentRoute)
    val isFullCanvas = currentRoute is Route.PaperView

    val navItems = listOf(
        Triple(Route.Map(), "Map", Icons.Outlined.BubbleChart),
        Triple(Route.Topics, "Topics", Icons.Outlined.Category),
        Triple(Route.Papers(), "Papers", Icons.Outlined.LibraryBooks),
        Triple(Route.Ask(), "Ask", Icons.Outlined.QuestionAnswer),
        Triple(Route.More, "More", Icons.Outlined.MoreHoriz),
    )

    fun isNavSelected(itemRoute: Route): Boolean = when (itemRoute) {
        is Route.Map -> currentRoute is Route.Map
        is Route.Topics -> currentRoute is Route.Topics || currentRoute is Route.TopicView
        is Route.Papers -> currentRoute is Route.Papers
        is Route.Ask -> currentRoute is Route.Ask
        is Route.More -> currentRoute is Route.More || currentRoute is Route.Missing ||
            currentRoute is Route.Add || currentRoute is Route.Activity ||
            currentRoute is Route.Trash || currentRoute is Route.Settings
        else -> false
    }

    CompositionLocalProvider(LocalEnv provides env) {
        BoxWithConstraints(modifier = Modifier.fillMaxSize().background(p.ground)) {
            val isTablet = maxWidth >= 840.dp

            Row(modifier = Modifier.fillMaxSize()) {
                if (isTablet && !isFullCanvas) {
                    NavigationRail(
                        containerColor = p.panel,
                        header = {
                            FloatingActionButton(
                                onClick = { navigate(Route.Add) },
                                containerColor = p.blossom,
                                contentColor = p.onBlossom,
                                shape = CardShape,
                                elevation = FloatingActionButtonDefaults.elevation(0.dp, 0.dp),
                                modifier = Modifier.padding(top = 8.dp).size(44.dp),
                            ) {
                                Icon(Icons.Outlined.Add, "Add papers")
                            }
                        },
                    ) {
                        Spacer(Modifier.height(12.dp))
                        navItems.forEach { (r, label, icon) ->
                            val selected = isNavSelected(r)
                            NavigationRailItem(
                                selected = selected,
                                onClick = { navigate(r) },
                                icon = { Icon(icon, contentDescription = label) },
                                label = { Text(label, maxLines = 1) },
                                colors = NavigationRailItemDefaults.colors(
                                    selectedIconColor = p.blossom,
                                    selectedTextColor = p.blossom,
                                    unselectedIconColor = p.muted,
                                    unselectedTextColor = p.muted,
                                    indicatorColor = p.blossomDim,
                                ),
                            )
                        }
                    }
                    VerticalDivider(color = p.line)
                }

                Scaffold(
                    modifier = Modifier.weight(1f).fillMaxHeight(),
                    containerColor = p.ground,
                    snackbarHost = { SnackbarHost(snackbar) },
                    topBar = {
                        if (!isFullCanvas) {
                            Column {
                                TopAppBar(
                                    colors = TopAppBarDefaults.topAppBarColors(
                                        containerColor = p.panel,
                                        titleContentColor = p.text,
                                    ),
                                    navigationIcon = {
                                        if (!isTopTab) {
                                            IconButton(onClick = ::goBack) {
                                                Icon(Icons.Outlined.ArrowBack, "Back", tint = p.text)
                                            }
                                        }
                                    },
                                    title = {
                                        Text(
                                            when (currentRoute) {
                                                is Route.Map -> "Refgrove"
                                                Route.Topics -> "Topics"
                                                is Route.TopicView -> "Topic"
                                                is Route.Papers -> "Papers"
                                                is Route.Ask -> "Ask"
                                                Route.More -> "More"
                                                Route.Missing -> "Missing"
                                                Route.Add -> "Add papers"
                                                Route.Activity -> "Activity"
                                                Route.Trash -> "Trash"
                                                is Route.Settings -> "Settings"
                                                is Route.PaperView -> "Paper"
                                            },
                                            style = MaterialTheme.typography.titleLarge,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    },
                                    actions = {
                                        if (currentRoute !is Route.Add) {
                                            IconButton(onClick = { navigate(Route.Add) }) {
                                                Icon(Icons.Outlined.Add, "Add papers", tint = p.blossom)
                                            }
                                        }
                                    },
                                )
                                if (offlineMode) OfflineBanner()
                            }
                        }
                    },
                    bottomBar = {
                        if (!isTablet && isTopTab) {
                            NavigationBar(containerColor = p.panel, tonalElevation = 0.dp) {
                                navItems.forEach { (r, label, icon) ->
                                    val selected = isNavSelected(r)
                                    NavigationBarItem(
                                        selected = selected,
                                        onClick = { navigate(r) },
                                        icon = { Icon(icon, contentDescription = label) },
                                        label = { Text(label, maxLines = 1, softWrap = false, overflow = TextOverflow.Ellipsis) },
                                        colors = NavigationBarItemDefaults.colors(
                                            selectedIconColor = p.blossom,
                                            selectedTextColor = p.blossom,
                                            unselectedIconColor = p.muted,
                                            unselectedTextColor = p.muted,
                                            indicatorColor = p.blossomDim,
                                        ),
                                    )
                                }
                            }
                        }
                    },
                ) { padding ->
                    val contentMod = if (isFullCanvas) {
                        Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()
                    } else {
                        Modifier.fillMaxSize().padding(padding)
                    }
                    Box(modifier = contentMod) {
                        when (val r = currentRoute) {
                            is Route.Map -> MapScreen(
                                start3D = r.start3D,
                                focusPaperId = r.focusPaperId,
                                initialThought = r.initialThought,
                                isTablet = isTablet,
                            )
                            Route.Topics -> TopicsScreen()
                            is Route.TopicView -> TopicDetailScreen(r.topicId)
                            is Route.Papers -> PapersScreen(
                                initialQuery = r.initialQuery,
                                initialTopicId = r.filterTopicId,
                                initialFieldId = r.filterFieldId,
                            )
                            is Route.PaperView -> PaperScreen(
                                paperId = r.paperId,
                                openPdfInitially = r.openPdf,
                                initialPage = r.initialPage,
                                isTablet = isTablet,
                            )
                            is Route.Ask -> AskScreen(
                                initialQuestion = r.initialQuestion,
                                initialPaperId = r.paperId,
                                initialTopicId = r.topicId,
                                initialScopeLabel = r.scopeLabel,
                            )
                            Route.More -> MoreHubScreen()
                            Route.Missing -> MissingScreen()
                            Route.Add -> AddScreen()
                            Route.Activity -> ActivityScreen()
                            Route.Trash -> TrashScreen()
                            is Route.Settings -> SettingsScreen(scrollToKeys = r.scrollToKeys)
                        }
                    }
                }
            }

            citeRequest?.let { req ->
                CiteBottomSheet(request = req, onDismiss = { citeRequest = null })
            }
        }
    }
}
