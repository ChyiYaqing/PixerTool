"""Schedule & Todo List e-ink page with completion progress bar and structured agenda."""

from __future__ import annotations

from typing import Any, Optional

from internal.ui.kit import (
    ICONS,
    draw_card,
    draw_icon,
    draw_progress_bar,
    draw_text,
    measure_text,
)
from internal.ui.pages.base import (
    INK_BLACK,
    INK_DARK,
    INK_MID,
    INK_MUTED,
    INK_RULE,
    INK_SURFACE,
    INK_WHITE,
    Page,
    PageSpec,
    create_canvas,
    draw_page_chrome,
    draw_pill,
    draw_text_right,
    ensure_frame_bytes,
    fit_text_scale,
    icon_dimensions,
    icon_scale_for_box,
)
from pixer.hal import Rect

# Hardware-aligned partial refresh regions (x % 16 == 0, whole 1 KiB blocks)
RECT_PROGRESS = Rect(32, 112, 1792, 208)
RECT_LIST = Rect(32, 328, 1792, 928)
RECT_BODY = Rect(32, 112, 1792, 1144)

MAX_VISIBLE_TODOS = 8


def _header_key(state: Any) -> tuple[Any, ...]:
    return (
        getattr(state, "time_hm", ""),
        getattr(state, "date_str", ""),
        getattr(state, "weekday", ""),
    )


def _todos_key(state: Any) -> tuple[tuple[Any, ...], ...]:
    todos = tuple(getattr(state, "todos", ()) or ())
    return tuple(
        (
            getattr(item, "time_str", ""),
            getattr(item, "title", ""),
            bool(getattr(item, "done", False)),
            getattr(item, "tag", ""),
        )
        for item in todos
    )


class SchedulePage(Page):
    """Structured schedule and todo checklist page with completion progress indicator."""

    spec = PageSpec(
        page_id="schedule",
        title="Schedule",
        partial_rects=(RECT_PROGRESS, RECT_LIST, RECT_BODY),
        full_refresh_every=5,
    )

    def dirty_rect(self, prev_state: Any, next_state: Any) -> Optional[Rect]:
        if prev_state is None or next_state is None:
            return None
        todos_changed = _todos_key(prev_state) != _todos_key(next_state)
        header_changed = _header_key(prev_state) != _header_key(next_state)
        if not todos_changed and not header_changed:
            return None
        if todos_changed:
            return RECT_BODY
        return RECT_PROGRESS

    def render(self, state: Any) -> bytes:
        canvas = create_canvas()
        draw_page_chrome(
            canvas,
            active_page_id=self.spec.page_id,
            header_title="SCHEDULE & TODOS",
            header_icon_name="calendar",
            page_counter="PAGE 2 / 3",
        )
        self._draw_progress_card(canvas, state)
        self._draw_todo_list_card(canvas, state)
        return ensure_frame_bytes(canvas.to_bytes())

    def _draw_progress_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            48,
            120,
            1772,
            184,
            title="",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            border_width=2,
            shadow=True,
        )
        pad_x = 32
        usable_w = inner.width - 2 * pad_x

        todos = tuple(getattr(state, "todos", ()) or ())
        total = len(todos)
        done = sum(1 for item in todos if bool(getattr(item, "done", False)))
        ratio = (done / total) if total > 0 else 0.0
        pct = int(round(ratio * 100))

        weekday = str(getattr(state, "weekday", "")).upper()
        date_str = str(getattr(state, "date_str", ""))
        time_hm = str(getattr(state, "time_hm", "--:--"))

        left_heading = f"{weekday}  //  {date_str}" if weekday and date_str else (weekday or date_str or "TODAY")
        stats_text = f"{done} / {total} COMPLETED ({pct}%)   |   {time_hm}"

        top_y = inner.y + 20
        head_scale = fit_text_scale(left_heading, usable_w // 2, 36, min_scale=2, max_scale=4)
        _, head_h = measure_text(left_heading, scale=head_scale)
        draw_text(
            canvas,
            inner.x + pad_x,
            top_y,
            left_heading,
            scale=head_scale,
            level=INK_BLACK,
            max_width=usable_w // 2,
        )

        stat_scale = fit_text_scale(stats_text, usable_w // 2, 34, min_scale=2, max_scale=4)
        _, stat_h = measure_text(stats_text, scale=stat_scale)
        draw_text_right(
            canvas,
            inner.x + inner.width - pad_x,
            top_y + max(0, (head_h - stat_h) // 2),
            stats_text,
            scale=stat_scale,
            level=INK_DARK,
            max_width=usable_w // 2,
        )

        bar_y = top_y + max(head_h, stat_h) + 26
        bar_h = max(34, min(48, inner.y + inner.height - bar_y - 22))
        draw_progress_bar(
            canvas,
            inner.x + pad_x,
            bar_y,
            usable_w,
            bar_h,
            ratio,
            fill_level=INK_BLACK,
            bg_level=INK_SURFACE,
            border_level=INK_BLACK,
            label=f"{pct}%",
        )

    def _draw_todo_list_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            48,
            336,
            1772,
            904,
            title="AGENDA & TASKS",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        pad_x = 32
        usable_w = inner.width - 2 * pad_x
        todos = tuple(getattr(state, "todos", ()) or ())

        if not todos:
            empty_msg = "NO SCHEDULED ITEMS FOR TODAY"
            sc = fit_text_scale(empty_msg, usable_w, 44, min_scale=3, max_scale=5)
            ew, eh = measure_text(empty_msg, scale=sc)
            draw_text(
                canvas,
                inner.x + (inner.width - ew) // 2,
                inner.y + (inner.height - eh) // 2,
                empty_msg,
                scale=sc,
                level=INK_MUTED,
            )
            return

        overflow = 0
        if len(todos) > MAX_VISIBLE_TODOS:
            visible = todos[: MAX_VISIBLE_TODOS - 1]
            overflow = len(todos) - len(visible)
        else:
            visible = todos

        footer_reserve = 56 if overflow > 0 else 16
        avail_h = max(120, inner.height - 20 - footer_reserve)
        row_h = min(104, max(64, avail_h // max(1, len(visible))))

        text_scale = fit_text_scale("00:00  Sample Schedule Task", usable_w - 360, min(38, row_h - 26), min_scale=2, max_scale=4)
        _, text_h = measure_text("Ag", scale=text_scale)

        time_col_w = 180
        tag_pill_w = 224
        tag_pill_h = min(48, row_h - 24)

        for idx, item in enumerate(visible):
            ry = inner.y + 12 + idx * row_h
            is_done = bool(getattr(item, "done", False))
            time_str = str(getattr(item, "time_str", ""))
            title = str(getattr(item, "title", ""))
            tag = str(getattr(item, "tag", "") or "").strip()

            # Subtle zebra highlight on alternating pending rows for rapid scanning
            if idx % 2 == 1:
                canvas.fill_rect(inner.x + 12, ry + 2, inner.width - 24, row_h - 4, INK_SURFACE)
            if idx > 0:
                canvas.draw_hline(inner.x + pad_x, ry, usable_w, thickness=1, level=INK_RULE)

            # Status icon (check / box)
            icon_bmp = ICONS["check"] if is_done else ICONS["box"]
            isc = icon_scale_for_box(icon_bmp, 40, min(40, row_h - 20))
            iw, ih = icon_dimensions(icon_bmp, isc)
            icon_x = inner.x + pad_x
            draw_icon(
                canvas,
                icon_x,
                ry + (row_h - ih) // 2,
                icon_bmp,
                scale=isc,
                fg_level=INK_MID if is_done else INK_BLACK,
            )

            # Time column
            time_x = icon_x + iw + 26
            text_y = ry + (row_h - text_h) // 2
            draw_text(
                canvas,
                time_x,
                text_y,
                time_str,
                scale=text_scale,
                level=INK_MID if is_done else INK_DARK,
                max_width=time_col_w - 16,
            )

            # Optional tag badge at right edge
            right_limit = inner.x + inner.width - pad_x
            if tag:
                pill_x = right_limit - tag_pill_w
                pill_y = ry + (row_h - tag_pill_h) // 2
                draw_pill(
                    canvas,
                    pill_x,
                    pill_y,
                    tag_pill_w,
                    tag_pill_h,
                    tag.upper(),
                    fill_level=INK_WHITE if is_done else INK_BLACK,
                    text_level=INK_MID if is_done else INK_WHITE,
                    border_level=INK_MUTED if is_done else INK_BLACK,
                    border_thickness=2,
                    max_scale=3,
                )
                right_limit = pill_x - 24

            # Task title
            title_x = time_x + time_col_w
            title_max_w = max(120, right_limit - title_x)
            rendered_w, _ = draw_text(
                canvas,
                title_x,
                text_y,
                title,
                scale=text_scale,
                level=INK_MID if is_done else INK_BLACK,
                max_width=title_max_w,
            )

            # Crisp strikethrough on completed items
            if is_done and rendered_w > 0:
                strike_y = text_y + text_h // 2
                canvas.draw_hline(title_x, strike_y, min(rendered_w, title_max_w), thickness=2, level=INK_MID)

        if overflow > 0:
            foot_y = inner.y + inner.height - 44
            canvas.draw_hline(inner.x + pad_x, foot_y - 10, usable_w, thickness=1, level=INK_RULE)
            draw_text(
                canvas,
                inner.x + pad_x,
                foot_y,
                f"+ {overflow} MORE SCHEDULED TASK(S)",
                scale=3,
                level=INK_MID,
                max_width=usable_w,
            )
