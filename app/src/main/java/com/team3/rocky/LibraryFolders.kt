package com.team3.rocky

import android.content.Context
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.server.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*

internal data class ScoreFolder(val id: Long, val name: String, val ids: Set<Long>)

internal fun decodeFolders(raw: String) = parseArray(raw).map { value ->
    val obj = value.jsonObject
    ScoreFolder(obj.number("id"), obj.text("name"), obj.getValue("work_ids").jsonArray.map { it.jsonPrimitive.long }.toSet())
}

internal class LibraryFolders(private val ctx: Context, private val scope: CoroutineScope) {
    private val owner = AuthRepository.currentUserId(ctx)
    private val prefs = ctx.getSharedPreferences("rocky_library_sync", Context.MODE_PRIVATE)
    private val key = "folders_$owner"
    var folders by mutableStateOf(runCatching { decodeFolders(prefs.getString(key, null) ?: "[]") }.getOrDefault(emptyList()))
        private set
    var active by mutableStateOf<Long?>(null) // null = all, 0 = unfiled
    var editing by mutableStateOf<ScoreFolder?>(null)
    var deleting by mutableStateOf<ScoreFolder?>(null)
    var moving by mutableStateOf(emptyList<Long>())
    var busy by mutableStateOf(false)
        private set

    fun filter(works: List<Work>): List<Work> {
        val id = active ?: return works
        if (id == 0L) {
            val filed = folders.flatMap { it.ids }.toHashSet()
            return works.filterNot { it.id in filed }
        }
        val folder = folders.find { it.id == id } ?: return works
        return works.filter { it.id in folder.ids }
    }

    fun request(method: String = "GET", path: String = "/me/folders", body: JsonObject? = null,
                done: () -> Unit = {}) {
        if (busy) return
        busy = true
        scope.launch {
            try {
                val api = LibrarySync.apiFactory(ctx) ?: error("No session")
                val (raw, list) = withContext(Dispatchers.IO) {
                    val data = api.call(method, path, body)
                    data to decodeFolders(data)
                }
                if (AuthRepository.currentUserId(ctx) != owner) return@launch
                folders = list
                prefs.edit().putString(key, raw).apply()
                if (active != 0L && list.none { it.id == active }) active = null
                done()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (method != "GET") showMessage(ctx, when ((e as? MemberApiException)?.code) {
                    409 -> tr("같은 이름의 폴더가 있어요", "This folder name is taken")
                    404 -> tr("폴더 또는 악보를 찾을 수 없어요. 보관함을 다시 열어 주세요.", "Folder or score unavailable. Reopen Library.")
                    else -> tr("폴더를 변경하지 못했어요. 연결을 확인해 주세요.", "Could not update folders. Check your connection.")
                })
            } finally { busy = false }
        }
    }
}

@Composable
internal fun FolderStrip(state: LibraryFolders, works: List<Work>, selecting: Boolean) {
    val cs = MaterialTheme.colorScheme
    val known = works.map { it.id }.toSet()
    val unfiled = known - state.folders.flatMap { it.ids }.toSet()
    val tabs = listOf(ScoreFolder(-1, tr("전체", "All"), known), ScoreFolder(0, tr("미분류", "Unfiled"), unfiled)) + state.folders
    val scroll = rememberLazyListState()
    LaunchedEffect(state.active) {
        val index = tabs.indexOfFirst { it.id == (state.active ?: -1L) }
        if (index >= 0) scroll.animateScrollToItem(index)
    }
    LazyRow(Modifier.testTag("library_folders_${state.folders.size}"), state = scroll, horizontalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 12.dp)) {
        items(tabs, key = { it.id }) { tab ->
            val selected = tab.id == (state.active ?: -1L)
            val fg = if (selected) cs.onPrimary else cs.onSurface
            val shape = RoundedCornerShape(16.dp)
            var menu by remember { mutableStateOf(false) }
            Row(Modifier.then(if (selected) Modifier.raisedPrimary(shape, cs) else Modifier.raised(shape, cs))
                .clickable(enabled = !selecting) { state.active = tab.id.takeIf { it >= 0 } }
                .height(48.dp).padding(start = 14.dp, end = if (tab.id > 0) 0.dp else 14.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                if (tab.id > 0) Canvas(Modifier.size(19.dp)) {
                    val w = size.width
                    drawPath(Path().apply {
                        moveTo(0f,w*.22f); lineTo(w*.4f,w*.22f); lineTo(w*.52f,w*.34f)
                        lineTo(w,w*.34f); lineTo(w,w*.88f); lineTo(0f,w*.88f); close()
                    }, fg)
                }
                Text(tab.name, Modifier.widthIn(max = 144.dp), fontWeight = FontWeight.Bold, color = fg,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 14.sp)
                Text(tab.ids.count { it in known }.toString(), color = fg.copy(alpha = .78f), fontSize = 12.sp)
                if (tab.id > 0) Box {
                    Text("⋮", Modifier.clickable(enabled = !selecting) { menu = true }.padding(12.dp), color = fg, fontSize = 18.sp)
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text(tr("이름 변경", "Rename")) }, onClick = { menu = false; state.editing = tab })
                        DropdownMenuItem(text = { Text(tr("폴더 삭제", "Delete folder"), color = cs.error) },
                            onClick = { menu = false; state.deleting = tab })
                    }
                }
            }
        }
    }
}

@Composable
internal fun FolderDialogs(state: LibraryFolders, onMoved: () -> Unit) {
    state.editing?.let { target ->
        val new = target.id == 0L
        TextInputDialog(if (new) tr("새 폴더", "New folder") else tr("이름 변경", "Rename"),
            target.name, tr("폴더 이름", "Folder name"), 30,
            onDismiss = { state.editing = null },
            onConfirm = { name ->
                state.request(if (new) "POST" else "PATCH", if (new) "/me/folders" else "/me/folders/${target.id}",
                    buildJsonObject { put("name", name.trim()) }) {
                    state.editing = null
                    if (new) state.active = state.folders.lastOrNull()?.id
                }
            })
    }
    state.deleting?.let { folder ->
        AlertDialog(onDismissRequest = { state.deleting = null },
            title = { Text(tr("‘${folder.name}’ 폴더를 삭제할까요?", "Delete ‘${folder.name}’?")) },
            text = { Text(tr("악보는 삭제되지 않고 미분류로 이동해요.", "Scores will stay in Library under Unfiled.")) },
            confirmButton = { TextButton(enabled = !state.busy, onClick = {
                state.request("DELETE", "/me/folders/${folder.id}") { state.deleting = null }
            }) { Text(tr("폴더 삭제", "Delete folder"), color = MaterialTheme.colorScheme.error) } },
            dismissButton = { TextButton(onClick = { state.deleting = null }) { Text(tr("취소", "Cancel")) } })
    }
    if (state.moving.isNotEmpty()) AlertDialog(onDismissRequest = { state.moving = emptyList() },
        title = { Text(tr("폴더로 이동", "Move to folder")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                val destinations = listOf(ScoreFolder(0, tr("미분류", "Unfiled"), emptySet())) + state.folders
                for (folder in destinations) {
                    TextButton(modifier = Modifier.fillMaxWidth(), enabled = !state.busy, onClick = {
                        state.request("PUT", "/me/folder-items", buildJsonObject {
                            put("folder_id", folder.id.takeIf { it > 0 }?.let { JsonPrimitive(it) } ?: JsonNull)
                            put("work_ids", buildJsonArray { state.moving.forEach { add(it) } })
                        }) { state.moving = emptyList(); onMoved() }
                    }) { Text(folder.name) }
                }
            }
        },
        confirmButton = { TextButton(onClick = { state.moving = emptyList() }) { Text(tr("취소", "Cancel")) } })
}
