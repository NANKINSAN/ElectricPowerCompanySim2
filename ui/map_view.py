"""Center power grid map view: substations, generators, loads, animated power lines, tooltips."""

from __future__ import annotations

import math
from typing import Optional

import pyxel

from core.engine import SimulationEngine
from core.models import (
    EventType,
    Generator,
    GeneratorType,
    LineStatus,
    Load,
    PumpedHydroMode,
    Substation,
    WeatherType,
)
from ui.font import FontRenderer
from ui.hud_view import LEFT_W, MAP_H, MAP_Y

NODE_RADIUS = 13


class MapView:
    """Renders the power grid map in x=0..340, y=54..210 and handles hit-testing."""

    def __init__(self) -> None:
        self._line_phases: dict[str, float] = {}

    def reset_phases(self) -> None:
        self._line_phases.clear()

    def update(self, engine: SimulationEngine) -> None:
        """Advance power-line flow pulse phases monotonically (no aliasing or reverse jump)."""
        state = engine.state
        if state.paused:
            return
        for line in state.power_lines.values():
            if not line.is_connected or abs(line.flow_mw) <= 0.5:
                continue
            p0 = self._node_pos(engine, line.from_id)
            p1 = self._node_pos(engine, line.to_id)
            if p0 is None or p1 is None:
                continue
            dist = max(20.0, math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
            # Smooth pixel speed: 0.35..1.60 px/frame, clamped to <= 0.035 phase/frame
            px_per_frame = 0.35 + min(1.25, abs(line.flow_mw) / 100.0)
            delta_phase = min(0.035, px_per_frame / dist)
            self._line_phases[line.id] = (self._line_phases.get(line.id, 0.0) + delta_phase) % 1.0

    def hit_test(
        self,
        mx: int,
        my: int,
        engine: SimulationEngine,
    ) -> Optional[tuple[str, str]]:
        """Return (kind, obj_id) if mouse is over a map object, else None."""
        if not (0 <= mx < LEFT_W and MAP_Y <= my < MAP_Y + MAP_H):
            return None

        state = engine.state
        for gid, gen in state.generators.items():
            if abs(mx - gen.x) <= NODE_RADIUS and abs(my - gen.y) <= NODE_RADIUS:
                return ("gen", gid)
        for lid, load in state.loads.items():
            if abs(mx - load.x) <= NODE_RADIUS and abs(my - load.y) <= NODE_RADIUS:
                return ("load", lid)
        for sid, sub in state.substations.items():
            if abs(mx - sub.x) <= NODE_RADIUS and abs(my - sub.y) <= NODE_RADIUS:
                return ("sub", sid)
        for slot_id, slot in state.build_slots.items():
            if slot.occupied_by is None:
                if abs(mx - slot.x) <= 10 and abs(my - slot.y) <= 8:
                    return ("slot", slot_id)
        return None

    def is_in_map(self, mx: int, my: int) -> bool:
        return 0 <= mx < LEFT_W and MAP_Y <= my < MAP_Y + MAP_H

    def draw(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        frame: int,
        selected: Optional[tuple[str, str]],
        hovered: Optional[tuple[str, str]],
    ) -> None:
        state = engine.state
        pyxel.clip(0, MAP_Y, LEFT_W, MAP_H)

        # Background color shifts subtly by time of day
        bg_col = self._bg_color(state.hour)
        pyxel.rect(0, MAP_Y, LEFT_W, MAP_H, bg_col)

        # Subtle grid lines
        for gx in range(20, LEFT_W, 40):
            pyxel.line(gx, MAP_Y, gx, MAP_Y + MAP_H - 1, 1 if bg_col == 0 else 0)
        for gy in range(MAP_Y + 20, MAP_Y + MAP_H, 32):
            pyxel.line(0, gy, LEFT_W - 1, gy, 1 if bg_col == 0 else 0)

        # 0. Weather & time-of-day atmospheric visuals
        self._draw_atmosphere(engine, frame)

        # 1. Power lines & flow pulses
        self._draw_power_lines(engine, font, frame)

        # 2. Empty build slots
        for slot in state.build_slots.values():
            if slot.occupied_by is None:
                is_hov = hovered == ("slot", slot.id)
                scol = 10 if is_hov else 4
                pyxel.rectb(slot.x - 8, slot.y - 6, 16, 12, scol)
                font.draw_center(slot.x, slot.y - 3, "+", scol)

        # 3. Substations
        for sid, sub in state.substations.items():
            is_sel = selected == ("sub", sid)
            is_hov = hovered == ("sub", sid)
            self._draw_substation(sub, font, is_sel, is_hov)

        # 4. Generators (with smoke / solar / dam animations)
        for gid, gen in state.generators.items():
            is_sel = selected == ("gen", gid)
            is_hov = hovered == ("gen", gid)
            self._draw_generator(gen, font, frame, is_sel, is_hov)

        # 5. Loads
        for lid, load in state.loads.items():
            is_sel = selected == ("load", lid)
            is_hov = hovered == ("load", lid)
            self._draw_load(load, font, is_sel, is_hov)

        # 5.5 Upcoming ADD_LOAD city expansion blinking preview
        self._draw_upcoming_load_previews(engine, font, frame)

        # 6. Hover tooltip (clamped inside map rect)
        if hovered is not None:
            self._draw_tooltip(engine, font, hovered)

        # 7. Blinking red border alert on frequency violation or pause badge
        violating = abs(state.frequency - engine.config.nominal_freq) > state.freq_tolerance
        if violating and (frame // 6) % 2 == 0:
            pyxel.rectb(0, MAP_Y, LEFT_W, MAP_H, 8)
            pyxel.rectb(1, MAP_Y + 1, LEFT_W - 2, MAP_H - 2, 8)
        else:
            pyxel.rectb(0, MAP_Y, LEFT_W, MAP_H, 5)

        if state.paused:
            pyxel.rect(LEFT_W - 92, MAP_Y + 4, 88, 11, 0)
            pyxel.rectb(LEFT_W - 92, MAP_Y + 4, 88, 11, 10)
            font.draw_center(LEFT_W - 48, MAP_Y + 7, "COMMAND MODE", 10)

        pyxel.clip()

    def _bg_color(self, hour: float) -> int:
        h = hour % 24.0
        if 16.5 <= h <= 20.5:
            return 2  # Evening dark purple
        if 6.0 <= h < 16.5:
            return 1  # Day dark navy
        return 0  # Night black

    def _draw_atmosphere(self, engine: SimulationEngine, frame: int) -> None:
        state = engine.state
        h = state.hour % 24.0

        # Subtle sun/moon icon in top-left of map
        if 6.0 <= h <= 18.0:
            sun_col = 10 if state.weather == WeatherType.SUNNY else (6 if state.weather == WeatherType.CLOUDY else 5)
            pyxel.circ(12, MAP_Y + 10, 4, sun_col)
        else:
            pyxel.circ(12, MAP_Y + 10, 3, 7)
            pyxel.circ(14, MAP_Y + 9, 3, self._bg_color(h))

        # Rain streaks or drifting clouds
        if state.weather == WeatherType.RAIN:
            for i in range(18):
                rx = (i * 23 + frame * 2) % LEFT_W
                ry = MAP_Y + ((i * 19 + frame * 4) % MAP_H)
                pyxel.line(rx, ry, rx - 2, ry + 5, 12)
        elif state.weather == WeatherType.CLOUDY:
            for i in range(4):
                cx = (i * 95 + (frame // 3)) % (LEFT_W + 40) - 20
                cy = MAP_Y + 8 + (i % 2) * 10
                pyxel.rect(cx, cy, 26, 4, 5)

    def _draw_upcoming_load_previews(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        frame: int,
    ) -> None:
        blink = (frame // 8) % 2 == 0
        for ev in engine.get_upcoming_events():
            if ev.event_type != EventType.ADD_LOAD:
                continue
            l_raw = ev.params.get("load")
            if not isinstance(l_raw, dict):
                continue
            lx, ly = int(l_raw["x"]), int(l_raw["y"])
            mw = float(l_raw["base_mw"])
            rem = max(0, int(round(ev.trigger_sec - engine.state.elapsed_sec)))
            col = 10 if blink else 9
            pyxel.rectb(lx - 13, ly - 11, 26, 22, col)
            font.draw_center(lx, ly - 7, f"+{mw:.0f}M", col)
            font.draw_center(lx, ly + 2, f"{rem}s", 7)

    def _node_pos(self, engine: SimulationEngine, obj_id: str) -> Optional[tuple[int, int]]:
        state = engine.state
        if obj_id in state.generators:
            g = state.generators[obj_id]
            return (g.x, g.y)
        if obj_id in state.loads:
            ld = state.loads[obj_id]
            return (ld.x, ld.y)
        if obj_id in state.substations:
            s = state.substations[obj_id]
            return (s.x, s.y)
        return None

    def _draw_power_lines(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        frame: int,
    ) -> None:
        state = engine.state
        for line in state.power_lines.values():
            p0 = self._node_pos(engine, line.from_id)
            p1 = self._node_pos(engine, line.to_id)
            if p0 is None or p1 is None:
                continue

            if not line.is_connected or line.status in (
                LineStatus.DISCONNECTED,
                LineStatus.TRIPPED,
            ):
                col = 8 if (line.status == LineStatus.TRIPPED and (frame // 10) % 2 == 0) else 5
                pyxel.line(p0[0], p0[1], p1[0], p1[1], col)
                if line.kind == "tie":
                    mx = (p0[0] + p1[0]) // 2
                    my = (p0[1] + p1[1]) // 2
                    pyxel.rect(mx - 22, my - 5, 44, 10, 0)
                    pyxel.rectb(mx - 22, my - 5, 44, 10, 8)
                    font.draw_center(mx, my - 3, f"TRIP {line.trip_remaining:.0f}s", 8)
                continue

            if line.status == LineStatus.OVERLOAD:
                col = 8 if (frame // 4) % 2 == 0 else 9
            elif line.status == LineStatus.WARNING:
                col = 9
            else:
                col = 3 if line.kind == "gen" else (13 if line.kind == "tie" else 5)

            pyxel.line(p0[0], p0[1], p1[0], p1[1], col)
            if line.kind == "tie":
                pyxel.line(p0[0], p0[1] + 1, p1[0], p1[1] + 1, col)

            # Animated flow pulses (monotonically integrated phase prevents reverse-flow illusion)
            flow = line.flow_mw
            if abs(flow) > 0.5:
                sx, sy = p0 if flow > 0 else p1
                ex, ey = p1 if flow > 0 else p0
                dist = math.hypot(ex - sx, ey - sy)
                if dist > 4.0:
                    phase = self._line_phases.get(line.id, 0.0)
                    pulse_col = (
                        8
                        if line.status == LineStatus.OVERLOAD
                        else (10 if line.status == LineStatus.WARNING else (11 if line.kind == "gen" else 14))
                    )
                    for i in range(3):
                        t = (phase + i / 3.0) % 1.0
                        px = int(sx + (ex - sx) * t)
                        py = int(sy + (ey - sy) * t)
                        pyxel.rect(px - 1, py - 1, 2, 2, pulse_col)

            # Tie-line midpoint capacity & flow badge
            if line.kind == "tie":
                mx = (p0[0] + p1[0]) // 2
                my = (p0[1] + p1[1]) // 2 - 11
                eff_cap = line.capacity_mw * (
                    1.3 if "cooling" in {u.value for u in state.upgrades} else 1.0
                )
                bcol = 8 if line.status == LineStatus.OVERLOAD else (9 if line.status == LineStatus.WARNING else 13)
                pyxel.rect(mx - 24, my - 4, 48, 10, 0)
                pyxel.rectb(mx - 24, my - 4, 48, 10, bcol)
                font.draw_center(mx, my - 2, f"{abs(flow):.0f}/{eff_cap:.0f}M", bcol)

    def _draw_substation(
        self,
        sub: Substation,
        font: FontRenderer,
        is_sel: bool,
        is_hov: bool,
    ) -> None:
        x, y = sub.x, sub.y
        pyxel.rect(x - 11, y - 9, 22, 18, 1)
        border = 7 if is_sel else (15 if is_hov else 13)
        pyxel.rectb(x - 11, y - 9, 22, 18, border)
        font.draw_center(x, y - 3, "SUB", 7)

    def _draw_generator(
        self,
        gen: Generator,
        font: FontRenderer,
        frame: int,
        is_sel: bool,
        is_hov: bool,
    ) -> None:
        x, y = gen.x, gen.y
        color_map = {
            GeneratorType.THERMAL: 9,
            GeneratorType.ADVANCED_THERMAL: 8,
            GeneratorType.HYDRO: 12,
            GeneratorType.SOLAR: 10,
            GeneratorType.PUMPED_HYDRO: 12,
        }
        tag_map = {
            GeneratorType.THERMAL: "THM",
            GeneratorType.ADVANCED_THERMAL: "ADV",
            GeneratorType.HYDRO: "HYD",
            GeneratorType.SOLAR: "SOL",
            GeneratorType.PUMPED_HYDRO: "PMP",
        }

        accent = color_map[gen.gen_type]
        if gen.gen_type == GeneratorType.SOLAR and gen.current_mw < 0.5:
            accent = 5
        bg = 4 if gen.is_under_construction else (0 if not gen.is_connected else 1)
        pyxel.rect(x - 12, y - 10, 24, 20, bg)

        border = 7 if is_sel else (15 if is_hov else (8 if gen.is_faulted else (5 if not gen.is_connected else accent)))
        pyxel.rectb(x - 12, y - 10, 24, 20, border)

        # Thermal / Advanced Thermal animated smoke puffs when generating
        if (
            gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL)
            and gen.is_operational
            and gen.current_mw > 5.0
        ):
            puffs = 3 if gen.current_mw >= gen.max_mw * 0.6 else 2
            for i in range(puffs):
                t = ((frame + i * 11) % 30) / 30.0
                sx = x + 6 + int(math.sin(t * 6.28 + i) * 2.0)
                sy = y - 11 - int(t * 10.0)
                scol = 6 if t < 0.5 else 5
                pyxel.rect(sx, sy, 2, 2, scol)

        # Type tag & live output
        font.draw_center(x, y - 8, tag_map[gen.gen_type], accent if gen.is_connected else 5)
        if gen.is_under_construction:
            font.draw_center(x, y + 1, f"{gen.construction_remaining:.0f}s", 10)
        elif gen.is_faulted:
            font.draw_center(x, y + 1, "ERR", 8)
        elif gen.gen_type == GeneratorType.PUMPED_HYDRO and gen.pumped_mode == PumpedHydroMode.PUMP:
            font.draw_center(x, y + 1, f"-{gen.pump_mw:.0f}", 14)
        else:
            font.draw_center(x, y + 1, f"{gen.current_mw:.0f}", 11 if gen.is_connected else 5)

        # Cooldown mini-bar
        if gen.cooldown_remaining > 0.0:
            cw = max(1, int(22 * min(1.0, gen.cooldown_remaining / 2.5)))
            pyxel.rect(x - 11, y + 8, cw, 2, 12)

        # Pumped hydro water level bar on left edge with charge/discharge indicator
        if gen.gen_type == GeneratorType.PUMPED_HYDRO:
            h_fill = int(16 * gen.energy_ratio)
            pyxel.rect(x - 15, y - 8, 2, 16, 5)
            bar_col = (
                11
                if gen.pumped_mode == PumpedHydroMode.GEN and (frame // 6) % 2 == 0
                else (14 if gen.pumped_mode == PumpedHydroMode.PUMP and (frame // 6) % 2 == 0 else 12)
            )
            if h_fill > 0:
                pyxel.rect(x - 15, y + 8 - h_fill, 2, h_fill, bar_col)

    def _draw_load(
        self,
        load: Load,
        font: FontRenderer,
        is_sel: bool,
        is_hov: bool,
    ) -> None:
        x, y = load.x, load.y
        bg = 1 if load.is_connected else 0
        pyxel.rect(x - 12, y - 10, 24, 20, bg)
        border = 7 if is_sel else (15 if is_hov else (14 if load.is_connected else 5))
        pyxel.rectb(x - 12, y - 10, 24, 20, border)
        font.draw_center(x, y - 8, "CTY", 14 if load.is_connected else 5)
        font.draw_center(x, y + 1, f"{load.current_mw:.0f}", 7 if load.is_connected else 5)

    def _draw_tooltip(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        hovered: tuple[str, str],
    ) -> None:
        kind, obj_id = hovered
        state = engine.state
        lines: list[str] = []
        anchor_x, anchor_y = 0, 0

        if kind == "gen" and obj_id in state.generators:
            g = state.generators[obj_id]
            anchor_x, anchor_y = g.x, g.y
            lines.append(g.name)
            if g.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
                lines.append(f"OUT:{g.current_mw:.1f} TGT:{g.target_mw:.0f}MW")
            elif g.gen_type == GeneratorType.PUMPED_HYDRO:
                lines.append(f"{g.pumped_mode.value} DAM:{g.energy_ratio*100:.0f}%")
            else:
                lines.append(f"OUT:{g.current_mw:.1f}/{g.max_mw:.0f}MW")
        elif kind == "load" and obj_id in state.loads:
            ld = state.loads[obj_id]
            anchor_x, anchor_y = ld.x, ld.y
            lines.append(ld.name)
            lines.append(f"LOAD:{ld.current_mw:.1f}MW {'ON' if ld.is_connected else 'OFF'}")
        elif kind == "sub" and obj_id in state.substations:
            sub = state.substations[obj_id]
            anchor_x, anchor_y = sub.x, sub.y
            lines.append(sub.name)
            lines.append("CLICK: BREAKER PANEL")
        elif kind == "slot" and obj_id in state.build_slots:
            slot = state.build_slots[obj_id]
            anchor_x, anchor_y = slot.x, slot.y
            lines.append(f"SLOT {slot.id}")
            lines.append("CLICK: BUILD PLANT")

        if not lines:
            return

        tw = max(font.text_width(s) for s in lines) + 8
        th = len(lines) * 9 + 4
        tx = max(4, min(LEFT_W - tw - 4, anchor_x + 14))
        ty = max(MAP_Y + 4, min(MAP_Y + MAP_H - th - 4, anchor_y - th // 2))

        pyxel.rect(tx, ty, tw, th, 0)
        pyxel.rectb(tx, ty, tw, th, 7)
        for i, s in enumerate(lines):
            font.draw(tx + 4, ty + 3 + i * 9, s, 7 if i == 0 else 15)
