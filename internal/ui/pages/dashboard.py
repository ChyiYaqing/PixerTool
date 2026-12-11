"""Dashboard e-ink page: large clock, weather summary, briefing, and device sync badge."""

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
    draw_text_centered,
    draw_text_right,
    ensure_frame_bytes,
    fit_text_scale,
    format_sync_age,
    icon_dimensions,
    icon_scale_for_box,
    resolve_weather_icon,
)
from pixer.hal import Rect

# Hardware-aligned partial refresh regions (x % 16 == 0, whole 1 KiB blocks)
RECT_CLOCK = Rect(32, 112, 1152, 576)
RECT_WEATHER = Rect(1184, 112, 640, 576)
RECT_LOWER = Rect(32, 704, 1792, 560)
RECT_LIVE = Rect(32, 112, 1792, 1152)


def _wrap_two_lines(text: str, max_width: int, scale: int) -> tuple[str, Optional[str]]:
    """Split ``text`` into at most two clean word-wrapped lines for e-ink readability."""
    clean = " ".join((text or "").split())
    if not clean:
        return ("", None)
    w, _ = measure_text(clean, scale=scale)
    if w <= max_width:
        return (clean, None)

    words = clean.split(" ")
    line1_words: list[str] = []
    idx = 0
    while idx < len(words):
        candidate = " ".join(line1_words + [words[idx]])
        cw, _ = measure_text(candidate, scale=scale)
        if cw <= max_width or not line1_words:
            line1_words.append(words[idx])
            idx += 1
        else:
            break
    line1 = " ".join(line1_words)
    line2 = " ".join(words[idx:]) if idx < len(words) else None
    return (line1, line2)


def _clock_key(state: Any) -> tuple[Any, ...]:
    return (
        getattr(state, "time_hm", ""),
        getattr(state, "date_str", ""),
        getattr(state, "weekday", ""),
    )


def _weather_key(state: Any) -> tuple[Any, ...]:
    weather = getattr(state, "weather", None)
    if weather is None:
        return ()
    return (
        getattr(weather, "location", ""),
        getattr(weather, "condition", ""),
        getattr(weather, "icon", ""),
        getattr(weather, "temp_c", 0.0),
        getattr(weather, "high_c", 0.0),
        getattr(weather, "low_c", 0.0),
        getattr(weather, "humidity", 0),
    )


def _lower_key(state: Any) -> tuple[Any, ...]:
    todos = tuple(getattr(state, "todos", ()) or ())
    done_count = sum(1 for item in todos if bool(getattr(item, "done", False)))
    preview = tuple(
        (
            getattr(item, "time_str", ""),
            getattr(item, "title", ""),
            bool(getattr(item, "done", False)),
        )
        for item in todos[:3]
    )
    system = getattr(state, "system", None)
    sys_key = (
        (
            getattr(system, "battery_pct", 0),
            getattr(system, "wifi_ssid", ""),
            getattr(system, "wifi_rssi_dbm", 0),
            getattr(system, "sync_age_sec", 0),
            bool(getattr(system, "stale", False)),
        )
        if system is not None
        else ()
    )
    return (
        getattr(state, "headline", ""),
        len(todos),
        done_count,
        preview,
        sys_key,
        getattr(state, "revision", 0),
    )


class DashboardPage(Page):
    """Primary overview page with giant clock, weather summary, briefing, and sync status."""

    spec = PageSpec(
        page_id="dashboard",
        title="Dashboard",
        partial_rects=(RECT_CLOCK, RECT_WEATHER, RECT_LOWER, RECT_LIVE),
        full_refresh_every=6,
    )

    def dirty_rect(self, prev_state: Any, next_state: Any) -> Optional[Rect]:
        if prev_state is None or next_state is None:
            return None
        clock_changed = _clock_key(prev_state) != _clock_key(next_state)
        weather_changed = _weather_key(prev_state) != _weather_key(next_state)
        lower_changed = _lower_key(prev_state) != _lower_key(next_state)

        changed_count = int(clock_changed) + int(weather_changed) + int(lower_changed)
        if changed_count == 0:
            return None
        if changed_count > 1:
            return RECT_LIVE
        if clock_changed:
            return RECT_CLOCK
        if weather_changed:
            return RECT_WEATHER
        return RECT_LOWER

    def render(self, state: Any) -> bytes:
        canvas = create_canvas()
        draw_page_chrome(
            canvas,
            active_page_id=self.spec.page_id,
            header_title="DASHBOARD",
            header_icon_name="clock",
            page_counter="PAGE 1 / 3",
        )
        self._draw_clock_card(canvas, state)
        self._draw_weather_card(canvas, state)
        self._draw_briefing_card(canvas, state)
        self._draw_device_card(canvas, state)
        return ensure_frame_bytes(canvas.to_bytes())

    def _draw_clock_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            48,
            124,
            1112,
            544,
            title="LOCAL TIME",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        pad_x = 32
        cx = inner.x + inner.width // 2

        time_hm = str(getattr(state, "time_hm", "--:--"))
        clock_zone_h = int(inner.height * 0.68)
        clock_scale = fit_text_scale(
            time_hm,
            inner.width - 2 * pad_x,
            clock_zone_h - 32,
            min_scale=6,
            max_scale=28,
        )
        _, clock_h = measure_text(time_hm, scale=clock_scale)
        clock_y = inner.y + (clock_zone_h - clock_h) // 2
        draw_text_centered(
            canvas,
            cx,
            clock_y,
            time_hm,
            scale=clock_scale,
            level=INK_BLACK,
            max_width=inner.width - 2 * pad_x,
        )

        div_y = inner.y + clock_zone_h
        canvas.draw_hline(inner.x + pad_x, div_y, inner.width - 2 * pad_x, thickness=2, level=INK_RULE)

        weekday = str(getattr(state, "weekday", "")).upper()
        date_str = str(getattr(state, "date_str", ""))
        date_label = f"{weekday}   |   {date_str}" if weekday and date_str else (weekday or date_str)

        footer_y = div_y + 12
        footer_h = max(32, inner.y + inner.height - footer_y - 12)
        cal_bmp = ICONS["calendar"]
        cal_sc = icon_scale_for_box(cal_bmp, 44, min(44, footer_h - 8))
        cal_w, cal_h = icon_dimensions(cal_bmp, cal_sc)

        date_max_w = inner.width - 2 * pad_x - cal_w - 24
        date_scale = fit_text_scale(date_label, date_max_w, min(48, footer_h - 8), min_scale=2, max_scale=5)
        date_w, date_h = measure_text(date_label, scale=date_scale)
        total_w = cal_w + 20 + min(date_w, date_max_w)
        start_x = cx - total_w // 2

        draw_icon(
            canvas,
            start_x,
            footer_y + (footer_h - cal_h) // 2,
            cal_bmp,
            scale=cal_sc,
            fg_level=INK_DARK,
        )
        draw_text(
            canvas,
            start_x + cal_w + 20,
            footer_y + (footer_h - date_h) // 2,
            date_label,
            scale=date_scale,
            level=INK_DARK,
            max_width=date_max_w,
        )

    def _draw_weather_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            1200,
            124,
            620,
            544,
            title="WEATHER",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        weather = getattr(state, "weather", None)
        pad_x = 28
        usable_w = inner.width - 2 * pad_x

        location = str(getattr(weather, "location", "UNKNOWN")).upper()
        condition = str(getattr(weather, "condition", "N/A"))
        icon_name = str(getattr(weather, "icon", "sun"))
        temp_c = float(getattr(weather, "temp_c", 0.0))
        high_c = float(getattr(weather, "high_c", 0.0))
        low_c = float(getattr(weather, "low_c", 0.0))
        humidity = int(getattr(weather, "humidity", 0))

        # Location header
        loc_y = inner.y + 18
        loc_scale = fit_text_scale(location, usable_w, 34, min_scale=2, max_scale=4)
        _, loc_h = measure_text(location, scale=loc_scale)
        draw_text(
            canvas,
            inner.x + pad_x,
            loc_y,
            location,
            scale=loc_scale,
            level=INK_MID,
            max_width=usable_w,
        )

        # Icon + Big Temperature row
        hero_y = loc_y + loc_h + 26
        hero_h = 152
        w_bmp = resolve_weather_icon(icon_name)
        w_sc = icon_scale_for_box(w_bmp, 136, 136)
        iw, ih = icon_dimensions(w_bmp, w_sc)
        draw_icon(
            canvas,
            inner.x + pad_x,
            hero_y + (hero_h - ih) // 2,
            w_bmp,
            scale=w_sc,
            fg_level=INK_BLACK,
        )

        temp_str = f"{temp_c:.1f}°C"
        temp_x = inner.x + pad_x + iw + 24
        temp_max_w = max(80, inner.x + inner.width - pad_x - temp_x)
        temp_scale = fit_text_scale(temp_str, temp_max_w, 104, min_scale=4, max_scale=12)
        _, temp_h = measure_text(temp_str, scale=temp_scale)
        draw_text(
            canvas,
            temp_x,
            hero_y + (hero_h - temp_h) // 2,
            temp_str,
            scale=temp_scale,
            level=INK_BLACK,
            max_width=temp_max_w,
        )

        # Condition text
        cond_y = hero_y + hero_h + 16
        cond_scale = fit_text_scale(condition, usable_w, 40, min_scale=2, max_scale=4)
        _, cond_h = measure_text(condition, scale=cond_scale)
        draw_text(
            canvas,
            inner.x + pad_x,
            cond_y,
            condition,
            scale=cond_scale,
            level=INK_DARK,
            max_width=usable_w,
        )

        # Footer divider + High/Low & Humidity
        div_y = inner.y + inner.height - 92
        canvas.draw_hline(inner.x + pad_x, div_y, usable_w, thickness=1, level=INK_RULE)

        stats_y = div_y + 24
        hl_text = f"H {high_c:.0f}°  L {low_c:.0f}°"
        hum_text = f"HUM {humidity}%"
        stat_scale = fit_text_scale(f"{hl_text}   {hum_text}", usable_w, 34, min_scale=2, max_scale=3)
        draw_text(
            canvas,
            inner.x + pad_x,
            stats_y,
            hl_text,
            scale=stat_scale,
            level=INK_DARK,
            max_width=usable_w // 2 + 24,
        )
        draw_text_right(
            canvas,
            inner.x + inner.width - pad_x,
            stats_y,
            hum_text,
            scale=stat_scale,
            level=INK_MID,
            max_width=usable_w // 2,
        )

    def _draw_briefing_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            48,
            716,
            1112,
            528,
            title="BRIEFING & UPCOMING",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        pad_x = 32
        usable_w = inner.width - 2 * pad_x

        headline = str(getattr(state, "headline", "No briefing headline available."))
        head_scale = fit_text_scale("M" * 34, usable_w, 40, min_scale=3, max_scale=4)
        line1, line2 = _wrap_two_lines(headline, usable_w, head_scale)
        _, line_h = measure_text("Ag", scale=head_scale)

        head_y = inner.y + 18
        draw_text(canvas, inner.x + pad_x, head_y, line1, scale=head_scale, level=INK_BLACK, max_width=usable_w)
        if line2:
            draw_text(
                canvas,
                inner.x + pad_x,
                head_y + line_h + 10,
                line2,
                scale=head_scale,
                level=INK_BLACK,
                max_width=usable_w,
            )

        # Divider between headline and upcoming todos
        div_y = inner.y + 126
        canvas.draw_hline(inner.x + pad_x, div_y, usable_w, thickness=2, level=INK_RULE)

        todos = tuple(getattr(state, "todos", ()) or ())
        done_count = sum(1 for item in todos if bool(getattr(item, "done", False)))
        total_count = len(todos)

        sub_y = div_y + 18
        sub_scale = fit_text_scale("NEXT ON SCHEDULE", usable_w // 2, 28, min_scale=2, max_scale=3)
        draw_text(canvas, inner.x + pad_x, sub_y, "NEXT ON SCHEDULE", scale=sub_scale, level=INK_MID)
        draw_text_right(
            canvas,
            inner.x + inner.width - pad_x,
            sub_y,
            f"{done_count} / {total_count} DONE",
            scale=sub_scale,
            level=INK_DARK,
        )

        list_y = sub_y + 44
        list_h = max(60, inner.y + inner.height - list_y - 16)
        if not todos:
            draw_text(
                canvas,
                inner.x + pad_x,
                list_y + 24,
                "All clear - no scheduled tasks.",
                scale=3,
                level=INK_MUTED,
                max_width=usable_w,
            )
            return

        visible = todos[:3]
        row_h = list_h // 3
        row_scale = fit_text_scale("00:00  Sample Todo Item", usable_w - 80, min(32, row_h - 20), min_scale=2, max_scale=3)
        _, row_th = measure_text("Ag", scale=row_scale)

        for idx, item in enumerate(visible):
            ry = list_y + idx * row_h
            if idx > 0:
                canvas.draw_hline(inner.x + pad_x, ry, usable_w, thickness=1, level=INK_SURFACE)

            is_done = bool(getattr(item, "done", False))
            icon_bmp = ICONS["check"] if is_done else ICONS["box"]
            isc = icon_scale_for_box(icon_bmp, 32, min(32, row_h - 16))
            iw, ih = icon_dimensions(icon_bmp, isc)
            draw_icon(
                canvas,
                inner.x + pad_x,
                ry + (row_h - ih) // 2,
                icon_bmp,
                scale=isc,
                fg_level=INK_MID if is_done else INK_BLACK,
            )

            time_str = str(getattr(item, "time_str", ""))
            time_x = inner.x + pad_x + iw + 20
            draw_text(
                canvas,
                time_x,
                ry + (row_h - row_th) // 2,
                time_str,
                scale=row_scale,
                level=INK_MID,
                max_width=140,
            )

            title_x = time_x + 150
            title_max_w = max(80, inner.x + inner.width - pad_x - title_x)
            draw_text(
                canvas,
                title_x,
                ry + (row_h - row_th) // 2,
                str(getattr(item, "title", "")),
                scale=row_scale,
                level=INK_MUTED if is_done else INK_BLACK,
                max_width=title_max_w,
            )

    def _draw_device_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            1200,
            716,
            620,
            528,
            title="DEVICE & SYNC",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        system = getattr(state, "system", None)
        pad_x = 28
        usable_w = inner.width - 2 * pad_x

        battery_pct = int(getattr(system, "battery_pct", 0))
        wifi_ssid = str(getattr(system, "wifi_ssid", "OFFLINE"))
        wifi_rssi = int(getattr(system, "wifi_rssi_dbm", 0))
        sync_age = int(getattr(system, "sync_age_sec", 0))
        stale = bool(getattr(system, "stale", False))
        revision = int(getattr(state, "revision", 0))

        # Battery header + bar
        row1_y = inner.y + 20
        bat_bmp = ICONS["battery"]
        bat_sc = icon_scale_for_box(bat_bmp, 36, 36)
        bw, bh = icon_dimensions(bat_bmp, bat_sc)
        draw_icon(canvas, inner.x + pad_x, row1_y, bat_bmp, scale=bat_sc, fg_level=INK_BLACK)

        lbl_scale = fit_text_scale("BATTERY 100%", usable_w - bw - 20, 32, min_scale=2, max_scale=3)
        _, lh = measure_text("BATTERY", scale=lbl_scale)
        text_y = row1_y + max(0, (bh - lh) // 2)
        draw_text(canvas, inner.x + pad_x + bw + 16, text_y, "BATTERY", scale=lbl_scale, level=INK_DARK)
        draw_text_right(
            canvas,
            inner.x + inner.width - pad_x,
            text_y,
            f"{battery_pct}%",
            scale=lbl_scale,
            level=INK_BLACK,
        )

        bar_y = row1_y + max(bh, lh) + 18
        draw_progress_bar(
            canvas,
            inner.x + pad_x,
            bar_y,
            usable_w,
            34,
            battery_pct / 100.0,
            fill_level=INK_BLACK if battery_pct > 20 else INK_MID,
            bg_level=INK_SURFACE,
            border_level=INK_BLACK,
        )

        # Wi-Fi row
        wifi_y = bar_y + 62
        wifi_bmp = ICONS["wifi"]
        wifi_sc = icon_scale_for_box(wifi_bmp, 36, 36)
        ww, wh = icon_dimensions(wifi_bmp, wifi_sc)
        draw_icon(canvas, inner.x + pad_x, wifi_y, wifi_bmp, scale=wifi_sc, fg_level=INK_BLACK)

        rssi_str = f"{wifi_rssi} dBm"
        rssi_w, _ = measure_text(rssi_str, scale=lbl_scale)
        ssid_x = inner.x + pad_x + ww + 16
        ssid_max_w = max(80, inner.x + inner.width - pad_x - rssi_w - 20 - ssid_x)
        wtext_y = wifi_y + max(0, (wh - lh) // 2)
        draw_text(canvas, ssid_x, wtext_y, wifi_ssid, scale=lbl_scale, level=INK_BLACK, max_width=ssid_max_w)
        draw_text_right(canvas, inner.x + inner.width - pad_x, wtext_y, rssi_str, scale=lbl_scale, level=INK_MID)

        # Divider
        div_y = wifi_y + max(wh, lh) + 28
        canvas.draw_hline(inner.x + pad_x, div_y, usable_w, thickness=1, level=INK_RULE)

        # Sync age row
        sync_y = div_y + 22
        draw_text(canvas, inner.x + pad_x, sync_y, "LAST SYNC", scale=lbl_scale, level=INK_MID)
        draw_text_right(
            canvas,
            inner.x + inner.width - pad_x,
            sync_y,
            format_sync_age(sync_age),
            scale=lbl_scale,
            level=INK_BLACK,
        )

        # Sync status badge at bottom
        pill_h = 64
        pill_y = inner.y + inner.height - pill_h - 24
        if stale:
            draw_pill(
                canvas,
                inner.x + pad_x,
                pill_y,
                usable_w,
                pill_h,
                "STALE / CACHED DATA",
                fill_level=INK_BLACK,
                text_level=INK_WHITE,
                border_level=INK_BLACK,
                max_scale=3,
            )
        else:
            draw_pill(
                canvas,
                inner.x + pad_x,
                pill_y,
                usable_w,
                pill_h,
                f"LIVE SYNC  //  REV #{revision}",
                fill_level=INK_SURFACE,
                text_level=INK_BLACK,
                border_level=INK_BLACK,
                max_scale=3,
            )
