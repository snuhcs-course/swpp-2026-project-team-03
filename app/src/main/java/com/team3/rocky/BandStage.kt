// AI-generated with Claude Code, 2026-11-09
package com.team3.rocky

import androidx.compose.runtime.remember
import androidx.compose.foundation.interaction.MutableInteractionSource
import android.widget.Toast
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.ui.draw.alpha
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// 무대는 화면 모드(다크/라이트)와 상관없이 늘 어두운 무대로 그린다.
private val Orange = Color(0xFFFF6B2C)
private val OnOrange = Color(0xFF1A1A1A)
private val SpotOff = Color(0xFF24242C)
private val LabelOn = Color(0xFFF2F2F2)
private val LabelOff = Color(0xFFB4B4C0)
private val LabelLocked = Color(0xFF5E5E6A)

/** 무대 위 자리 하나. [x]는 무대 너비에 대한 비율, [y]는 원 가운데까지의 높이. */
private class StageSpot(val key: String, val icon: String, val x: Float, val y: Dp, val size: Dp)

// 실제 밴드 무대처럼: 뒷줄 베이스·드럼·피아노, 앞줄 기타 1·기타 2. 드럼만 조금 크게.
// 작은 폰(S22)에서도 무대 아래 안내가 버튼에 가리지 않게 무대를 낮게 잡는다.
private val SPOTS = listOf(
    StageSpot("bass", "bass", 0.18f, 84.dp, 64.dp),
    StageSpot("drums", "drums", 0.50f, 74.dp, 76.dp),
    StageSpot("piano", "piano", 0.82f, 84.dp, 64.dp),
    StageSpot("guitar", "guitar", 0.31f, 212.dp, 68.dp),
    StageSpot(Demo.GUITAR2, "guitar", 0.69f, 212.dp, 68.dp),
)
private val STAGE_HEIGHT = 300.dp
/** 작은 화면에서 무대를 줄여도 앞줄·뒷줄 악기가 겹치지 않는 최소 높이. */
private val STAGE_MIN_HEIGHT = 230.dp
/** 이보다 낮은 화면(가로 모드 등)에서만 스크롤한다: 제목 + 최소 무대 + 안내 자리. */
private val CONTENT_MIN_HEIGHT = 460.dp

/** 고른 악기의 바깥 테두리가 잘리지 않게 원 둘레에 남겨 두는 여백. */
private val BADGE_ROOM = 6.dp

/** 아래 요약에 쓰는 순서 (기타가 맨 끝에 오지 않게) */
private val SUMMARY_ORDER = listOf("drums", "guitar", Demo.GUITAR2, "bass", "piano")

/**
 * 1단계: 우리 밴드 악기 고르기. 무대 위 악기 5개(기타는 2대까지)를 눌러 켜고 끈다.
 * 기타 2는 기타 1을 고른 뒤에만 고를 수 있다.
 */
@Composable
fun BandStageScreen(
    lineup: Set<String>,
    onChange: (Set<String>) -> Unit,
    onBack: () -> Unit,
    onNext: () -> Unit,
) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val guitars = Demo.guitarCount(lineup)

    fun tap(key: String) {
        when (key) {
            "guitar" -> onChange(Demo.setGuitarCount(lineup, if (guitars > 0) 0 else 1))
            Demo.GUITAR2 -> when (guitars) {
                0 -> Toast.makeText(ctx, tr("기타 1을 먼저 골라 주세요", "Pick Guitar 1 first"), Toast.LENGTH_SHORT).show()
                1 -> onChange(Demo.setGuitarCount(lineup, 2))
                else -> onChange(Demo.setGuitarCount(lineup, 1))
            }
            else -> onChange(Demo.toggleLineup(lineup, key))
        }
    }

    val picked = SUMMARY_ORDER.filter { it in lineup }
    val names = picked.map { spotLabel(it) }
    val guitar2Index = picked.indexOf(Demo.GUITAR2)
    val summary = if (AppSettings.lang == Lang.EN && guitar2Index >= 0 && guitar2Index < names.lastIndex) {
        names.take(guitar2Index + 1).joinToString(" · ") + "\n" + names.drop(guitar2Index + 1).joinToString(" · ")
    } else names.joinToString(" · ")

    Page(tr("1 / 2단계", "Step 1 of 2"), onBack, actions = { StepBars(1) }, bottom = {
        Column {
            // 고른 악기 요약
            Row(
                Modifier.fillMaxWidth().card(RoundedCornerShape(16.dp), cs)
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(tr("우리 밴드", "Your band"), fontSize = 12.sp, fontWeight = FontWeight.Bold, color = cs.onSurfaceVariant)
                    Spacer(Modifier.height(4.dp))
                    // 요약 줄 수가 바뀌어도 아래 영역 높이가 그대로이게, 가장 긴 경우(영어 2줄) 자리를 늘 잡아 둔다.
                    val summaryLines = if (AppSettings.lang == Lang.EN) 2 else 1
                    Box(contentAlignment = Alignment.CenterStart) {
                        Text("A\nA".take(summaryLines * 2 - 1), fontSize = 16.sp, fontWeight = FontWeight.Bold,
                            modifier = Modifier.alpha(0f).clearAndSetSemantics {})
                        if (names.isEmpty()) {
                            Text(tr("아직 고른 악기가 없어요", "Nothing picked yet"), fontSize = 14.sp, color = cs.onSurfaceVariant, maxLines = 1)
                        } else {
                            Text(summary, fontSize = 16.sp, fontWeight = FontWeight.Bold, color = cs.primary,
                                maxLines = summaryLines, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                Spacer(Modifier.width(12.dp))
                Text("${names.size}", fontSize = 22.sp, fontWeight = FontWeight.Black)
                Text(tr("개", ""), fontSize = 13.sp, fontWeight = FontWeight.Bold, color = cs.onSurfaceVariant)
            }
            Spacer(Modifier.height(12.dp))
            Button(shape = ButtonShape,
                onClick = onNext, enabled = lineup.isNotEmpty(),
                modifier = Modifier.fillMaxWidth().height(56.dp),
            ) { Text(tr("다음", "Next"), fontSize = 17.sp, fontWeight = FontWeight.Bold) }
        }
    }) {
        // 한 화면에 다 보이게: 무대는 남는 높이만큼(최대 STAGE_HEIGHT) 쓰고, 기타 안내 자리는 미리 비워 둔다.
        // 그래서 기타를 눌러 안내가 나와도 화면이 움직이지 않는다. 아주 낮은 화면에서만 스크롤한다.
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val available = maxHeight
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Column(Modifier.height(maxOf(available, CONTENT_MIN_HEIGHT))) {
                    Text(tr("우리 밴드에 어떤 악기가 있나요?", "What instruments are in your band?"),
                        fontSize = 26.sp, fontWeight = FontWeight.Bold, lineHeight = 34.sp)
                    Spacer(Modifier.height(6.dp))
                    Text(tr("무대에서 눌러 고르세요 · 기타는 2대까지", "Tap them on stage · up to 2 guitars"),
                        fontSize = 14.sp, color = cs.onSurfaceVariant)
                    Spacer(Modifier.height(14.dp))
                    Stage(lineup, guitars, onTap = { tap(it) },
                        modifier = Modifier.weight(1f, fill = false).heightIn(min = STAGE_MIN_HEIGHT, max = STAGE_HEIGHT))
                    // 기타 대수에 따른 안내 (개인 연습용과 같은 문구). 두 문구 중 긴 쪽 높이를 늘 차지한다.
                    Spacer(Modifier.height(12.dp))
                    Box {
                        listOfNotNull(Demo.guitarNote(1), Demo.guitarNote(2)).forEach { InfoNote(it, Modifier.alpha(0f).clearAndSetSemantics {}) }
                        Demo.guitarNote(guitars)?.let { InfoNote(it) }
                    }
                    Spacer(Modifier.height(16.dp))
                }
            }
        }
    }
}

private fun spotLabel(key: String) = when (key) {
    "guitar" -> tr("기타 1", "Guitar 1")
    Demo.GUITAR2 -> tr("기타 2", "Guitar 2")
    else -> Demo.kor(key)
}

@Composable
private fun Stage(lineup: Set<String>, guitars: Int, onTap: (String) -> Unit, modifier: Modifier = Modifier) {
    BoxWithConstraints(
        modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp))
            .background(Color(0xFF16161B)),
    ) {
        val stageWidth = maxWidth
        // 무대가 STAGE_HEIGHT보다 낮으면 자리·크기·조명을 같은 비율로 줄인다.
        val k = (maxHeight / STAGE_HEIGHT).coerceIn(0f, 1f)
        val spots = SPOTS.map { StageSpot(it.key, it.icon, it.x, it.y * k, it.size * k) }
        // 무대 배경: 위에서 퍼지는 빛, 바닥, 조명 레일, 고른 악기 위 조명
        Canvas(Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height
            drawRect(Brush.radialGradient(listOf(Color(0xFF26262F), Color(0xFF16161B)), center = Offset(w / 2, 0f), radius = w * 0.8f))
            // 바닥 (넓은 타원의 윗부분)
            val floorTop = h - 140.dp.toPx() * k
            drawOval(
                Brush.verticalGradient(listOf(Color(0xFF22222A), Color(0xFF1A1A20)), startY = floorTop, endY = h),
                topLeft = Offset(-w * 0.1f, floorTop), size = Size(w * 1.2f, 260.dp.toPx() * k),
            )
            drawOval(
                Color(0xFF2E2E38), topLeft = Offset(-w * 0.1f, floorTop), size = Size(w * 1.2f, 260.dp.toPx() * k),
                style = Stroke(1.dp.toPx()),
            )
            // 조명 레일
            val dash = 18.dp.toPx(); val gap = 8.dp.toPx()
            var x = 0f
            while (x < w) { drawRect(Color(0xCC2E2E38), Offset(x, 0f), Size(dash, 6.dp.toPx())); x += dash + gap }
            // 고른 악기 위 조명과 바닥 빛
            spots.filter { it.key in lineup }.forEach { s ->
                val cx = w * s.x
                val cy = s.y.toPx()
                val half = 44.dp.toPx() * k
                val beam = Path().apply {
                    moveTo(cx - half * 0.08f, 0f); lineTo(cx + half * 0.08f, 0f)
                    lineTo(cx + half, cy); lineTo(cx - half, cy); close()
                }
                drawPath(beam, Brush.verticalGradient(
                    listOf(Orange.copy(alpha = 0f), Orange.copy(alpha = 0.06f), Orange.copy(alpha = 0.16f)), startY = 0f, endY = cy,
                ))
                val poolW = 112.dp.toPx() * k; val poolH = 34.dp.toPx() * k
                val poolTop = cy + s.size.toPx() / 2 - 14.dp.toPx() * k
                drawOval(
                    Brush.radialGradient(listOf(Orange.copy(alpha = 0.45f), Orange.copy(alpha = 0f)),
                        center = Offset(cx, poolTop + poolH / 2), radius = poolW / 2),
                    topLeft = Offset(cx - poolW / 2, poolTop), size = Size(poolW, poolH),
                )
            }
        }
        spots.forEach { s ->
            val state = when {
                s.key in lineup -> SpotState.On
                s.key == Demo.GUITAR2 && guitars == 0 -> SpotState.Locked
                else -> SpotState.Off
            }
            val labelWidth = 104.dp
            Box(
                Modifier.offset(x = stageWidth * s.x - labelWidth / 2, y = s.y - s.size / 2 - BADGE_ROOM).width(labelWidth),
                contentAlignment = Alignment.TopCenter,
            ) { InstrumentSpot(s, state) { onTap(s.key) } }
        }
    }
}

private enum class SpotState { On, Off, Locked }

@Composable
private fun InstrumentSpot(spot: StageSpot, state: SpotState, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val on = state == SpotState.On
    val fill by animateColorAsState(if (on) Orange else if (state == SpotState.Locked) Color.Transparent else SpotOff, label = "fill")
    val iconColor by animateColorAsState(if (on) OnOrange else if (state == SpotState.Locked) LabelLocked else LabelOff, label = "icon")
    val label = spotLabel(spot.key)
    Column(
        // 주황빛 그림자가 잘리지 않게 자르지 않고, 눌림 표시는 색이 바뀌는 것으로 대신한다.
        Modifier.clickable(interactionSource = remember { MutableInteractionSource() }, indication = null, onClick = onClick)
            .semantics {
                role = Role.Checkbox
                selected = on
                contentDescription = label + when (state) {
                    SpotState.On -> tr(", 선택됨", ", selected")
                    SpotState.Locked -> tr(", 기타 1을 먼저 골라 주세요", ", pick Guitar 1 first")
                    SpotState.Off -> ""
                }
            },
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // 원 둘레의 BADGE_ROOM 여백은 고른 악기의 주황 테두리(4dp)가 잘리지 않게 둔다.
        Box(Modifier.size(spot.size + BADGE_ROOM * 2)) {
            // 소프트 엠보스: 고른 악기는 쨍한 주황으로 떠오르고(주황빛 그림자), 안 고른 악기는 어두운 버튼.
            Box(
                Modifier.padding(BADGE_ROOM).fillMaxSize()
                    .then(
                        when (state) {
                            SpotState.On -> Modifier.raisedPrimary(CircleShape, cs, color = Orange)
                            SpotState.Off -> Modifier.raised(CircleShape, cs, bg = fill, lift = 5.dp)
                            SpotState.Locked -> Modifier.clip(CircleShape)
                        },
                    ),
                contentAlignment = Alignment.Center,
            ) { InstrumentIcon(spot.icon, iconColor, size = spot.size * 0.52f) }
            if (state == SpotState.Locked) {
                // 아직 고를 수 없는 자리: 점선 원
                Canvas(Modifier.padding(BADGE_ROOM).fillMaxSize()) {
                    val stroke = 2.dp.toPx()
                    drawCircle(
                        Color(0xFF3A3A45), radius = size.minDimension / 2 - stroke / 2,
                        style = Stroke(stroke, pathEffect = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 5.dp.toPx()))),
                    )
                }
            }
            // ✓ 표시는 뺐다 (2차 UAT: 작은 폰에서 잘림). 고른 악기는 주황 원·굵은 글자로 알 수 있다.
        }
        Spacer(Modifier.height(2.dp))
        Text(
            label, fontSize = 14.sp, maxLines = 1,
            fontWeight = if (on) FontWeight.ExtraBold else FontWeight.SemiBold,
            color = when (state) { SpotState.On -> LabelOn; SpotState.Off -> LabelOff; SpotState.Locked -> LabelLocked },
        )
        if (state == SpotState.Locked) {
            Text(tr("기타 1 먼저", "Guitar 1 first"), fontSize = 12.sp, color = LabelOff, maxLines = 1)
        }
    }
}

/** 오른쪽 위 단계 막대. [current]번째까지 주황. */
@Composable
fun StepBars(current: Int, total: Int = 2) {
    val cs = MaterialTheme.colorScheme
    Row(Modifier.padding(end = 16.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        repeat(total) { i ->
            val bar = RoundedCornerShape(3.dp)
            Box(
                Modifier.width(22.dp).height(6.dp)
                    .then(if (i < current) Modifier.raisedPrimary(bar, cs) else Modifier.inset(bar, cs)),
            )
        }
    }
}
