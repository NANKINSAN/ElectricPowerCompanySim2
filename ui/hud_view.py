"""Top HUD, frequency meter, 24h bar, message bar, and right side panels."""

from __future__ import annotations

import pyxel

from core.controllers import interpolate_curve
from core.engine import SimulationEngine
from core.models import LineStatus, UpgradeType, WeatherType
from ui.font import FontRenderer

# Strict layout coordinates from docs/04_UI_UX_SPEC.md
SCREEN_W = 480
SCREEN_H = 270
LEFT_W = 340
RIGHT_X = 340
RIGHT_W = 140

TOP_HUD_Y, TOP_HUD_H = 0, 22
FREQ_BAR_Y, FREQ_BAR_H = 22, 20
MSG_BAR_Y, MSG_BAR_H = 42, 12
MAP_Y, MAP_H = 54, 156
TREND_Y, TREND_H = 54, 78
SUMMARY_Y, SUMMARY_H = 132, 78
PANEL_Y, PANEL_H = 210, 60


def _format_hour(hour: float) -> str:
    h = int(hour) % 24
    m = int((hour - int(hour)) * 60.0)
    return f"{h:02d}:{m:02d}"


def _weather_label(weather: WeatherType, has_bdf: bool) -> tuple[str, int]:
    if weather == WeatherType.SUNNY:
        return ("晴れ" if has_bdf else "SUNNY", 10)
    if weather == WeatherType.CLOUDY:
        return ("くもり" if has_bdf else "CLOUDY", 6)
    return ("雨" if has_bdf else "RAIN", 12)


class HudView:
    """Renders top HUD, frequency meter, 24h bar, message bar, and right panels."""

    def draw(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        frame: int,
        status_toast: str = "",
    ) -> None:
        self._draw_top_hud(engine, font)
        self._draw_freq_meter(engine, font, frame)
        self._draw_24h_bar(engine, font)
        self._draw_message_bar(engine, font, status_toast)
        self._draw_trend_panel(engine, font)
        self._draw_summary_panel(engine, font)

    def _draw_top_hud(self, engine: SimulationEngine, font: FontRenderer) -> None:
        state = engine.state
        pyxel.clip(0, TOP_HUD_Y, SCREEN_W, TOP_HUD_H)
        pyxel.rect(0, TOP_HUD_Y, SCREEN_W, TOP_HUD_H, 1)
        pyxel.line(0, TOP_HUD_H - 1, SCREEN_W - 1, TOP_HUD_H - 1, 5)

        # RUN / PAUSE badge
        if state.paused:
            pyxel.rect(4, 3, 44, 15, 9)
            pyxel.rectb(4, 3, 44, 15, 10)
            font.draw_center(26, 7, "PAUSE", 0)
        else:
            pyxel.rect(4, 3, 44, 15, 3)
            pyxel.rectb(4, 3, 44, 15, 11)
            font.draw_center(26, 7, "RUN", 7)

        # Day & Clock
        day_str = (
            f"D{state.day}/{state.target_days} {_format_hour(state.hour)}"
            if not state.is_endless
            else f"D{state.day} {_format_hour(state.hour)}"
        )
        font.draw(54, 7, day_str, 7)

        # Weather
        w_text, w_col = _weather_label(state.weather, font.has_bdf)
        font.draw(124, 7, w_text, w_col)

        # Money & Price multiplier
        money_str = f"Y{state.money_int:,}"
        font.draw(166, 7, money_str, 10)
        price_col = 9 if state.price_multiplier >= 1.3 else (12 if state.price_multiplier < 0.9 else 6)
        font.draw(236, 7, f"x{state.price_multiplier:.2f}", price_col)

        # Supply / Demand / Net summary
        gen_str = f"GEN:{state.total_gen_mw:5.1f}"
        load_str = f"LD:{state.total_load_mw:5.1f}"
        net = state.net_power_mw
        net_col = 11 if abs(net) <= 5.0 else (9 if net > 0 else 8)
        net_str = f"{net:+5.1f}MW"

        font.draw(276, 3, gen_str, 11)
        font.draw(276, 12, load_str, 14)
        font.draw_right(SCREEN_W - 6, 7, net_str, net_col)

        pyxel.clip()

    def _draw_freq_meter(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        frame: int,
    ) -> None:
        state = engine.state
        cfg = engine.config
        pyxel.clip(0, FREQ_BAR_Y, LEFT_W, FREQ_BAR_H)
        pyxel.rect(0, FREQ_BAR_Y, LEFT_W, FREQ_BAR_H, 0)
        pyxel.line(0, FREQ_BAR_Y + FREQ_BAR_H - 1, LEFT_W - 1, FREQ_BAR_Y + FREQ_BAR_H - 1, 5)
        pyxel.line(LEFT_W - 1, FREQ_BAR_Y, LEFT_W - 1, FREQ_BAR_Y + FREQ_BAR_H - 1, 5)

        # Meter bar bounds: x=4..280 (width 276)
        bar_x, bar_y, bar_w, bar_h = 4, FREQ_BAR_Y + 3, 276, 13
        pyxel.rect(bar_x, bar_y, bar_w, bar_h, 1)

        # Display span: 58.50 Hz .. 61.50 Hz (center 60.00 Hz)
        span = 1.50
        f_min = cfg.nominal_freq - span
        f_max = cfg.nominal_freq + span

        def freq_to_x(f: float) -> int:
            ratio = (f - f_min) / (f_max - f_min)
            ratio = max(0.0, min(1.0, ratio))
            return bar_x + int(round(ratio * (bar_w - 1)))

        # Safe zone band (green)
        safe_x0 = freq_to_x(cfg.nominal_freq - state.freq_tolerance)
        safe_x1 = freq_to_x(cfg.nominal_freq + state.freq_tolerance)
        pyxel.rect(safe_x0, bar_y + 1, max(1, safe_x1 - safe_x0), bar_h - 2, 3)

        # Super-stable band (+/- 0.15 Hz) subtle markers
        st_x0 = freq_to_x(cfg.nominal_freq - cfg.stable_freq_band)
        st_x1 = freq_to_x(cfg.nominal_freq + cfg.stable_freq_band)
        pyxel.line(st_x0, bar_y + 1, st_x0, bar_y + bar_h - 2, 11)
        pyxel.line(st_x1, bar_y + 1, st_x1, bar_y + bar_h - 2, 11)

        # 60.00 Hz center line
        cx = freq_to_x(cfg.nominal_freq)
        pyxel.line(cx, bar_y, cx, bar_y + bar_h - 1, 7)

        # Violation progress bar along bottom of meter if violating
        violating = abs(state.frequency - cfg.nominal_freq) > state.freq_tolerance
        if state.violation_timer > 0.0:
            v_ratio = min(1.0, state.violation_timer / max(0.1, state.max_violation_sec))
            vw = int(bar_w * v_ratio)
            pyxel.rect(bar_x, bar_y + bar_h - 2, vw, 2, 8)

        # Current frequency needle
        nx = freq_to_x(state.frequency)
        needle_col = 8 if violating else (11 if abs(state.frequency - cfg.nominal_freq) <= cfg.stable_freq_band else 10)
        pyxel.rect(nx - 1, bar_y + 1, 3, bar_h - 2, needle_col)

        # Blinking red border when violating
        border_col = 8 if (violating and (frame // 6) % 2 == 0) else 5
        pyxel.rectb(bar_x, bar_y, bar_w, bar_h, border_col)

        # Numeric readout (x=284..338)
        f_col = 8 if violating else (11 if abs(state.frequency - cfg.nominal_freq) <= cfg.stable_freq_band else 7)
        font.draw_right(LEFT_W - 4, FREQ_BAR_Y + 7, f"{state.frequency:5.2f}Hz", f_col)

        pyxel.clip()

    def _draw_24h_bar(self, engine: SimulationEngine, font: FontRenderer) -> None:
        state = engine.state
        cfg = engine.config
        pyxel.clip(RIGHT_X, FREQ_BAR_Y, RIGHT_W, FREQ_BAR_H)
        pyxel.rect(RIGHT_X, FREQ_BAR_Y, RIGHT_W, FREQ_BAR_H, 1)
        pyxel.line(RIGHT_X, FREQ_BAR_Y + FREQ_BAR_H - 1, SCREEN_W - 1, FREQ_BAR_Y + FREQ_BAR_H - 1, 5)

        bx, by, bw, bh = RIGHT_X + 4, FREQ_BAR_Y + 3, RIGHT_W - 8, 13
        # Day/night colored segments
        segments = [
            (0.0, 6.0, 0),
            (6.0, 10.0, 12),
            (10.0, 16.0, 10),
            (16.0, 21.0, 9),
            (21.0, 24.0, 0),
        ]
        for h0, h1, col in segments:
            x0 = bx + int(bw * (h0 / 24.0))
            x1 = bx + int(bw * (h1 / 24.0))
            pyxel.rect(x0, by + bh - 4, max(1, x1 - x0), 3, col)

        pyxel.rect(bx + 1, by + 1, bw - 2, bh - 5, 0)

        # Demand curve overlay when Future Forecast Radar upgrade is owned
        has_radar = UpgradeType.RADAR in state.upgrades
        if has_radar:
            prev_pt = None
            for px_i in range(0, bw - 2, 2):
                h = (px_i / float(max(1, bw - 3))) * 24.0
                val = interpolate_curve(h, cfg.demand_curve)
                # Normalize 0.5..1.4 into top area of bar
                norm = max(0.0, min(1.0, (val - 0.5) / 0.9))
                py = by + (bh - 5) - int(norm * (bh - 6))
                px = bx + 1 + px_i
                if prev_pt is not None:
                    pyxel.line(prev_pt[0], prev_pt[1], px, py, 14)
                prev_pt = (px, py)

        # Upcoming event markers on the 24h bar
        sec_per_hour = cfg.day_duration_sec / 24.0
        lead = engine.get_warning_lead_sec()
        for ev in state.scheduled_events:
            if ev.started:
                continue
            dt_ev = ev.trigger_sec - state.elapsed_sec
            if dt_ev < 0.0:
                continue
            if has_radar:
                # Show all events within the next 24h cycle
                if dt_ev > cfg.day_duration_sec:
                    continue
            else:
                if dt_ev > lead:
                    continue
            ev_clock = (ev.trigger_sec + state.start_hour_offset_sec) % cfg.day_duration_sec
            ev_hour = ev_clock / sec_per_hour
            ex = bx + int(bw * (ev_hour / 24.0))
            pyxel.rect(ex - 1, by + 1, 2, 4, 10)

        pyxel.rectb(bx, by, bw, bh, 12 if has_radar else 5)
        # Current hour marker
        mx = bx + int(bw * ((state.hour % 24.0) / 24.0))
        pyxel.line(mx, by, mx, by + bh - 1, 7)
        if not has_radar:
            font.draw(bx + 2, by + 1, "24H", 6)

        pyxel.clip()

    def _draw_message_bar(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        status_toast: str,
    ) -> None:
        state = engine.state
        pyxel.clip(0, MSG_BAR_Y, SCREEN_W, MSG_BAR_H)
        pyxel.rect(0, MSG_BAR_Y, SCREEN_W, MSG_BAR_H, 0)
        pyxel.line(0, MSG_BAR_Y + MSG_BAR_H - 1, SCREEN_W - 1, MSG_BAR_Y + MSG_BAR_H - 1, 5)

        if status_toast:
            text = status_toast
            col = 10
        elif state.logs:
            last = state.logs[-1]
            text = f"[{last.level}] {last.message}"
            col = 8 if last.level == "ALERT" else (10 if last.level in ("WARN", "EVENT") else 6)
        else:
            text = "READY"
            col = 6

        font.draw_clipped(4, MSG_BAR_Y + 3, text, col, SCREEN_W - 44)
        font.draw_right(SCREEN_W - 4, MSG_BAR_Y + 3, "[L]LOG", 13)
        pyxel.clip()

    def _draw_trend_panel(self, engine: SimulationEngine, font: FontRenderer) -> None:
        state = engine.state
        cfg = engine.config
        pyxel.clip(RIGHT_X, TREND_Y, RIGHT_W, TREND_H)
        pyxel.rect(RIGHT_X, TREND_Y, RIGHT_W, TREND_H, 1)
        pyxel.rectb(RIGHT_X, TREND_Y, RIGHT_W, TREND_H, 5)

        font.draw(RIGHT_X + 4, TREND_Y + 3, "TREND 60s", 13)
        font.draw(RIGHT_X + 86, TREND_Y + 3, "Hz", 11)
        font.draw(RIGHT_X + 100, TREND_Y + 3, "G", 12)
        font.draw(RIGHT_X + 110, TREND_Y + 3, "L", 14)

        gx = RIGHT_X + 5
        gw = RIGHT_W - 10

        # Top sub-graph: Frequency (60.0 +/- 1.0 Hz)
        f_gy, f_gh = TREND_Y + 12, 29
        pyxel.rect(gx, f_gy, gw, f_gh, 0)
        pyxel.rectb(gx, f_gy, gw, f_gh, 5)
        f_mid = f_gy + f_gh // 2
        pyxel.line(gx + 1, f_mid, gx + gw - 2, f_mid, 5)

        # Bottom sub-graph: Supply (cyan 12) vs Demand (pink 14)
        p_gy, p_gh = TREND_Y + 44, 29
        pyxel.rect(gx, p_gy, gw, p_gh, 0)
        pyxel.rectb(gx, p_gy, gw, p_gh, 5)

        samples = state.trend
        if len(samples) >= 2:
            t_end = samples[-1].elapsed_sec
            t_start = max(0.0, t_end - cfg.trend_history_sec)
            t_span = max(1.0, cfg.trend_history_sec)
            max_mw = max(
                100.0,
                max(max(s.total_gen, s.total_load) for s in samples) * 1.15,
            )

            prev_f = None
            prev_g = None
            prev_l = None
            for s in samples:
                rx = (s.elapsed_sec - t_start) / t_span
                px = gx + 1 + int(max(0.0, min(1.0, rx)) * (gw - 3))

                df = (s.frequency - cfg.nominal_freq) / 1.0
                py_f = f_mid - int(max(-1.0, min(1.0, df)) * (f_gh // 2 - 2))
                if prev_f is not None:
                    pyxel.line(prev_f[0], prev_f[1], px, py_f, 11)
                prev_f = (px, py_f)

                py_g = p_gy + p_gh - 2 - int(min(1.0, s.total_gen / max_mw) * (p_gh - 4))
                py_l = p_gy + p_gh - 2 - int(min(1.0, s.total_load / max_mw) * (p_gh - 4))
                if prev_g is not None:
                    pyxel.line(prev_g[0], prev_g[1], px, py_g, 12)
                if prev_l is not None:
                    pyxel.line(prev_l[0], prev_l[1], px, py_l, 14)
                prev_g = (px, py_g)
                prev_l = (px, py_l)

        pyxel.clip()

    def _draw_summary_panel(self, engine: SimulationEngine, font: FontRenderer) -> None:
        state = engine.state
        pyxel.clip(RIGHT_X, SUMMARY_Y, RIGHT_W, SUMMARY_H)
        pyxel.rect(RIGHT_X, SUMMARY_Y, RIGHT_W, SUMMARY_H, 1)
        pyxel.rectb(RIGHT_X, SUMMARY_Y, RIGHT_W, SUMMARY_H, 5)

        font.draw(RIGHT_X + 4, SUMMARY_Y + 3, "GRID SUMMARY", 13)

        op_gens = sum(1 for g in state.generators.values() if g.is_operational)
        tot_gens = len(state.generators)
        conn_loads = sum(1 for ld in state.loads.values() if ld.is_connected)
        tot_loads = len(state.loads)
        overloaded = sum(
            1 for ln in state.power_lines.values() if ln.status == LineStatus.OVERLOAD
        )

        y = SUMMARY_Y + 13
        font.draw(RIGHT_X + 6, y, f"G:{op_gens}/{tot_gens}  L:{conn_loads}/{tot_loads}", 11)
        y += 10
        v_left = max(0.0, state.max_violation_sec - state.violation_timer)
        v_col = 8 if state.violation_timer > 0.0 else 6
        font.draw(RIGHT_X + 6, y, f"H:{state.system_inertia:.0f}  GR:{v_left:3.1f}s", v_col)
        y += 10
        font.draw(RIGHT_X + 6, y, f"REV:Y{state.total_revenue_int:,}", 10)
        y += 10

        # Active / upcoming event or overload alert
        upcoming = engine.get_upcoming_events()
        if overloaded > 0:
            font.draw(RIGHT_X + 6, y, f"! LINE OVERLOAD: {overloaded}", 8)
        elif state.active_events:
            ae = state.active_events[0]
            font.draw_clipped(
                RIGHT_X + 6,
                y,
                f"EV:{ae.title} {ae.remaining_sec:.0f}s",
                9,
                RIGHT_W - 10,
            )
        elif upcoming:
            ev = upcoming[0]
            rem = max(0.0, ev.trigger_sec - state.elapsed_sec)
            font.draw_clipped(
                RIGHT_X + 6,
                y,
                f"NEXT:{ev.title} {rem:.0f}s",
                10,
                RIGHT_W - 10,
            )
        else:
            font.draw(RIGHT_X + 6, y, "STATUS: STABLE", 3)

        # Owned upgrade badges along bottom row
        badge_y = SUMMARY_Y + SUMMARY_H - 14
        badges = [
            (UpgradeType.LFC, "LFC"),
            (UpgradeType.RADAR, "RDR"),
            (UpgradeType.COOLING, "CLG"),
            (UpgradeType.QUICK_CMD, "QCK"),
        ]
        for idx, (u_type, label) in enumerate(badges):
            bx = RIGHT_X + 6 + idx * 33
            owned = u_type in state.upgrades
            pyxel.rect(bx, badge_y, 30, 10, 3 if owned else 0)
            pyxel.rectb(bx, badge_y, 30, 10, 11 if owned else 5)
            font.draw_center(bx + 15, badge_y + 2, label, 7 if owned else 5)

        pyxel.clip()
