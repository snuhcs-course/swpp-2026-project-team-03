package com.team3.rocky.server

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import io.ktor.client.call.body
import io.ktor.client.statement.bodyAsText
import kotlinx.coroutines.runBlocking
import java.net.URLEncoder

/** 서버가 거절한 회원·밴드 요청. [field]는 잘못된 입력칸(email, nickname, code …), 모르면 null. */
class MemberApiException(val code: Int, message: String, val field: String?) : java.io.IOException(message)

/**
 * 회원·밴드 서버 API (server/rocky_server/accounts.py). 로그인하면 받는 토큰을 Authorization 헤더로 보낸다.
 * 네트워크를 쓰므로 Dispatchers.IO에서 부를 것. 서버에 닿지 않으면 IOException.
 */
class MemberApi(baseUrl: String, private val apiKey: String, private val token: String?) {
    private val client = RockyClient(baseUrl, apiKey, token)

    private fun fail(response: Response): Nothing {
        val detail = response.field("detail")
        if (response.code == 401 && detail == LOGIN_REQUIRED && token != null) onLoginRequired?.invoke()
        throw MemberApiException(response.code, detail ?: "HTTP ${response.code}",
            response.field("field")?.takeIf { it.isNotBlank() && it != "null" })
    }

    fun call(method: String, path: String, body: JSONObject? = null): String = runBlocking {
        val response = client.json(method, path, body?.toString())
        if (!response.ok) fail(response)
        response.text
    }

    fun bytes(method: String, path: String, body: ByteArray? = null, type: String = "image/jpeg"): ByteArray? = runBlocking {
        val response = client.request(method, path, body, type)
        when (val code = response.status.value) {
            404 -> null
            in 200..299 -> response.body<ByteArray>()
            else -> fail(Response(code, response.bodyAsText()))
        }
    }

    fun get(path: String) = call("GET", path)
    fun post(path: String, body: JSONObject = JSONObject()) = call("POST", path, body)
    fun patch(path: String, body: JSONObject) = call("PATCH", path, body)

    fun obj(text: String) = JSONObject(text)
    fun arr(text: String) = JSONArray(text)

    companion object {
        /** 서버가 이 토큰의 로그인을 끝냈다는 답 (다른 폰에서 로그인함). API 키가 틀린 401과 다르다. */
        const val LOGIN_REQUIRED = "login required"

        /**
         * 어느 회원 API든 [LOGIN_REQUIRED]를 받으면 부른다 (보관함·밴드·내 정보 모두).
         * 앱은 이때 로그아웃하고, 진행 중인 곡을 취소하고, 로그인 화면으로 간다 (RockyApp).
         */
        @Volatile var onLoginRequired: (() -> Unit)? = null

        fun from(ctx: Context, token: String?) = MemberApi(ServerSettings.url(ctx), ServerSettings.key(ctx), token)

        fun q(s: String): String = URLEncoder.encode(s, "UTF-8")

        fun strings(a: JSONArray?): List<String> =
            if (a == null) emptyList() else (0 until a.length()).map { a.getString(it) }
    }
}
