package com.team3.rocky

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.draw.innerShadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp

// ---------- 소프트 엠보스 (12/5 챈 결정, 시안 E1) ----------
// 버튼·카드가 살짝 떠 있고(raised), 고른 칸·진행 막대 홈은 눌려 들어간(inset) 입체 느낌.
// 주황은 바래 보이지 않게 그라데이션 없이 원래 색(#FF6B2C) 그대로 칠하고, 빛은 가장자리에만 얇게 넣는다.

/** 다크 화면인지 (그림자·하이라이트 세기를 바꾼다). */
val ColorScheme.isDark: Boolean get() = background.luminance() < 0.5f

/** 성공·확인 안내 글씨 색 (초록). 틀렸을 때의 빨간 글씨(cs.error)와 짝. */
val ColorScheme.success: Color get() = if (isDark) Color(0xFF4ADE80) else Color(0xFF15803D)

/**
 * 떠 있는 면: 아래로 부드러운 그림자 + 위 가장자리에 얇은 빛 + 위가 아주 조금 밝은 면.
 * 카드·보조 버튼·하단 탭 바에 쓴다.
 */
fun Modifier.raised(shape: Shape, cs: ColorScheme, bg: Color = cs.surface, lift: Dp = 8.dp): Modifier {
    val dark = cs.isDark
    val top = lerp(bg, Color.White, if (dark) 0.035f else 0.6f)
    return this
        .dropShadow(shape, Shadow(radius = lift * 2.2f, color = Color.Black, offset = DpOffset(0.dp, lift), alpha = if (dark) 0.55f else 0.12f))
        .dropShadow(shape, Shadow(radius = 8.dp, color = Color.White, offset = DpOffset((-2).dp, (-2).dp), alpha = if (dark) 0.025f else 0.9f))
        .clip(shape)
        .background(Brush.verticalGradient(listOf(top, bg)))
        .innerShadow(shape, Shadow(radius = 1.dp, color = Color.White, offset = DpOffset(0.dp, 1.dp), alpha = if (dark) 0.08f else 0.8f))
}

/**
 * 쨍한 주황 버튼: 색은 그대로 꽉 채우고, 아래로 주황빛 그림자 + 위 가장자리 빛 + 아래 가장자리 음영.
 * 누르는 동안(pressed)에는 그림자가 줄어 들어간 것처럼 보인다.
 */
fun Modifier.raisedPrimary(shape: Shape, cs: ColorScheme, pressed: Boolean = false, color: Color = cs.primary): Modifier {
    val dark = cs.isDark
    return this
        .dropShadow(shape, Shadow(radius = if (pressed) 8.dp else 18.dp, color = color, offset = DpOffset(0.dp, if (pressed) 2.dp else 7.dp), alpha = if (pressed) 0.22f else 0.42f))
        .dropShadow(shape, Shadow(radius = 4.dp, color = Color.Black, offset = DpOffset(0.dp, if (pressed) 1.dp else 3.dp), alpha = if (dark) 0.55f else 0.18f))
        .clip(shape)
        .background(color)
        .innerShadow(shape, Shadow(radius = 1.dp, color = Color.White, offset = DpOffset(0.dp, 1.5.dp), alpha = 0.5f))
        .innerShadow(shape, Shadow(radius = 8.dp, color = lerp(color, Color.Black, 0.5f), offset = DpOffset(0.dp, (-3).dp), alpha = if (pressed) 0.55f else 0.3f))
}

/**
 * 눌려 들어간 홈: 안쪽 위에 그림자, 아래 가장자리에 얇은 빛.
 * 고르지 않은 칸, 진행 막대의 바탕, 고른 탭, 아이콘 자리에 쓴다.
 */
fun Modifier.inset(shape: Shape, cs: ColorScheme, bg: Color = cs.background): Modifier {
    val dark = cs.isDark
    return this
        .clip(shape)
        .background(if (dark) lerp(bg, Color.Black, 0.25f) else lerp(bg, Color.Black, 0.04f))
        .innerShadow(shape, Shadow(radius = 6.dp, color = Color.Black, offset = DpOffset(0.dp, 3.dp), alpha = if (dark) 0.8f else 0.16f))
        .innerShadow(shape, Shadow(radius = 1.dp, color = Color.White, offset = DpOffset(0.dp, (-1).dp), alpha = if (dark) 0.06f else 0.9f))
}

/**
 * 주요 버튼 (Material Button 자리). 쨍한 주황으로 떠 있고, 누르면 살짝 작아지며 그림자가 줄어든다.
 * 쓸 수 없을 때는 그림자 없는 흐린 면 + 흐린 글자.
 */
@Composable
fun Button(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    shape: Shape = ButtonShape,
    contentPadding: PaddingValues = ButtonDefaults.ContentPadding,
    content: @Composable RowScope.() -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    EmbossButtonBase(
        onClick, modifier, enabled, shape, contentPadding,
        surface = { pressed -> Modifier.raisedPrimary(shape, cs, pressed) },
        contentColor = cs.onPrimary, rippleColor = cs.onPrimary, content = content,
    )
}

/** 보조 버튼 (Material OutlinedButton 자리). 어두운 면이 떠 있는 모양, 글자는 기본 글자색. */
@Composable
fun OutlinedButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    shape: Shape = ButtonShape,
    contentPadding: PaddingValues = ButtonDefaults.ContentPadding,
    content: @Composable RowScope.() -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    EmbossButtonBase(
        onClick, modifier, enabled, shape, contentPadding,
        surface = { pressed -> Modifier.raised(shape, cs, lift = if (pressed) 2.dp else 6.dp) },
        contentColor = cs.onSurface, rippleColor = cs.onSurface, content = content,
    )
}

@Composable
private fun EmbossButtonBase(
    onClick: () -> Unit,
    modifier: Modifier,
    enabled: Boolean,
    shape: Shape,
    contentPadding: PaddingValues,
    surface: (pressed: Boolean) -> Modifier,
    contentColor: Color,
    rippleColor: Color,
    content: @Composable RowScope.() -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed && enabled) 0.98f else 1f, label = "press")
    Row(
        modifier
            .defaultMinSize(minWidth = ButtonDefaults.MinWidth, minHeight = ButtonDefaults.MinHeight)
            .graphicsLayer { scaleX = scale; scaleY = scale }
            // 쓸 수 없을 때는 그림자 없이 평평하고 흐리게 (떠 있는 보조 버튼과 헷갈리지 않게).
            .then(if (enabled) surface(pressed) else Modifier.clip(shape).background(cs.onSurface.copy(alpha = 0.10f)))
            .clickable(
                interactionSource = source, indication = ripple(color = rippleColor),
                enabled = enabled, role = Role.Button, onClick = onClick,
            )
            .padding(contentPadding),
        horizontalArrangement = androidx.compose.foundation.layout.Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CompositionLocalProvider(
            LocalContentColor provides if (enabled) contentColor else cs.onSurface.copy(alpha = 0.38f),
            LocalTextStyle provides MaterialTheme.typography.labelLarge,
        ) { content() }
    }
}

/** 동그란 주황 버튼 (재생 버튼 등). */
@Composable
fun PrimaryCircleButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    size: Dp = 48.dp,
    content: @Composable () -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    EmbossButtonBase(
        onClick, modifier.size(size), enabled, CircleShape, PaddingValues(0.dp),
        surface = { pressed -> Modifier.raisedPrimary(CircleShape, cs, pressed) },
        contentColor = cs.onPrimary, rippleColor = cs.onPrimary, content = { content() },
    )
}
