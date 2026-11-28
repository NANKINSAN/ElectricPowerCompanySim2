"""Main Pyxel application: screen states, Command Mode input handling, and rendering."""

from __future__ import annotations

from typing import Optional

import pyxel

from core.engine import SimulationEngine
from core.loader import load_config, load_stages
from core.models import (
    GameStatus,
    GeneratorType,
    LineStatus,
    PumpedHydroMode,
    StageDefinition,
)
from core.save import load_save, record_campaign_clear, record_endless_run
from ui.font import FontRenderer
from ui.hud_view import MSG_BAR_H, MSG_BAR_Y, SCREEN_H, SCREEN_W, HudView
from ui.map_view import MapView
from ui.modal_view import ModalController
from ui.panel_view import PanelView
from ui.sound import SoundController


class PowerGridApp:
    """Top-level Pyxel app managing TITLE, STAGE/ENDLESS SELECT, PLAYING, and RESULT."""

    SCREEN_TITLE = "TITLE"
    SCREEN_STAGE_SELECT = "STAGE_SELECT"
    SCREEN_ENDLESS_SELECT = "ENDLESS_SELECT"
    SCREEN_PLAYING = "PLAYING"
    SCREEN_CLEAR = "STAGE_CLEAR"
    SCREEN_GAMEOVER = "GAME_OVER"

    DIFFICULTY_ORDER = ("easy", "normal", "hard")

    def __init__(self, init_pyxel: bool = True) -> None:
        if init_pyxel:
            pyxel.init(SCREEN_W, SCREEN_H, title="Power Grid Simulator v2.0", fps=30)
            pyxel.mouse(True)

        self.font = FontRenderer()
        self.sound = SoundController()
        self.hud_view = HudView()
        self.map_view = MapView()
        self.panel_view = PanelView()
        self.modals = ModalController()

        self.config = load_config()
        self.stages: list[StageDefinition] = sorted(
            load_stages().values(), key=lambda s: s.number
        )
        self.save_cache = load_save()

        self.title_cursor: int = 0  # 0=Campaign, 1=Endless
        self.selected_stage_idx: int = 0
        self.selected_diff_idx: int = 1  # default normal
        self.current_mode: str = "campaign"  # "campaign" or "endless"
        self.current_difficulty: str = "normal"
        self.is_new_record: bool = False

        self.screen: str = self.SCREEN_TITLE
        self.engine: Optional[SimulationEngine] = None

        # Command mode selection & draft values
        self.selected: Optional[tuple[str, str]] = None
        self.hovered: Optional[tuple[str, str]] = None
        self.draft_target_mw: float = 0.0
        self.draft_gf: bool = False
        self.draft_pumped_mode: PumpedHydroMode = PumpedHydroMode.STOP
        self.dragging_slider: bool = False

        self.frame: int = 0
        self.toast_msg: str = ""
        self.toast_timer: int = 0

    def run(self) -> None:
        pyxel.run(self.update, self.draw)

    # ------------------------------------------------------------------
    # State Transitions
    # ------------------------------------------------------------------
    def start_stage(self, stage_idx: int) -> None:
        self.current_mode = "campaign"
        self.selected_stage_idx = max(0, min(len(self.stages) - 1, stage_idx))
        stage = self.stages[self.selected_stage_idx]
        self.engine = SimulationEngine.from_stage_id(stage.id)
        self.map_view.reset_phases()
        self.modals.close()
        self.screen = self.SCREEN_PLAYING
        self.selected = None
        self.hovered = None
        self.dragging_slider = False
        self.is_new_record = False
        self._set_toast(f"START: {stage.title}", 90)

    def start_endless(self, difficulty_id: str) -> None:
        self.current_mode = "endless"
        self.current_difficulty = difficulty_id
        self.engine = SimulationEngine.from_endless(difficulty_id)
        self.map_view.reset_phases()
        self.modals.close()
        self.screen = self.SCREEN_PLAYING
        self.selected = None
        self.hovered = None
        self.dragging_slider = False
        self.is_new_record = False
        self._set_toast(f"ENDLESS ({difficulty_id.upper()}) START!", 90)

    def retry_current(self) -> None:
        if self.current_mode == "endless":
            self.start_endless(self.current_difficulty)
        else:
            self.start_stage(self.selected_stage_idx)

    def _set_toast(self, msg: str, frames: int = 75) -> None:
        self.toast_msg = msg
        self.toast_timer = frames

    def _target_bounds(self, gen) -> Optional[tuple[float, float]]:
        if gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
            return (gen.min_mw, gen.max_mw)
        if gen.gen_type == GeneratorType.PUMPED_HYDRO:
            if self.draft_pumped_mode == PumpedHydroMode.GEN:
                return (5.0, gen.max_mw)
            if self.draft_pumped_mode == PumpedHydroMode.PUMP:
                return (5.0, gen.pump_max_mw)
        return None

    def _select_object(self, target: tuple[str, str]) -> None:
        assert self.engine is not None
        self.selected = target
        self.engine.set_paused(True)
        kind, obj_id = target
        if kind == "gen" and obj_id in self.engine.state.generators:
            g = self.engine.state.generators[obj_id]
            self.draft_gf = g.gf_enabled
            self.draft_pumped_mode = g.pumped_mode
            if g.gen_type == GeneratorType.PUMPED_HYDRO:
                if g.pumped_mode == PumpedHydroMode.GEN:
                    self.draft_target_mw = g.target_mw if g.target_mw > 0.0 else g.max_mw
                elif g.pumped_mode == PumpedHydroMode.PUMP:
                    self.draft_target_mw = (
                        g.target_mw if g.target_mw > 0.0 else g.pump_max_mw
                    )
                else:
                    self.draft_target_mw = 0.0
            else:
                self.draft_target_mw = g.target_mw
        self.sound.play_select()

    def _cancel_selection(self, resume: bool = True) -> None:
        if self.selected is not None:
            self.selected = None
            self.dragging_slider = False
            self.sound.play_cancel()
        if resume and self.engine is not None:
            self.engine.set_paused(False)

    def _send_command(self) -> None:
        if self.engine is None or self.selected is None:
            return
        kind, obj_id = self.selected
        if kind != "gen" or obj_id not in self.engine.state.generators:
            self._cancel_selection(resume=True)
            return

        gen = self.engine.state.generators[obj_id]
        if gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
            ok, msg = self.engine.set_generator_target(
                gen.id,
                self.draft_target_mw,
                gf_enabled=self.draft_gf
                if gen.gen_type == GeneratorType.ADVANCED_THERMAL
                else None,
            )
        elif gen.gen_type == GeneratorType.PUMPED_HYDRO:
            ok, msg = self.engine.set_pumped_hydro_mode(
                gen.id,
                self.draft_pumped_mode,
                target_mw=(
                    self.draft_target_mw
                    if self.draft_pumped_mode != PumpedHydroMode.STOP
                    else 0.0
                ),
            )
        else:
            self._cancel_selection(resume=True)
            return

        if ok:
            self.sound.play_send()
            self.selected = None
            self.dragging_slider = False
            self.engine.set_paused(False)
            self._set_toast(msg, 60)
        else:
            self.sound.play_error()
            self._set_toast(msg, 75)

    # ------------------------------------------------------------------
    # Update Loop
    # ------------------------------------------------------------------
    def update(self) -> None:
        self.frame += 1
        if self.toast_timer > 0:
            self.toast_timer -= 1
            if self.toast_timer == 0:
                self.toast_msg = ""

        if pyxel.btnp(pyxel.KEY_M):
            self.sound.toggle_mute()

        if self.screen == self.SCREEN_TITLE:
            self._update_title()
        elif self.screen == self.SCREEN_STAGE_SELECT:
            self._update_stage_select()
        elif self.screen == self.SCREEN_ENDLESS_SELECT:
            self._update_endless_select()
        elif self.screen == self.SCREEN_PLAYING:
            self._update_playing()
        elif self.screen in (self.SCREEN_GAMEOVER, self.SCREEN_CLEAR):
            self._update_end_screen()

    def _update_title(self) -> None:
        if pyxel.btnp(pyxel.KEY_UP) or pyxel.btnp(pyxel.KEY_DOWN):
            self.title_cursor = 1 - self.title_cursor
            self.sound.play_click()

        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            mx, my = pyxel.mouse_x, pyxel.mouse_y
            if 120 <= mx <= 360 and 116 <= my <= 152:
                self.title_cursor = 0
                self.save_cache = load_save()
                self.screen = self.SCREEN_STAGE_SELECT
                self.sound.play_select()
                return
            if 120 <= mx <= 360 and 164 <= my <= 200:
                self.title_cursor = 1
                self.save_cache = load_save()
                self.screen = self.SCREEN_ENDLESS_SELECT
                self.sound.play_select()
                return

        if pyxel.btnp(pyxel.KEY_RETURN) or pyxel.btnp(pyxel.KEY_SPACE):
            self.save_cache = load_save()
            self.sound.play_select()
            self.screen = (
                self.SCREEN_STAGE_SELECT
                if self.title_cursor == 0
                else self.SCREEN_ENDLESS_SELECT
            )

    def _update_stage_select(self) -> None:
        if pyxel.btnp(pyxel.KEY_ESCAPE):
            self.sound.play_cancel()
            self.screen = self.SCREEN_TITLE
            return
        if pyxel.btnp(pyxel.KEY_UP):
            self.selected_stage_idx = (self.selected_stage_idx - 1) % len(self.stages)
            self.sound.play_click()
        elif pyxel.btnp(pyxel.KEY_DOWN):
            self.selected_stage_idx = (self.selected_stage_idx + 1) % len(self.stages)
            self.sound.play_click()

        for i in range(min(5, len(self.stages))):
            if pyxel.btnp(pyxel.KEY_1 + i):
                self.selected_stage_idx = i
                self.sound.play_click()

        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            mx, my = pyxel.mouse_x, pyxel.mouse_y
            for i in range(len(self.stages)):
                ry = 52 + i * 33
                if 48 <= mx <= 432 and ry <= my <= ry + 28:
                    self.selected_stage_idx = i
                    self.sound.play_select()
                    self.start_stage(i)
                    return
            if 28 <= mx <= 108 and 230 <= my <= 252:
                self.sound.play_cancel()
                self.screen = self.SCREEN_TITLE
                return
            if 352 <= mx <= 452 and 230 <= my <= 252:
                self.sound.play_select()
                self.start_stage(self.selected_stage_idx)
                return

        if pyxel.btnp(pyxel.KEY_RETURN) or pyxel.btnp(pyxel.KEY_SPACE):
            self.sound.play_select()
            self.start_stage(self.selected_stage_idx)

    def _update_endless_select(self) -> None:
        if pyxel.btnp(pyxel.KEY_ESCAPE):
            self.sound.play_cancel()
            self.screen = self.SCREEN_TITLE
            return
        if pyxel.btnp(pyxel.KEY_UP):
            self.selected_diff_idx = (self.selected_diff_idx - 1) % len(self.DIFFICULTY_ORDER)
            self.sound.play_click()
        elif pyxel.btnp(pyxel.KEY_DOWN):
            self.selected_diff_idx = (self.selected_diff_idx + 1) % len(self.DIFFICULTY_ORDER)
            self.sound.play_click()

        for i in range(len(self.DIFFICULTY_ORDER)):
            if pyxel.btnp(pyxel.KEY_1 + i):
                self.selected_diff_idx = i
                self.sound.play_click()

        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            mx, my = pyxel.mouse_x, pyxel.mouse_y
            for i, diff_id in enumerate(self.DIFFICULTY_ORDER):
                ry = 76 + i * 44
                if 68 <= mx <= 412 and ry <= my <= ry + 36:
                    self.selected_diff_idx = i
                    self.sound.play_select()
                    self.start_endless(diff_id)
                    return
            if 28 <= mx <= 108 and 230 <= my <= 252:
                self.sound.play_cancel()
                self.screen = self.SCREEN_TITLE
                return
            if 352 <= mx <= 452 and 230 <= my <= 252:
                self.sound.play_select()
                self.start_endless(self.DIFFICULTY_ORDER[self.selected_diff_idx])
                return

        if pyxel.btnp(pyxel.KEY_RETURN) or pyxel.btnp(pyxel.KEY_SPACE):
            self.sound.play_select()
            self.start_endless(self.DIFFICULTY_ORDER[self.selected_diff_idx])

    def _update_playing(self) -> None:
        assert self.engine is not None
        state = self.engine.state

        # While any modal is open, simulation time is frozen
        if self.modals.is_open:
            toast = self.modals.update(self.engine, self.sound)
            if toast:
                self._set_toast(toast, 75)
            return

        mx, my = pyxel.mouse_x, pyxel.mouse_y

        # Update hover target
        self.hovered = self.map_view.hit_test(mx, my, self.engine)

        # Modal hotkeys
        if pyxel.btnp(pyxel.KEY_B):
            self.modals.open_breaker(self.engine)
            self.sound.play_select()
            return
        if pyxel.btnp(pyxel.KEY_N):
            self.modals.open_build(self.engine)
            self.sound.play_select()
            return
        if pyxel.btnp(pyxel.KEY_U):
            self.modals.open_upgrade()
            self.sound.play_select()
            return
        if pyxel.btnp(pyxel.KEY_L):
            self.modals.open_log(self.engine)
            self.sound.play_select()
            return
        if pyxel.btnp(pyxel.KEY_H):
            ok, msg = self.engine.activate_emergency_help()
            (self.sound.play_send if ok else self.sound.play_error)()
            self._set_toast(msg, 75)
            return

        # Keyboard shortcuts
        if pyxel.btnp(pyxel.KEY_SPACE):
            paused = self.engine.toggle_pause()
            if not paused:
                self.selected = None
            self.sound.play_click()

        if pyxel.btnp(pyxel.KEY_ESCAPE) or pyxel.btnp(pyxel.MOUSE_BUTTON_RIGHT):
            if self.selected is not None or state.paused:
                self._cancel_selection(resume=True)

        if pyxel.btnp(pyxel.KEY_RETURN):
            if self.selected is not None:
                self._send_command()

        if pyxel.btnp(pyxel.KEY_R):
            self.retry_current()
            return

        # Arrow adjustment for selected thermal or pumped hydro generator
        if self.selected is not None and self.selected[0] == "gen":
            gen = state.generators.get(self.selected[1])
            if gen:
                bounds = self._target_bounds(gen)
                if bounds is not None:
                    lo, hi = bounds
                    if pyxel.btnp(pyxel.KEY_LEFT):
                        self.draft_target_mw = max(lo, self.draft_target_mw - 5.0)
                        self.sound.play_click()
                    elif pyxel.btnp(pyxel.KEY_RIGHT):
                        self.draft_target_mw = min(hi, self.draft_target_mw + 5.0)
                        self.sound.play_click()

        # Slider dragging
        if self.dragging_slider:
            if pyxel.btn(pyxel.MOUSE_BUTTON_LEFT) and self.selected and self.selected[0] == "gen":
                gen = state.generators.get(self.selected[1])
                if gen:
                    val = self.panel_view.slider_mw_from_mouse(
                        mx, my, gen, self.draft_pumped_mode
                    )
                    if val is not None:
                        self.draft_target_mw = val
            else:
                self.dragging_slider = False

        # Left click handling
        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            self._handle_playing_click(mx, my)

        # Step simulation & advance monotonic flow pulse phases
        prev_status = state.status
        prev_log_count = len(state.logs)
        self.engine.step(1.0 / 30.0)
        self.map_view.update(self.engine)

        # Trigger SE for newly logged events / line trips
        if len(state.logs) > prev_log_count:
            for entry in state.logs[prev_log_count:]:
                if entry.level == "ALERT":
                    self.sound.play_breaker()
                    break
                if entry.level in ("EVENT", "WARN"):
                    self.sound.play_event()
                    break

        if state.status == GameStatus.GAME_OVER and prev_status != GameStatus.GAME_OVER:
            self.screen = self.SCREEN_GAMEOVER
            self.selected = None
            if state.is_endless:
                res = self.engine.evaluate_result()
                self.is_new_record = record_endless_run(
                    self.current_difficulty,
                    state.day,
                    state.total_revenue_int,
                    res.rank,
                )
                self.save_cache = load_save()
            self.sound.play_gameover()
            return
        if state.status == GameStatus.STAGE_CLEAR and prev_status != GameStatus.STAGE_CLEAR:
            self.screen = self.SCREEN_CLEAR
            self.selected = None
            res = self.engine.evaluate_result()
            self.is_new_record = record_campaign_clear(
                state.stage_id,
                res.rank,
                res.total_score,
                res.total_revenue,
            )
            self.save_cache = load_save()
            self.sound.play_clear()
            return

        # Warning alarms when running
        if not state.paused:
            violating = abs(state.frequency - self.engine.config.nominal_freq) > state.freq_tolerance
            overloaded = any(
                ln.status == LineStatus.OVERLOAD for ln in state.power_lines.values()
            )
            self.sound.update_alarm(violating, overloaded)

    def _handle_playing_click(self, mx: int, my: int) -> None:
        assert self.engine is not None
        state = self.engine.state

        # 0. Clicking the 1-line message bar opens History Log modal
        if MSG_BAR_Y <= my < MSG_BAR_Y + MSG_BAR_H:
            self.modals.open_log(self.engine)
            self.sound.play_select()
            return

        # 1. Check bottom panel buttons
        self.panel_view.build_buttons(
            self.engine,
            self.selected,
            self.draft_target_mw,
            self.draft_gf,
            self.draft_pumped_mode,
            self.sound.muted,
        )
        btn = self.panel_view.hit_button(mx, my)
        if btn is not None:
            self._handle_panel_button(btn.id)
            return

        # 2. Check slider click
        if self.selected is not None and self.selected[0] == "gen":
            gen = state.generators.get(self.selected[1])
            if gen and self._target_bounds(gen) is not None:
                val = self.panel_view.slider_mw_from_mouse(
                    mx, my, gen, self.draft_pumped_mode
                )
                if val is not None:
                    self.draft_target_mw = val
                    self.dragging_slider = True
                    self.sound.play_click()
                    return

        # 3. Check map area click (sub->breaker, slot->build, gen/load->select, empty->pause)
        if self.map_view.is_in_map(mx, my):
            hit = self.map_view.hit_test(mx, my, self.engine)
            if hit is not None:
                kind, obj_id = hit
                if kind == "sub":
                    self.modals.open_breaker(self.engine)
                    self.sound.play_select()
                elif kind == "slot":
                    self.modals.open_build(self.engine, slot_id=obj_id)
                    self.sound.play_select()
                else:
                    self._select_object(hit)
            else:
                paused = self.engine.toggle_pause()
                if not paused:
                    self.selected = None
                self.sound.play_click()

    def _handle_panel_button(self, btn_id: str) -> None:
        assert self.engine is not None
        state = self.engine.state

        if btn_id == "act_breaker":
            self.modals.open_breaker(self.engine)
            self.sound.play_select()
        elif btn_id == "act_build":
            self.modals.open_build(self.engine)
            self.sound.play_select()
        elif btn_id == "act_upgrade":
            self.modals.open_upgrade()
            self.sound.play_select()
        elif btn_id == "act_help":
            ok, msg = self.engine.activate_emergency_help()
            (self.sound.play_send if ok else self.sound.play_error)()
            self._set_toast(msg, 75)
        elif btn_id == "act_pause":
            paused = self.engine.toggle_pause()
            if not paused:
                self.selected = None
            self.sound.play_click()
        elif btn_id == "act_mute":
            self.sound.toggle_mute()
        elif btn_id == "act_retry":
            self.sound.play_click()
            self.retry_current()
        elif btn_id == "act_title":
            self.sound.play_click()
            self.screen = self.SCREEN_TITLE
            self.engine = None
            self.selected = None
        elif btn_id == "cmd_cancel":
            self._cancel_selection(resume=True)
        elif btn_id == "cmd_send":
            self._send_command()
        elif btn_id == "cmd_gf":
            self.draft_gf = not self.draft_gf
            self.sound.play_click()
        elif btn_id.startswith("cmd_mode_"):
            mode_val = btn_id.replace("cmd_mode_", "")
            new_mode = PumpedHydroMode(mode_val)
            self.draft_pumped_mode = new_mode
            if self.selected and self.selected[0] == "gen":
                gen = state.generators.get(self.selected[1])
                if gen and gen.gen_type == GeneratorType.PUMPED_HYDRO:
                    if new_mode == PumpedHydroMode.GEN:
                        if self.draft_target_mw < 5.0 or self.draft_target_mw > gen.max_mw:
                            self.draft_target_mw = gen.max_mw
                    elif new_mode == PumpedHydroMode.PUMP:
                        if (
                            self.draft_target_mw < 5.0
                            or self.draft_target_mw > gen.pump_max_mw
                        ):
                            self.draft_target_mw = gen.pump_max_mw
                    else:
                        self.draft_target_mw = 0.0
            self.sound.play_click()
        elif btn_id in ("cmd_m10", "cmd_m5", "cmd_p5", "cmd_p10"):
            if self.selected and self.selected[0] == "gen":
                gen = state.generators.get(self.selected[1])
                if gen:
                    bounds = self._target_bounds(gen)
                    if bounds is not None:
                        lo, hi = bounds
                        deltas = {"cmd_m10": -10.0, "cmd_m5": -5.0, "cmd_p5": 5.0, "cmd_p10": 10.0}
                        self.draft_target_mw = max(
                            lo, min(hi, self.draft_target_mw + deltas[btn_id])
                        )
                        self.sound.play_click()
        elif btn_id == "cmd_toggle_conn" and self.selected is not None:
            kind, obj_id = self.selected
            if kind == "gen" and obj_id in state.generators:
                cur = state.generators[obj_id].is_connected
                self.engine.set_connection(obj_id, not cur)
                self.sound.play_breaker()
            elif kind == "load" and obj_id in state.loads:
                cur = state.loads[obj_id].is_connected
                self.engine.set_connection(obj_id, not cur)
                self.sound.play_breaker()

    def _update_end_screen(self) -> None:
        if self.modals.is_open and self.engine is not None:
            self.modals.update(self.engine, self.sound)
            return

        has_next = (
            self.screen == self.SCREEN_CLEAR
            and self.current_mode == "campaign"
            and self.selected_stage_idx + 1 < len(self.stages)
        )

        if pyxel.btnp(pyxel.KEY_L) and self.engine is not None:
            self.modals.open_log(self.engine)
            self.sound.play_select()
            return
        if pyxel.btnp(pyxel.KEY_RETURN):
            self.sound.play_select()
            if has_next:
                self.start_stage(self.selected_stage_idx + 1)
            else:
                self.retry_current()
            return
        if pyxel.btnp(pyxel.KEY_R):
            self.sound.play_select()
            self.retry_current()
            return
        if pyxel.btnp(pyxel.KEY_ESCAPE):
            self.sound.play_click()
            self.screen = self.SCREEN_TITLE
            self.engine = None
            return
        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            mx, my = pyxel.mouse_x, pyxel.mouse_y
            if has_next and 76 <= mx <= 156 and 194 <= my <= 218:
                self.sound.play_select()
                self.start_stage(self.selected_stage_idx + 1)
            elif 162 <= mx <= 236 and 194 <= my <= 218:
                self.sound.play_select()
                self.retry_current()
            elif 242 <= mx <= 316 and 194 <= my <= 218 and self.engine is not None:
                self.sound.play_select()
                self.modals.open_log(self.engine)
            elif 322 <= mx <= 402 and 194 <= my <= 218:
                self.sound.play_click()
                self.screen = self.SCREEN_TITLE
                self.engine = None

    # ------------------------------------------------------------------
    # Draw Loop
    # ------------------------------------------------------------------
    def draw(self) -> None:
        pyxel.cls(0)
        if self.screen == self.SCREEN_TITLE:
            self._draw_title()
        elif self.screen == self.SCREEN_STAGE_SELECT:
            self._draw_stage_select()
        elif self.screen == self.SCREEN_ENDLESS_SELECT:
            self._draw_endless_select()
        elif self.engine is not None:
            self.hud_view.draw(self.engine, self.font, self.frame, self.toast_msg)
            self.map_view.draw(
                self.engine, self.font, self.frame, self.selected, self.hovered
            )
            self.panel_view.draw(
                self.engine,
                self.font,
                self.selected,
                self.draft_target_mw,
                self.draft_gf,
                self.draft_pumped_mode,
                self.sound.muted,
            )
            if self.screen in (self.SCREEN_GAMEOVER, self.SCREEN_CLEAR):
                self._draw_end_overlay()
            if self.modals.is_open:
                self.modals.draw(self.engine, self.font)

    def _draw_title(self) -> None:
        pyxel.rect(0, 0, SCREEN_W, SCREEN_H, 1)
        pyxel.rectb(8, 8, SCREEN_W - 16, SCREEN_H - 16, 13)

        self.font.draw_center(SCREEN_W // 2, 34, "POWER GRID SIMULATOR v2.0", 10)
        self.font.draw_center(
            SCREEN_W // 2, 54, "CENTRAL DISPATCH - MAINTAIN 60.00 Hz", 7
        )
        self.font.draw_center(
            SCREEN_W // 2, 76, "24H CYCLE / PUMPED HYDRO / TIE-LINE PROTECTION", 12
        )

        # Mode buttons
        modes = [
            ("CAMPAIGN MODE (STAGE 1 - 5)", "LEARN & MASTER ALL GRID SYSTEMS", 116),
            ("ENDLESS MODE (HIGH SCORE)", "SURVIVE GROWING DEMAND & RANDOM EVENTS", 164),
        ]
        for idx, (title, sub, ry) in enumerate(modes):
            is_sel = idx == self.title_cursor
            pyxel.rect(120, ry, 240, 36, 3 if is_sel else 0)
            pyxel.rectb(120, ry, 240, 36, 11 if is_sel else 5)
            self.font.draw_center(240, ry + 8, title, 7 if is_sel else 6)
            self.font.draw_center(240, ry + 22, sub, 10 if is_sel else 5)

        self.font.draw_center(
            SCREEN_W // 2, 228, "UP/DOWN OR CLICK TO SELECT  |  ENTER: CONFIRM", 6
        )

    def _draw_stage_select(self) -> None:
        pyxel.rect(0, 0, SCREEN_W, SCREEN_H, 1)
        pyxel.rectb(8, 8, SCREEN_W - 16, SCREEN_H - 16, 13)
        self.font.draw_center(SCREEN_W // 2, 20, "CAMPAIGN - SELECT STAGE (1-5)", 10)
        self.font.draw_center(
            SCREEN_W // 2, 34, "CLEAR EACH STAGE TO EARN S/A/B/C RANK", 6
        )

        camp_save = self.save_cache.get("campaign", {})
        for i, stage in enumerate(self.stages):
            ry = 52 + i * 33
            is_sel = i == self.selected_stage_idx
            pyxel.rect(48, ry, 384, 28, 3 if is_sel else 0)
            pyxel.rectb(48, ry, 384, 28, 11 if is_sel else 5)

            label = f"ST{stage.number}: {stage.title}"
            self.font.draw_clipped(58, ry + 5, label, 7 if is_sel else 6, 260)
            meta = f"{stage.target_days}D  TOL:+/-{stage.freq_tolerance:.2f}Hz  SUB:{len(stage.substations)}"
            self.font.draw(58, ry + 16, meta, 10 if is_sel else 5)

            rec = camp_save.get(stage.id)
            if rec:
                rcol = 10 if rec["rank"] == "S" else (11 if rec["rank"] == "A" else 12)
                self.font.draw_right(
                    422, ry + 5, f"RANK:{rec['rank']} ({rec['score']})", rcol
                )
                self.font.draw_right(422, ry + 16, f"Y{rec['revenue']:,}", 6)
            else:
                self.font.draw_right(422, ry + 10, "UNPLAYED", 5)

        pyxel.rect(28, 230, 80, 22, 1)
        pyxel.rectb(28, 230, 80, 22, 6)
        self.font.draw_center(68, 238, "BACK [ESC]", 7)

        pyxel.rect(352, 230, 100, 22, 3)
        pyxel.rectb(352, 230, 100, 22, 11)
        self.font.draw_center(402, 238, "START [ENTER]", 7)

    def _draw_endless_select(self) -> None:
        pyxel.rect(0, 0, SCREEN_W, SCREEN_H, 1)
        pyxel.rectb(8, 8, SCREEN_W - 16, SCREEN_H - 16, 13)
        self.font.draw_center(SCREEN_W // 2, 24, "ENDLESS MODE - SELECT DIFFICULTY", 10)
        self.font.draw_center(
            SCREEN_W // 2, 42, "2 SUBSTATIONS / RANDOM EVENTS / GROWING LOAD", 12
        )

        end_save = self.save_cache.get("endless", {})
        for i, diff_id in enumerate(self.DIFFICULTY_ORDER):
            spec = self.config.difficulties[diff_id]
            ry = 76 + i * 44
            is_sel = i == self.selected_diff_idx
            pyxel.rect(68, ry, 344, 36, 3 if is_sel else 0)
            pyxel.rectb(68, ry, 344, 36, 11 if is_sel else 5)

            self.font.draw(78, ry + 6, f"[{i+1}] {spec.name} ({diff_id.upper()})", 7 if is_sel else 6)
            self.font.draw(
                78,
                ry + 20,
                f"TOL:+/-{spec.freq_tolerance:.2f}Hz  GRACE:{spec.max_violation_sec:.0f}s  START:Y{spec.start_money:,}",
                10 if is_sel else 5,
            )

            rec = end_save.get(diff_id)
            if rec:
                self.font.draw_right(402, ry + 7, f"BEST: DAY {rec['days']}", 11)
                self.font.draw_right(402, ry + 20, f"Y{rec['revenue']:,}", 10)
            else:
                self.font.draw_right(402, ry + 14, "NO RECORD", 5)

        pyxel.rect(28, 230, 80, 22, 1)
        pyxel.rectb(28, 230, 80, 22, 6)
        self.font.draw_center(68, 238, "BACK [ESC]", 7)

        pyxel.rect(352, 230, 100, 22, 3)
        pyxel.rectb(352, 230, 100, 22, 11)
        self.font.draw_center(402, 238, "START [ENTER]", 7)

    def _draw_end_overlay(self) -> None:
        assert self.engine is not None
        is_clear = self.screen == self.SCREEN_CLEAR
        is_endless = self.engine.state.is_endless
        pyxel.rect(64, 42, 352, 188, 0)
        pyxel.rectb(64, 42, 352, 188, 11 if is_clear else 8)

        title = (
            "STAGE CLEAR!"
            if is_clear
            else ("ENDLESS RUN FINISHED" if is_endless else "BLACKOUT - GAME OVER")
        )
        self.font.draw_center(240, 54, title, 11 if is_clear else 8)

        res = self.engine.evaluate_result()
        if self.is_new_record:
            self.font.draw_center(240, 68, "*** NEW RECORD! ***", 10)

        if is_clear or is_endless:
            self.font.draw_center(
                240, 82, f"RANK {res.rank}  -  {res.total_score}/100", 10
            )
            self.font.draw_center(240, 96, res.title, 15)
            self.font.draw(
                92,
                116,
                f"FREQ KEEP : {res.freq_keep_ratio * 100:5.1f}%  ({res.freq_score:4.1f}/50)",
                11,
            )
            self.font.draw(
                92,
                130,
                f"REVENUE   : Y{res.total_revenue:,}  ({res.revenue_score:4.1f}/30)",
                10,
            )
            self.font.draw(
                92,
                144,
                f"LOAD CUTS : {res.load_disconnect_count}  ({res.no_blackout_score:4.1f}/20)",
                7,
            )
            if is_endless:
                self.font.draw_center(
                    240,
                    164,
                    f"SURVIVED: DAY {self.engine.state.day} ({self.engine.state.elapsed_sec:.0f}s)",
                    12,
                )
        else:
            self.font.draw_clipped(
                80, 92, self.engine.state.game_over_reason, 8, 320
            )
            self.font.draw_center(
                240,
                118,
                f"SURVIVED: DAY {self.engine.state.day} ({self.engine.state.elapsed_sec:.1f}s)",
                7,
            )
            self.font.draw_center(
                240, 134, f"REVENUE : Y{self.engine.state.total_revenue_int:,}", 10
            )

        has_next = (
            is_clear
            and self.current_mode == "campaign"
            and self.selected_stage_idx + 1 < len(self.stages)
        )
        if has_next:
            pyxel.rect(76, 194, 80, 24, 3)
            pyxel.rectb(76, 194, 80, 24, 11)
            self.font.draw_center(116, 203, "NEXT [ENT]", 7)

        pyxel.rect(162, 194, 74, 24, 3 if not has_next else 1)
        pyxel.rectb(162, 194, 74, 24, 11 if not has_next else 6)
        self.font.draw_center(199, 203, "RETRY [R]", 7)

        pyxel.rect(242, 194, 74, 24, 1)
        pyxel.rectb(242, 194, 74, 24, 10)
        self.font.draw_center(279, 203, "LOG [L]", 10)

        pyxel.rect(322, 194, 80, 24, 1)
        pyxel.rectb(322, 194, 80, 24, 6)
        self.font.draw_center(362, 203, "TITLE [ESC]", 7)
