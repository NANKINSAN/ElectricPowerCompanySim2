"""Bottom control panel (x=0..340, y=210..270) and action buttons (x=340..480, y=210..270)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pyxel

from core.engine import SimulationEngine
from core.models import Generator, GeneratorType, PumpedHydroMode
from ui.font import FontRenderer
from ui.hud_view import LEFT_W, PANEL_H, PANEL_Y, RIGHT_W, RIGHT_X


@dataclass
class RectButton:
    id: str
    x: int
    y: int
    w: int
    h: int
    label: str
    bg: int = 1
    border: int = 6
    text_col: int = 7
    enabled: bool = True

    def contains(self, mx: int, my: int) -> bool:
        return self.x <= mx < self.x + self.w and self.y <= my < self.y + self.h


class PanelView:
    """Renders bottom control panel & action buttons, and computes clickable regions."""

    SLIDER_X = 10
    SLIDER_Y = PANEL_Y + 19
    SLIDER_W = 166
    SLIDER_H = 12

    PUMP_SLIDER_X = 128
    PUMP_SLIDER_Y = PANEL_Y + 17
    PUMP_SLIDER_W = 134
    PUMP_SLIDER_H = 12

    def __init__(self) -> None:
        self.buttons: list[RectButton] = []

    def build_buttons(
        self,
        engine: SimulationEngine,
        selected: Optional[tuple[str, str]],
        draft_target_mw: float,
        draft_gf: bool,
        draft_pumped_mode: PumpedHydroMode,
        muted: bool,
    ) -> list[RectButton]:
        state = engine.state
        btns: list[RectButton] = []

        # Right-side action buttons (x=340..480, y=210..270) - 2x3 compact grid
        btns.append(
            RectButton(
                id="act_breaker",
                x=RIGHT_X + 5,
                y=PANEL_Y + 4,
                w=63,
                h=15,
                label="BREAKER",
                bg=1,
                border=13,
                text_col=7,
            )
        )
        btns.append(
            RectButton(
                id="act_build",
                x=RIGHT_X + 72,
                y=PANEL_Y + 4,
                w=63,
                h=15,
                label="BUILD",
                bg=1,
                border=10,
                text_col=10,
            )
        )
        btns.append(
            RectButton(
                id="act_upgrade",
                x=RIGHT_X + 5,
                y=PANEL_Y + 22,
                w=63,
                h=15,
                label="UPGRADE",
                bg=1,
                border=12,
                text_col=12,
            )
        )

        # Emergency help button (active / cooldown / available / disabled)
        eh = engine.config.emergency_help
        if not state.enable_emergency_help:
            h_lbl, h_bg, h_bdr, h_col, h_en = "HELP --", 0, 5, 5, False
        elif state.emergency_help_remaining > 0.0:
            h_lbl = f"+50 {state.emergency_help_remaining:.0f}s"
            h_bg, h_bdr, h_col, h_en = 3, 11, 7, False
        elif state.emergency_help_cooldown > 0.0:
            h_lbl = f"CD {state.emergency_help_cooldown:.0f}s"
            h_bg, h_bdr, h_col, h_en = 5, 5, 6, False
        else:
            can_pay = state.money >= eh.cost
            h_lbl = "HELP+50"
            h_bg, h_bdr, h_col, h_en = (9 if can_pay else 1), (10 if can_pay else 5), (0 if can_pay else 5), can_pay

        btns.append(
            RectButton(
                id="act_help",
                x=RIGHT_X + 72,
                y=PANEL_Y + 22,
                w=63,
                h=15,
                label=h_lbl,
                bg=h_bg,
                border=h_bdr,
                text_col=h_col,
                enabled=h_en,
            )
        )
        btns.append(
            RectButton(
                id="act_pause",
                x=RIGHT_X + 5,
                y=PANEL_Y + 40,
                w=63,
                h=15,
                label="RESUME" if state.paused else "PAUSE",
                bg=9 if state.paused else 3,
                border=10 if state.paused else 11,
                text_col=0 if state.paused else 7,
            )
        )
        btns.append(
            RectButton(
                id="act_retry",
                x=RIGHT_X + 72,
                y=PANEL_Y + 40,
                w=63,
                h=15,
                label="RETRY",
                bg=1,
                border=6,
                text_col=7,
            )
        )

        if selected is None:
            self.buttons = btns
            return btns

        kind, obj_id = selected
        if kind == "gen" and obj_id in state.generators:
            gen = state.generators[obj_id]
            can_cmd = (
                not gen.is_under_construction
                and not gen.is_faulted
                and gen.cooldown_remaining <= 0.0
            )
            if gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
                if gen.gen_type == GeneratorType.ADVANCED_THERMAL:
                    btns.append(
                        RectButton(
                            id="cmd_gf",
                            x=252,
                            y=PANEL_Y + 17,
                            w=80,
                            h=15,
                            label="GF: ON" if draft_gf else "GF: OFF",
                            bg=3 if draft_gf else 1,
                            border=11 if draft_gf else 5,
                            text_col=7,
                        )
                    )
                btns.extend(
                    [
                        RectButton("cmd_m10", 10, PANEL_Y + 38, 30, 16, "-10", 1, 6, 7),
                        RectButton("cmd_m5", 44, PANEL_Y + 38, 28, 16, "-5", 1, 6, 7),
                        RectButton("cmd_p5", 76, PANEL_Y + 38, 28, 16, "+5", 1, 6, 7),
                        RectButton("cmd_p10", 108, PANEL_Y + 38, 30, 16, "+10", 1, 6, 7),
                        RectButton(
                            "cmd_send",
                            154,
                            PANEL_Y + 38,
                            104,
                            16,
                            "SEND [ENTER]",
                            bg=3 if can_cmd else 5,
                            border=11 if can_cmd else 5,
                            text_col=7 if can_cmd else 6,
                            enabled=can_cmd,
                        ),
                        RectButton(
                            "cmd_cancel",
                            264,
                            PANEL_Y + 38,
                            68,
                            16,
                            "CANCEL",
                            bg=1,
                            border=8,
                            text_col=8,
                        ),
                    ]
                )
            elif gen.gen_type == GeneratorType.PUMPED_HYDRO:
                mode_specs = [
                    (PumpedHydroMode.STOP, 10, 34),
                    (PumpedHydroMode.GEN, 47, 34),
                    (PumpedHydroMode.PUMP, 84, 38),
                ]
                for mode, bx, bw in mode_specs:
                    is_active = draft_pumped_mode == mode
                    btns.append(
                        RectButton(
                            id=f"cmd_mode_{mode.value}",
                            x=bx,
                            y=PANEL_Y + 16,
                            w=bw,
                            h=14,
                            label=mode.value,
                            bg=12 if is_active else 1,
                            border=7 if is_active else 6,
                            text_col=0 if is_active else 7,
                        )
                    )
                if draft_pumped_mode in (PumpedHydroMode.GEN, PumpedHydroMode.PUMP):
                    btns.extend(
                        [
                            RectButton("cmd_m10", 10, PANEL_Y + 38, 30, 16, "-10", 1, 6, 7),
                            RectButton("cmd_m5", 44, PANEL_Y + 38, 28, 16, "-5", 1, 6, 7),
                            RectButton("cmd_p5", 76, PANEL_Y + 38, 28, 16, "+5", 1, 6, 7),
                            RectButton("cmd_p10", 108, PANEL_Y + 38, 30, 16, "+10", 1, 6, 7),
                        ]
                    )
                btns.extend(
                    [
                        RectButton(
                            "cmd_send",
                            154,
                            PANEL_Y + 38,
                            104,
                            16,
                            "SEND [ENTER]",
                            bg=3 if can_cmd else 5,
                            border=11 if can_cmd else 5,
                            text_col=7 if can_cmd else 6,
                            enabled=can_cmd,
                        ),
                        RectButton(
                            "cmd_cancel",
                            264,
                            PANEL_Y + 38,
                            68,
                            16,
                            "CANCEL",
                            bg=1,
                            border=8,
                            text_col=8,
                        ),
                    ]
                )
            else:
                btns.append(
                    RectButton(
                        "cmd_toggle_conn",
                        10,
                        PANEL_Y + 38,
                        116,
                        16,
                        "CUT LINE" if gen.is_connected else "CONNECT LINE",
                        bg=8 if gen.is_connected else 3,
                        border=7,
                        text_col=7,
                    )
                )
                btns.append(
                    RectButton("cmd_cancel", 264, PANEL_Y + 38, 68, 16, "CLOSE", 1, 6, 7)
                )

        elif kind == "load" and obj_id in state.loads:
            load = state.loads[obj_id]
            btns.append(
                RectButton(
                    "cmd_toggle_conn",
                    10,
                    PANEL_Y + 38,
                    116,
                    16,
                    "CUT LOAD" if load.is_connected else "CONNECT LOAD",
                    bg=8 if load.is_connected else 3,
                    border=7,
                    text_col=7,
                )
            )
            btns.append(
                RectButton("cmd_cancel", 264, PANEL_Y + 38, 68, 16, "CLOSE", 1, 6, 7)
            )
        elif kind == "sub":
            btns.append(
                RectButton("cmd_cancel", 264, PANEL_Y + 38, 68, 16, "CLOSE", 1, 6, 7)
            )

        self.buttons = btns
        return btns

    def slider_mw_from_mouse(
        self,
        mx: int,
        my: int,
        gen: Generator,
        draft_pumped_mode: PumpedHydroMode = PumpedHydroMode.STOP,
    ) -> Optional[float]:
        if gen.gen_type == GeneratorType.PUMPED_HYDRO:
            if draft_pumped_mode == PumpedHydroMode.STOP:
                return None
            sx, sy, sw, sh = (
                self.PUMP_SLIDER_X,
                self.PUMP_SLIDER_Y,
                self.PUMP_SLIDER_W,
                self.PUMP_SLIDER_H,
            )
            lo = 5.0
            hi = (
                gen.max_mw
                if draft_pumped_mode == PumpedHydroMode.GEN
                else gen.pump_max_mw
            )
        else:
            sx, sy, sw, sh = self.SLIDER_X, self.SLIDER_Y, self.SLIDER_W, self.SLIDER_H
            lo, hi = gen.min_mw, gen.max_mw

        if not (sx <= mx <= sx + sw and sy - 2 <= my <= sy + sh + 2):
            return None
        ratio = (mx - sx) / float(sw)
        ratio = max(0.0, min(1.0, ratio))
        raw = lo + ratio * (hi - lo)
        return round(raw)

    def hit_button(self, mx: int, my: int) -> Optional[RectButton]:
        for b in self.buttons:
            if b.enabled and b.contains(mx, my):
                return b
        return None

    def draw(
        self,
        engine: SimulationEngine,
        font: FontRenderer,
        selected: Optional[tuple[str, str]],
        draft_target_mw: float,
        draft_gf: bool,
        draft_pumped_mode: PumpedHydroMode,
        muted: bool,
    ) -> None:
        self.build_buttons(
            engine, selected, draft_target_mw, draft_gf, draft_pumped_mode, muted
        )
        state = engine.state

        # Left control panel
        pyxel.clip(0, PANEL_Y, LEFT_W, PANEL_H)
        pyxel.rect(0, PANEL_Y, LEFT_W, PANEL_H, 1)
        pyxel.rectb(0, PANEL_Y, LEFT_W, PANEL_H, 5)

        if selected is None:
            font.draw(10, PANEL_Y + 8, "COMMAND CONSOLE - SELECT A FACILITY", 13)
            font.draw(10, PANEL_Y + 22, "L-Click Facility : Auto-PAUSE & Adjust Output", 7)
            font.draw(10, PANEL_Y + 34, "L-Click Empty / SPACE : Toggle PAUSE", 6)
            font.draw(10, PANEL_Y + 46, "ENTER : Send Command   |   R-Click / ESC : Cancel", 6)
        else:
            kind, obj_id = selected
            if kind == "gen" and obj_id in state.generators:
                self._draw_gen_details(
                    state.generators[obj_id], font, draft_target_mw, draft_pumped_mode
                )
            elif kind == "load" and obj_id in state.loads:
                ld = state.loads[obj_id]
                font.draw(10, PANEL_Y + 7, f"{ld.name} [LOAD]", 14)
                font.draw(
                    10,
                    PANEL_Y + 20,
                    f"NOW:{ld.current_mw:5.1f}MW  BASE:{ld.base_mw:.0f}MW  STATUS:{'ON' if ld.is_connected else 'OFF'}",
                    7,
                )
            elif kind == "sub" and obj_id in state.substations:
                sub = state.substations[obj_id]
                g_cnt = sum(1 for g in state.generators.values() if g.substation_id == sub.id)
                l_cnt = sum(1 for ld in state.loads.values() if ld.substation_id == sub.id)
                font.draw(10, PANEL_Y + 7, f"{sub.name} [SUBSTATION]", 13)
                font.draw(10, PANEL_Y + 21, f"CONNECTED AREA: {g_cnt} GENS / {l_cnt} LOADS", 7)

        for b in self.buttons:
            if b.x < LEFT_W:
                self._draw_button(b, font)
        pyxel.clip()

        # Right action panel
        pyxel.clip(RIGHT_X, PANEL_Y, RIGHT_W, PANEL_H)
        pyxel.rect(RIGHT_X, PANEL_Y, RIGHT_W, PANEL_H, 1)
        pyxel.rectb(RIGHT_X, PANEL_Y, RIGHT_W, PANEL_H, 5)
        for b in self.buttons:
            if b.x >= RIGHT_X:
                self._draw_button(b, font)
        pyxel.clip()

    def _draw_gen_details(
        self,
        gen: Generator,
        font: FontRenderer,
        draft_target_mw: float,
        draft_pumped_mode: PumpedHydroMode = PumpedHydroMode.STOP,
    ) -> None:
        cd_text = f" CD:{gen.cooldown_remaining:.1f}s" if gen.cooldown_remaining > 0.0 else ""

        if gen.gen_type == GeneratorType.PUMPED_HYDRO:
            now_str = (
                f"-{gen.pump_mw:.0f}MW"
                if gen.pump_mw > 0.0
                else f"+{gen.current_mw:.0f}MW"
            )
            header = f"{gen.name} {now_str}{cd_text}"
            font.draw_clipped(10, PANEL_Y + 5, header, 15, 208)

            # Dam level bar on top right
            bx, by, bw, bh = 222, PANEL_Y + 5, 70, 7
            pyxel.rect(bx, by, bw, bh, 0)
            pyxel.rect(bx + 1, by + 1, int((bw - 2) * gen.energy_ratio), bh - 2, 12)
            pyxel.rectb(bx, by, bw, bh, 6)
            font.draw_right(LEFT_W - 6, PANEL_Y + 5, f"{gen.energy_ratio*100:3.0f}%", 12)

            if draft_pumped_mode in (PumpedHydroMode.GEN, PumpedHydroMode.PUMP):
                sx, sy, sw, sh = (
                    self.PUMP_SLIDER_X,
                    self.PUMP_SLIDER_Y,
                    self.PUMP_SLIDER_W,
                    self.PUMP_SLIDER_H,
                )
                lo = 5.0
                hi = (
                    gen.max_mw
                    if draft_pumped_mode == PumpedHydroMode.GEN
                    else gen.pump_max_mw
                )
                cur_val = (
                    gen.current_mw
                    if draft_pumped_mode == PumpedHydroMode.GEN
                    else gen.pump_mw
                )
                span = max(1.0, hi - lo)
                cur_ratio = max(0.0, min(1.0, (cur_val - lo) / span))
                draft_ratio = max(0.0, min(1.0, (draft_target_mw - lo) / span))
                bar_col = 3 if draft_pumped_mode == PumpedHydroMode.GEN else 2
                pyxel.rect(sx, sy, sw, sh, 0)
                pyxel.rect(sx + 1, sy + 1, int((sw - 2) * cur_ratio), sh - 2, bar_col)
                knob_x = sx + int((sw - 4) * draft_ratio)
                pyxel.rect(knob_x, sy + 1, 4, sh - 2, 10)
                pyxel.rectb(sx, sy, sw, sh, 6)
                sign = "+" if draft_pumped_mode == PumpedHydroMode.GEN else "-"
                tcol = 11 if draft_pumped_mode == PumpedHydroMode.GEN else 14
                font.draw_right(LEFT_W - 6, sy + 3, f"{sign}{draft_target_mw:2.0f}MW", tcol)
            else:
                font.draw(self.PUMP_SLIDER_X + 2, PANEL_Y + 20, "STOPPED (0MW)", 6)
            return

        header = f"{gen.name}  NOW:{gen.current_mw:.1f}MW (MAX {gen.max_mw:.0f}){cd_text}"
        font.draw_clipped(10, PANEL_Y + 6, header, 15, LEFT_W - 20)

        if gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
            # Target slider
            sx, sy, sw, sh = self.SLIDER_X, self.SLIDER_Y, self.SLIDER_W, self.SLIDER_H
            pyxel.rect(sx, sy, sw, sh, 0)
            span = max(1.0, gen.max_mw - gen.min_mw)
            cur_ratio = max(0.0, min(1.0, (gen.current_mw - gen.min_mw) / span))
            draft_ratio = max(0.0, min(1.0, (draft_target_mw - gen.min_mw) / span))
            pyxel.rect(sx + 1, sy + 1, int((sw - 2) * cur_ratio), sh - 2, 3)
            knob_x = sx + int((sw - 4) * draft_ratio)
            pyxel.rect(knob_x, sy + 1, 4, sh - 2, 10)
            pyxel.rectb(sx, sy, sw, sh, 6)
            font.draw(sx + sw + 6, sy + 3, f"TGT:{draft_target_mw:3.0f}MW", 10)

        else:
            status_str = "AUTO GENERATION" if gen.is_connected else "DISCONNECTED"
            font.draw(10, PANEL_Y + 20, f"MODE: {status_str}  (NO TARGET CTRL)", 6)

    def _draw_button(self, b: RectButton, font: FontRenderer) -> None:
        pyxel.rect(b.x, b.y, b.w, b.h, b.bg)
        pyxel.rectb(b.x, b.y, b.w, b.h, b.border)
        ty = b.y + (b.h - font.char_h) // 2
        font.draw_center(b.x + b.w // 2, ty, b.label, b.text_col)
