package com.openvibes.refgrove

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

class Store(context: Context) {
    private val appContext = context.applicationContext
    val prefs = appContext.getSharedPreferences("refgrove", Context.MODE_PRIVATE)

    val server: String get() = prefs.getString("server", "").orEmpty()
    val email: String get() = prefs.getString("email", "").orEmpty()
    val userName: String get() = prefs.getString("user_name", "").orEmpty()

    val token: String? get() = prefs.getString("token", null)?.let(::decrypt)

    /** "system", "dark", or "light" */
    var themeMode: String
        get() = prefs.getString("theme_mode", "system").orEmpty().ifBlank { "system" }
        set(v) { prefs.edit().putString("theme_mode", v).apply() }

    /** Offline PDF/data cache limit in MB (default 500 MB) */
    var offlineLimitMb: Int
        get() = prefs.getInt("offline_limit_mb", 500).coerceIn(50, 4096)
        set(v) {
            val clamped = v.coerceIn(50, 4096)
            prefs.edit().putInt("offline_limit_mb", clamped).apply()
            offline.cache.setLimit(clamped.toLong() * 1024L * 1024L)
        }

    var darkPages: Boolean
        get() = prefs.getBoolean("dark_pages", false)
        set(v) { prefs.edit().putBoolean("dark_pages", v).apply() }

    var askedNotifications: Boolean
        get() = prefs.getBoolean("asked_notifications", false)
        set(v) { prefs.edit().putBoolean("asked_notifications", v).apply() }

    val offline: OfflineRepo by lazy {
        OfflineRepo(File(appContext.filesDir, "offline"), offlineLimitMb.toLong() * 1024L * 1024L)
    }

    fun lastReadPage(paperId: Int): Int = prefs.getInt("read_page_$paperId", 0).coerceAtLeast(0)

    fun setLastReadPage(paperId: Int, page: Int) {
        prefs.edit().putInt("read_page_$paperId", page.coerceAtLeast(0)).apply()
    }

    fun api(): Api? {
        val s = server
        val t = token
        return if (s.isNotBlank() && !t.isNullOrBlank()) Api(s, t) else null
    }

    val lastAccount: String get() = prefs.getString("last_account", "").orEmpty()
    val lastEmail: String get() = lastAccount.substringAfter('|', "")

    fun saveSession(base: String, result: JSONObject) {
        val user = result.optJSONObject("user") ?: JSONObject()
        val account = "$base|${user.str("email")}"
        if (lastAccount.isNotEmpty() && lastAccount != account) offline.clearAll()
        prefs.edit()
            .putString("server", base)
            .putString("token", encrypt(result.getString("token")))
            .putString("email", user.str("email"))
            .putString("user_name", user.str("name"))
            .putString("last_account", account)
            .commit()
    }

    fun updateToken(newToken: String) {
        prefs.edit().putString("token", encrypt(newToken)).commit()
    }

    fun updateUser(user: User) {
        prefs.edit()
            .putString("email", user.email)
            .putString("user_name", user.name)
            .apply()
    }

    fun clearSession() {
        val keepServer = server
        val keepTheme = themeMode
        val keepLimit = offlineLimitMb
        val keepAccount = lastAccount
        prefs.edit()
            .clear()
            .putString("server", keepServer)
            .putString("theme_mode", keepTheme)
            .putInt("offline_limit_mb", keepLimit)
            .putString("last_account", keepAccount)
            .commit()
    }

    private fun secretKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, secretKey())
        return Base64.encodeToString(c.iv + c.doFinal(plain.toByteArray(Charsets.UTF_8)), Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? =
        try {
            val raw = Base64.decode(stored, Base64.NO_WRAP)
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw, 0, 12))
            String(c.doFinal(raw, 12, raw.size - 12), Charsets.UTF_8)
        } catch (_: Exception) {
            null
        }

    companion object {
        private const val ALIAS = "refgrove-token"
    }
}
