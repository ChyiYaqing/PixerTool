"""System Status & Weather e-ink page with telemetry bars, Wi-Fi info, and stale badge."""

from __future__ import annotations

from typing import Any, Optional

from internal.data import IndoorAir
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
RECT_WEATHER = Rect(32, 112, 896, 1152)
RECT_TELEMETRY = Rect(928, 112, 896, 1152)
RECT_LIVE = Rect(32, 112, 1792, 1152)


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
        getattr(weather, "wind_kmh", 0.0),
    )


def _telemetry_key(state: Any) -> tuple[Any, ...]:
    system = getattr(state, "system", None)
    if system is None:
        return (getattr(state, "time_hm", ""),)
    return (
        getattr(state, "time_hm", ""),
        getattr(state, "indoor_air", None),
        getattr(system, "battery_pct", 0),
        getattr(system, "wifi_ssid", ""),
        getattr(system, "wifi_rssi_dbm", 0),
        getattr(system, "cpu_pct", 0.0),
        getattr(system, "mem_pct", 0.0),
        getattr(system, "uptime_str", ""),
        getattr(system, "firmware", ""),
        getattr(system, "sync_age_sec", 0),
        bool(getattr(system, "stale", False)),
    )


class StatusPage(Page):
    """Detailed weather metrics and device telemetry page with offline/stale warning."""

    spec = PageSpec(
        page_id="status",
        title="Status",
        partial_rects=(RECT_WEATHER, RECT_TELEMETRY, RECT_LIVE),
        full_refresh_every=4,
    )

    def dirty_rect(self, prev_state: Any, next_state: Any) -> Optional[Rect]:
        if prev_state is None or next_state is None:
            return None
        weather_changed = _weather_key(prev_state) != _weather_key(next_state)
        telemetry_changed = _telemetry_key(prev_state) != _telemetry_key(next_state)
        if not weather_changed and not telemetry_changed:
            return None
        if weather_changed and telemetry_changed:
            return RECT_LIVE
        if weather_changed:
            return RECT_WEATHER
        return RECT_TELEMETRY

    def render(self, state: Any) -> bytes:
        canvas = create_canvas()
        draw_page_chrome(
            canvas,
            active_page_id=self.spec.page_id,
            header_title="SYSTEM STATUS & WEATHER",
            header_icon_name="wifi",
            page_counter="PAGE 3 / 3",
        )
        self._draw_weather_detail_card(canvas, state)
        self._draw_telemetry_card(canvas, state)
        return ensure_frame_bytes(canvas.to_bytes())

    def _draw_weather_detail_card(self, canvas: Any, state: Any) -> None:
        inner = draw_card(
            canvas,
            48,
            124,
            856,
            1120,
            title="WEATHER CONDITIONS",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        weather = getattr(state, "weather", None)
        pad_x = 32
        usable_w = inner.width - 2 * pad_x

        location = str(getattr(weather, "location", "UNKNOWN")).upper()
        condition = str(getattr(weather, "condition", "N/A"))
        icon_name = str(getattr(weather, "icon", "sun"))
        temp_c = float(getattr(weather, "temp_c", 0.0))
        high_c = float(getattr(weather, "high_c", 0.0))
        low_c = float(getattr(weather, "low_c", 0.0))
        humidity = int(getattr(weather, "humidity", 0))
        wind_kmh = float(getattr(weather, "wind_kmh", 0.0))

        # Location subtitle
        loc_y = inner.y + 22
        loc_scale = fit_text_scale(location, usable_w, 38, min_scale=2, max_scale=4)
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

        # Weather icon + Large Temperature
        hero_y = loc_y + loc_h + 32
        hero_h = 204
        w_bmp = resolve_weather_icon(icon_name)
        w_sc = icon_scale_for_box(w_bmp, 184, 184)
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
        temp_x = inner.x + pad_x + iw + 32
        temp_max_w = max(120, inner.x + inner.width - pad_x - temp_x)
        temp_scale = fit_text_scale(temp_str, temp_max_w, 136, min_scale=5, max_scale=15)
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

        # Condition label
        cond_y = hero_y + hero_h + 24
        cond_scale = fit_text_scale(condition, usable_w, 46, min_scale=3, max_scale=5)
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

        # Divider above 2x2 metrics grid
        div_y = cond_y + cond_h + 32
        canvas.draw_hline(inner.x + pad_x, div_y, usable_w, thickness=2, level=INK_RULE)

        grid_y = div_y + 32
        grid_h = max(240, inner.y + inner.height - grid_y - 28)
        tile_gap = 24
        tile_w = (usable_w - tile_gap) // 2
        tile_h = (grid_h - tile_gap) // 2

        metrics = (
            ("DAILY HIGH", f"{high_c:.1f}°C"),
            ("DAILY LOW", f"{low_c:.1f}°C"),
            ("HUMIDITY", f"{humidity}%"),
            ("WIND SPEED", f"{wind_kmh:.1f} km/h"),
        )
        for idx, (label, value) in enumerate(metrics):
            col = idx % 2
            row = idx // 2
            tx = inner.x + pad_x + col * (tile_w + tile_gap)
            ty = grid_y + row * (tile_h + tile_gap)
            self._draw_metric_tile(canvas, tx, ty, tile_w, tile_h, label, value)

    def _draw_metric_tile(
        self,
        canvas: Any,
        x: int,
        y: int,
        w: int,
        h: int,
        label: str,
        value: str,
    ) -> None:
        canvas.fill_rect(x, y, w, h, INK_SURFACE)
        canvas.stroke_rect(x, y, w, h, thickness=2, level=INK_RULE)

        lbl_scale = fit_text_scale(label, w - 32, 30, min_scale=2, max_scale=3)
        _, lbl_h = measure_text(label, scale=lbl_scale)
        draw_text_centered(
            canvas,
            x + w // 2,
            y + 24,
            label,
            scale=lbl_scale,
            level=INK_MID,
            max_width=w - 32,
        )

        val_zone_y = y + 24 + lbl_h + 16
        val_zone_h = max(40, y + h - val_zone_y - 20)
        val_scale = fit_text_scale(value, w - 32, min(68, val_zone_h), min_scale=3, max_scale=7)
        _, val_h = measure_text(value, scale=val_scale)
        draw_text_centered(
            canvas,
            x + w // 2,
            val_zone_y + (val_zone_h - val_h) // 2,
            value,
            scale=val_scale,
            level=INK_BLACK,
            max_width=w - 24,
        )

    def _draw_indoor_air(self, canvas: Any, air: IndoorAir) -> None:
        title = "INDOOR AIR" if any(v is not None for v in air) else "INDOOR AIR  /  UNAVAILABLE"
        inner = draw_card(canvas, 944, 124, 876, 416, title=title)
        metrics = (
            ("CO₂ (ppm)", air.co2, 0),
            ("TEMP (°C)", air.temperature, 1),
            ("HUMIDITY (%)", air.humidity, 1),
            ("PM2.5 (µg/m³)", air.pm25, 0),
            ("PM10 (µg/m³)", air.pm10, 0),
            ("TVOC (ppb)", air.tvoc, 0),
        )
        gap = 12
        width = (inner.width - 2 * gap) // 3
        height = (inner.height - gap) // 2
        for idx, (label, reading, decimals) in enumerate(metrics):
            x = inner.x + (idx % 3) * (width + gap)
            y = inner.y + (idx // 3) * (height + gap)
            value = "--" if reading is None else f"{reading:.{decimals}f}"
            self._draw_metric_tile(canvas, x, y, width, height, label, value)

    def _draw_telemetry_card(self, canvas: Any, state: Any) -> None:
        air = getattr(state, "indoor_air", None)
        compact = air is not None
        if air is not None:
            self._draw_indoor_air(canvas, air)
        top = 560 if compact else 124
        inner = draw_card(
            canvas,
            944,
            top,
            876,
            1244 - top,
            title="SYSTEM TELEMETRY",
            border_level=INK_BLACK,
            fill_level=INK_WHITE,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        system = getattr(state, "system", None)
        pad_x = 32
        usable_w = inner.width - 2 * pad_x

        time_hm = str(getattr(state, "time_hm", "--:--"))
        battery_pct = int(getattr(system, "battery_pct", 0))
        cpu_pct = float(getattr(system, "cpu_pct", 0.0))
        mem_pct = float(getattr(system, "mem_pct", 0.0))
        wifi_ssid = str(getattr(system, "wifi_ssid", "OFFLINE"))
        wifi_rssi = int(getattr(system, "wifi_rssi_dbm", 0))
        uptime_str = str(getattr(system, "uptime_str", "--"))
        firmware = str(getattr(system, "firmware", "unknown"))
        sync_age = int(getattr(system, "sync_age_sec", 0))
        stale = bool(getattr(system, "stale", False))

        # Top health / STALE warning banner
        banner_y = inner.y + 20
        banner_h = 50 if compact else 70
        if stale:
            draw_pill(
                canvas,
                inner.x + pad_x,
                banner_y,
                usable_w,
                banner_h,
                "STALE / CACHED  -  USING FALLBACK",
                fill_level=INK_BLACK,
                text_level=INK_WHITE,
                border_level=INK_BLACK,
                border_thickness=2,
                max_scale=3,
            )
        else:
            draw_pill(
                canvas,
                inner.x + pad_x,
                banner_y,
                usable_w,
                banner_h,
                f"ONLINE TELEMETRY   |   {time_hm}",
                fill_level=INK_SURFACE,
                text_level=INK_BLACK,
                border_level=INK_BLACK,
                border_thickness=2,
                max_scale=3,
            )

        # Battery, CPU, and Memory progress bars
        bars_y = banner_y + banner_h + (20 if compact else 32)
        bar_specs = (
            ("BATTERY", f"{battery_pct}%", battery_pct / 100.0, ICONS["battery"]),
            ("CPU LOAD", f"{cpu_pct:.1f}%", cpu_pct / 100.0, None),
            ("MEMORY", f"{mem_pct:.1f}%", mem_pct / 100.0, None),
        )
        block_h = 78 if compact else 118
        lbl_scale = fit_text_scale("BATTERY 100.0%", usable_w, 32, min_scale=2, max_scale=3)
        _, lbl_h = measure_text("BATTERY", scale=lbl_scale)

        for idx, (label, val_str, ratio, icon_bmp) in enumerate(bar_specs):
            by = bars_y + idx * block_h
            label_x = inner.x + pad_x
            row_top_h = lbl_h
            if icon_bmp is not None:
                isc = icon_scale_for_box(icon_bmp, 32, 32)
                iw, ih = icon_dimensions(icon_bmp, isc)
                row_top_h = max(lbl_h, ih)
                draw_icon(
                    canvas,
                    label_x,
                    by + (row_top_h - ih) // 2,
                    icon_bmp,
                    scale=isc,
                    fg_level=INK_BLACK,
                )
                label_x += iw + 14

            draw_text(
                canvas,
                label_x,
                by + (row_top_h - lbl_h) // 2,
                label,
                scale=lbl_scale,
                level=INK_DARK,
            )
            draw_text_right(
                canvas,
                inner.x + inner.width - pad_x,
                by + (row_top_h - lbl_h) // 2,
                val_str,
                scale=lbl_scale,
                level=INK_BLACK,
            )
            draw_progress_bar(
                canvas,
                inner.x + pad_x,
                by + row_top_h + (8 if compact else 14),
                usable_w,
                22 if compact else 40,
                ratio,
                fill_level=INK_BLACK if idx == 0 else INK_DARK,
                bg_level=INK_SURFACE,
                border_level=INK_BLACK,
            )

        # Divider above connectivity & runtime metadata
        div_y = bars_y + len(bar_specs) * block_h + 10
        canvas.draw_hline(inner.x + pad_x, div_y, usable_w, thickness=2, level=INK_RULE)

        # Connectivity & Firmware spec table
        meta_y = div_y + 20
        meta_h = max(240, inner.y + inner.height - meta_y - 20)
        rows = (
            ("WI-FI SSID", wifi_ssid, ICONS["wifi"]),
            ("SIGNAL RSSI", f"{wifi_rssi} dBm", None),
            ("FIRMWARE", firmware, None),
            ("UPTIME", uptime_str, None),
            ("SYNC AGE", f"{format_sync_age(sync_age)} (STALE)" if stale else format_sync_age(sync_age), None),
        )
        row_h = meta_h // len(rows)
        meta_scale = fit_text_scale("SIGNAL RSSI", usable_w // 2, min(32, row_h - 18), min_scale=2, max_scale=3)
        _, meta_th = measure_text("Ag", scale=meta_scale)

        for idx, (key, value, icon_bmp) in enumerate(rows):
            ry = meta_y + idx * row_h
            if idx > 0:
                canvas.draw_hline(inner.x + pad_x, ry, usable_w, thickness=1, level=INK_SURFACE)

            kx = inner.x + pad_x
            if icon_bmp is not None:
                isc = icon_scale_for_box(icon_bmp, 32, min(32, row_h - 14))
                iw, ih = icon_dimensions(icon_bmp, isc)
                draw_icon(
                    canvas,
                    kx,
                    ry + (row_h - ih) // 2,
                    icon_bmp,
                    scale=isc,
                    fg_level=INK_BLACK,
                )
                kx += iw + 14

            ty = ry + (row_h - meta_th) // 2
            draw_text(canvas, kx, ty, key, scale=meta_scale, level=INK_MID, max_width=usable_w // 2 - 20)
            draw_text_right(
                canvas,
                inner.x + inner.width - pad_x,
                ty,
                value,
                scale=meta_scale,
                level=INK_BLACK,
                max_width=usable_w // 2 + 24,
            )
