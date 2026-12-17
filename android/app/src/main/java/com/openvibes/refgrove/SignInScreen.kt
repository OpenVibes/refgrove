package com.openvibes.refgrove

import android.content.Intent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
fun SignInScreen(
    store: Store,
    intent: Intent?,
    onSignedIn: (base: String, result: JSONObject) -> Unit,
) {
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var server by rememberSaveable { mutableStateOf(store.server) }
    var email by rememberSaveable { mutableStateOf(store.lastEmail) }
    var password by remember { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }

    var authState by remember { mutableStateOf<AuthState?>(null) }
    var probeError by remember { mutableStateOf("") }
    var probing by remember { mutableStateOf(false) }
    var registerMode by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    // Probe server /auth/state quietly when server address stabilizes
    LaunchedEffect(server) {
        if (server.isBlank()) {
            authState = null
            probeError = ""
            return@LaunchedEffect
        }
        delay(500)
        probing = true
        probeError = ""
        try {
            val base = Api.normalize(server)
            val state = AuthState.from(Api(base).get("auth/state"))
            authState = state
            if (state.needsOwner) registerMode = true
        } catch (e: Exception) {
            authState = null
            probeError = formatNetworkError(e, "Can't reach that server — is Tailscale/VPN on?")
        } finally {
            probing = false
        }
    }

    suspend fun submit(forceRegister: Boolean = false) {
        busy = true
        error = ""
        try {
            val base = Api.normalize(server)
            val api = Api(base)
            val state = try {
                AuthState.from(api.get("auth/state"))
            } catch (e: Exception) {
                error = formatNetworkError(e, "Can't reach the server — is Tailscale/VPN on?")
                return
            }
            authState = state
            val isOwnerSetup = state.needsOwner
            val isRegister = forceRegister || isOwnerSetup || (registerMode && state.registration == "open")

            if (isRegister) {
                val minLen = state.passwordMin
                if (password.length < minLen) {
                    error = "Password must be at least $minLen characters."
                    return
                }
                val body = json(
                    "email" to email.trim(),
                    "password" to password,
                    "name" to name.trim().ifBlank { null },
                )
                val res = api.post("auth/register", body)
                onSignedIn(base, res)
            } else {
                val body = json(
                    "email" to email.trim(),
                    "password" to password,
                    "device" to "Refgrove Android",
                )
                val res = api.post("auth/login", body)
                onSignedIn(base, res)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = formatNetworkError(e, "Sign-in failed")
        } finally {
            busy = false
        }
    }

    // Debug-only auto-login test hook
    LaunchedEffect(intent) {
        if (BuildConfig.DEBUG && intent?.hasExtra("test_server") == true) {
            val ts = intent.getStringExtra("test_server").orEmpty()
            val te = intent.getStringExtra("test_email").orEmpty()
            val tp = intent.getStringExtra("test_password").orEmpty()
            if (ts.isNotBlank()) server = ts
            if (te.isNotBlank()) email = te
            if (tp.isNotEmpty()) password = tp
            if (ts.isNotBlank() && te.isNotBlank() && tp.isNotEmpty()) {
                submit(forceRegister = false)
            }
        }
    }

    val isOwnerSetup = authState?.needsOwner == true
    val openRegistration = authState?.registration == "open"
    val showRegisterFields = isOwnerSetup || (registerMode && openRegistration)
    val passwordMin = authState?.passwordMin ?: 10

    Scaffold(containerColor = p.ground) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 28.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Spacer(Modifier.height(10.dp))
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    "Refgrove",
                    style = MaterialTheme.typography.headlineMedium,
                    color = p.text,
                )
                Text(
                    "Every paper near its kin.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = p.blossom,
                )
            }

            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        when {
                            isOwnerSetup -> "Create owner account"
                            showRegisterFields -> "Create account"
                            else -> "Sign in"
                        },
                        style = MaterialTheme.typography.titleLarge,
                        color = p.text,
                    )
                    if (!isOwnerSetup && openRegistration) {
                        TextButton(
                            onClick = {
                                registerMode = !registerMode
                                error = ""
                            },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                        ) {
                            Text(if (registerMode) "Sign in instead" else "Create account", color = p.blossom)
                        }
                    }
                }

                OutlinedTextField(
                    value = server,
                    onValueChange = { server = it; error = "" },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Server address") },
                    placeholder = { Text("100.64.0.1:8960") },
                    supportingText = {
                        when {
                            probing -> Text("Checking server…", color = p.muted)
                            authState != null -> Text(
                                "Connected · Refgrove ${authState!!.version}",
                                color = p.leaf,
                            )
                            probeError.isNotEmpty() -> Text(probeError, color = p.amber)
                            else -> Text("http:// is added automatically on a private network.", color = p.muted)
                        }
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
                )

                if (showRegisterFields) {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("Your name (optional)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(
                            capitalization = KeyboardCapitalization.Words,
                            imeAction = ImeAction.Next,
                        ),
                    )
                }

                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it; error = "" },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Email") },
                    placeholder = { Text("you@example.com") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
                )

                val canSubmit = !busy && server.isNotBlank() && email.isNotBlank() && password.isNotEmpty()

                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it; error = "" },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Password") },
                    supportingText = if (showRegisterFields) {
                        { Text("At least $passwordMin characters.", color = p.muted) }
                    } else null,
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = { if (canSubmit) scope.launch { submit() } }),
                )

                ErrorBanner(error)

                Button(
                    onClick = { scope.launch { submit() } },
                    enabled = canSubmit,
                    modifier = Modifier.fillMaxWidth(),
                    shape = CardShape,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = p.blossom,
                        contentColor = p.onBlossom,
                    ),
                ) {
                    Text(
                        when {
                            busy -> "Connecting…"
                            isOwnerSetup -> "Create owner account"
                            showRegisterFields -> "Create account"
                            else -> "Sign in"
                        }
                    )
                }

                if (!isOwnerSetup && !showRegisterFields && openRegistration) {
                    OutlinedButton(
                        onClick = { scope.launch { submit(forceRegister = true) } },
                        enabled = !busy && server.isNotBlank() && email.isNotBlank() && password.length >= passwordMin,
                        modifier = Modifier.fillMaxWidth(),
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Text("Create new account", color = p.blossom)
                    }
                }
            }

            MutedText("Connect to your own Refgrove server (default port 8960). Nothing is uploaded anywhere else.")
        }
    }
}
