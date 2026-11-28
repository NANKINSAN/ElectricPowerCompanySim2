"""Modal overlays: Breaker panel, Build generator, Upgrades, and History log."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pyxel

from core.engine import SimulationEngine
from core.models import GeneratorType, UpgradeType
from ui.font import FontRenderer
from ui.hud_view import SCREEN_H, SCREEN_W


@dataclass
class ModalButton:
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


class ModalController:
    """Manages modal state, input handling, and rendering for all 4 modals."""

    NONE = ""
    BREAKER = "BREAKER"
    BUILD = "BUILD"
    UPGRADE = "UPGRADE"
    LOG = "LOG"

    # Modal box bounds (centered inside 480x270)
    MX, MY, MW, MH = 52, 24, 376, 222

    def __init__(self) -> None:
        self.active_modal: str = self.NONE
        self.buttons: list[ModalButton] = []

        # Breaker modal state
        self.breaker_tab: str = "GENS"  # "GENS" or "LOADS"
        self.breaker_scroll: int = 0
        self.breaker_draft: dict[str, bool] = {}

        # Build modal state
        self.build_selected_type: Optional[GeneratorType] = None
        self.build_selected_slot_id: Optional[str] = None

        # Upgrade modal state
        self.upgrade_cursor: int = 0

        # Log modal state
        self.log_scroll: int = 0

        # Feedback toast inside modal
        self.modal_msg: str = ""

    @property
    def is_open(self) -> bool:
        return self.active_modal != self.NONE

    def close(self) -> None:
        self.active_modal = self.NONE
        self.buttons = []
        self.modal_msg = ""

    def open_breaker(self, engine: SimulationEngine) -> None:
        self.active_modal = self.BREAKER
        self.breaker_tab = "GENS"
        self.breaker_scroll = 0
        self.breaker_draft = {}
        for gid, g in engine.state.generators.items():
            self.breaker_draft[gid] = g.is_connected
        for lid, ld in engine.state.loads.items():
            self.breaker_draft[lid] = ld.is_connected
        self.modal_msg = ""

    def open_build(
        self,
        engine: SimulationEngine,
        slot_id: Optional[str] = None,
    ) -> None:
        self.active_modal = self.BUILD
        avail = engine.state.available_generators
        self.build_selected_type = avail[0] if avail else None
        empty_slots = [
            s.id for s in engine.state.build_slots.values() if s.occupied_by is None
        ]
        if slot_id is not None and slot_id in empty_slots:
            self.build_selected_slot_id = slot_id
        else:
            self.build_selected_slot_id = empty_slots[0] if empty_slots else None
        self.modal_msg = ""

    def open_upgrade(self) -> None:
        self.active_modal = self.UPGRADE
        self.upgrade_cursor = 0
        self.modal_msg = ""

    def open_log(self, engine: SimulationEngine) -> None:
        self.active_modal = self.LOG
        # Start scrolled to newest entries
        self.log_scroll = max(0, len(engine.state.logs) - 14)
        self.modal_msg = ""

    # ------------------------------------------------------------------
    # Update & Input Handling
    # ------------------------------------------------------------------
    def update(self, engine: SimulationEngine, sound) -> Optional[str]:
        """Process modal inputs. Returns optional toast message for main HUD."""
        if not self.is_open:
            return None

        if pyxel.btnp(pyxel.KEY_ESCAPE) or pyxel.btnp(pyxel.MOUSE_BUTTON_RIGHT):
            sound.play_cancel()
            self.close()
            return None

        self._rebuild_buttons(engine)

        # Mouse wheel scrolling
        wheel = pyxel.mouse_wheel
        if wheel != 0:
            if self.active_modal == self.BREAKER:
                self._scroll_breaker(engine, -1 if wheel > 0 else 1)
            elif self.active_modal == self.LOG:
                self._scroll_log(engine, -2 if wheel > 0 else 2)

        # Keyboard shortcuts per modal
        if self.active_modal == self.BREAKER:
            if pyxel.btnp(pyxel.KEY_UP):
                self._scroll_breaker(engine, -1)
            elif pyxel.btnp(pyxel.KEY_DOWN):
                self._scroll_breaker(engine, 1)
            elif pyxel.btnp(pyxel.KEY_TAB):
                self.breaker_tab = "LOADS" if self.breaker_tab == "GENS" else "GENS"
                self.breaker_scroll = 0
                sound.play_click()
            elif pyxel.btnp(pyxel.KEY_RETURN):
                return self._apply_breaker(engine, sound)

        elif self.active_modal == self.BUILD:
            all_types = list(GeneratorType)
            for idx, g_type in enumerate(all_types):
                if pyxel.btnp(pyxel.KEY_1 + idx):
                    if g_type in engine.state.available_generators:
                        self.build_selected_type = g_type
                        sound.play_click()
            if pyxel.btnp(pyxel.KEY_RETURN):
                return self._confirm_build(engine, sound)

        elif self.active_modal == self.UPGRADE:
            all_u = list(UpgradeType)
            for idx, u_type in enumerate(all_u):
                if pyxel.btnp(pyxel.KEY_1 + idx):
                    self.upgrade_cursor = idx
                    sound.play_click()
            if pyxel.btnp(pyxel.KEY_UP):
                self.upgrade_cursor = (self.upgrade_cursor - 1) % len(all_u)
                sound.play_click()
            elif pyxel.btnp(pyxel.KEY_DOWN):
                self.upgrade_cursor = (self.upgrade_cursor + 1) % len(all_u)
                sound.play_click()
            elif pyxel.btnp(pyxel.KEY_RETURN):
                return self._buy_upgrade(engine, all_u[self.upgrade_cursor], sound)

        elif self.active_modal == self.LOG:
            if pyxel.btnp(pyxel.KEY_UP):
                self._scroll_log(engine, -1)
            elif pyxel.btnp(pyxel.KEY_DOWN):
                self._scroll_log(engine, 1)
            elif pyxel.btnp(pyxel.KEY_L):
                sound.play_cancel()
                self.close()
                return None

        # Mouse click on modal buttons
        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            mx, my = pyxel.mouse_x, pyxel.mouse_y
            for b in self.buttons:
                if b.enabled and b.contains(mx, my):
                    return self._handle_button(b.id, engine, sound)

        return None

    def _scroll_breaker(self, engine: SimulationEngine, delta: int) -> None:
        items = (
            list(engine.state.generators.values())
            if self.breaker_tab == "GENS"
            else list(engine.state.loads.values())
        )
        max_scroll = max(0, len(items) - 6)
        self.breaker_scroll = max(0, min(max_scroll, self.breaker_scroll + delta))

    def _scroll_log(self, engine: SimulationEngine, delta: int) -> None:
        max_scroll = max(0, len(engine.state.logs) - 14)
        self.log_scroll = max(0, min(max_scroll, self.log_scroll + delta))

    def _apply_breaker(self, engine: SimulationEngine, sound) -> Optional[str]:
        ok, msg = engine.batch_set_connections(self.breaker_draft)
        if ok:
            sound.play_breaker()
            self.close()
            return msg
        sound.play_error()
        self.modal_msg = msg
        return None

    def _confirm_build(self, engine: SimulationEngine, sound) -> Optional[str]:
        if self.build_selected_type is None:
            sound.play_error()
            self.modal_msg = "SELECT A GENERATOR TYPE"
            return None
        if self.build_selected_slot_id is None:
            sound.play_error()
            self.modal_msg = "NO EMPTY BUILD SLOTS"
            return None
        ok, msg = engine.build_generator(
            self.build_selected_type, self.build_selected_slot_id
        )
        if ok:
            sound.play_send()
            self.close()
            return msg
        sound.play_error()
        self.modal_msg = msg
        return None

    def _buy_upgrade(
        self, engine: SimulationEngine, u_type: UpgradeType, sound
    ) -> Optional[str]:
        ok, msg = engine.purchase_upgrade(u_type)
        if ok:
            sound.play_send()
            self.modal_msg = msg
            return msg
        sound.play_error()
        self.modal_msg = msg
        return None

    def _handle_button(
        self, btn_id: str, engine: SimulationEngine, sound
    ) -> Optional[str]:
        if btn_id == "m_close":
            sound.play_cancel()
            self.close()
            return None

        if self.active_modal == self.BREAKER:
            if btn_id == "brk_tab_gens":
                self.breaker_tab = "GENS"
                self.breaker_scroll = 0
                sound.play_click()
            elif btn_id == "brk_tab_loads":
                self.breaker_tab = "LOADS"
                self.breaker_scroll = 0
                sound.play_click()
            elif btn_id == "brk_all_on":
                ids = (
                    engine.state.generators.keys()
                    if self.breaker_tab == "GENS"
                    else engine.state.loads.keys()
                )
                for oid in ids:
                    self.breaker_draft[oid] = True
                sound.play_click()
            elif btn_id == "brk_all_off":
                ids = (
                    engine.state.generators.keys()
                    if self.breaker_tab == "GENS"
                    else engine.state.loads.keys()
                )
                for oid in ids:
                    self.breaker_draft[oid] = False
                sound.play_click()
            elif btn_id == "brk_up":
                self._scroll_breaker(engine, -1)
            elif btn_id == "brk_dn":
                self._scroll_breaker(engine, 1)
            elif btn_id == "brk_apply":
                return self._apply_breaker(engine, sound)
            elif btn_id.startswith("brk_tog_"):
                oid = btn_id.replace("brk_tog_", "")
                self.breaker_draft[oid] = not self.breaker_draft.get(oid, True)
                sound.play_click()

        elif self.active_modal == self.BUILD:
            if btn_id.startswith("bld_type_"):
                g_type = GeneratorType(btn_id.replace("bld_type_", ""))
                self.build_selected_type = g_type
                sound.play_click()
            elif btn_id.startswith("bld_slot_"):
                self.build_selected_slot_id = btn_id.replace("bld_slot_", "")
                sound.play_click()
            elif btn_id == "bld_confirm":
                return self._confirm_build(engine, sound)

        elif self.active_modal == self.UPGRADE:
            if btn_id.startswith("upg_buy_"):
                u_type = UpgradeType(btn_id.replace("upg_buy_", ""))
                return self._buy_upgrade(engine, u_type, sound)

        elif self.active_modal == self.LOG:
            if btn_id == "log_up":
                self._scroll_log(engine, -3)
            elif btn_id == "log_dn":
                self._scroll_log(engine, 3)

        return None

    # ------------------------------------------------------------------
    # Button Layout Builders
    # ------------------------------------------------------------------
    def _rebuild_buttons(self, engine: SimulationEngine) -> None:
        btns: list[ModalButton] = [
            ModalButton(
                "m_close",
                self.MX + self.MW - 44,
                self.MY + 5,
                38,
                14,
                "CLOSE",
                bg=1,
                border=8,
                text_col=8,
            )
        ]

        if self.active_modal == self.BREAKER:
            btns.append(
                ModalButton(
                    "brk_tab_gens",
                    self.MX + 8,
                    self.MY + 24,
                    72,
                    15,
                    "SUPPLY",
                    bg=3 if self.breaker_tab == "GENS" else 1,
                    border=11 if self.breaker_tab == "GENS" else 5,
                    text_col=7,
                )
            )
            btns.append(
                ModalButton(
                    "brk_tab_loads",
                    self.MX + 84,
                    self.MY + 24,
                    72,
                    15,
                    "DEMAND",
                    bg=2 if self.breaker_tab == "LOADS" else 1,
                    border=14 if self.breaker_tab == "LOADS" else 5,
                    text_col=7,
                )
            )
            btns.append(
                ModalButton(
                    "brk_all_on",
                    self.MX + 216,
                    self.MY + 24,
                    54,
                    15,
                    "ALL ON",
                    bg=3,
                    border=11,
                    text_col=7,
                )
            )
            btns.append(
                ModalButton(
                    "brk_all_off",
                    self.MX + 274,
                    self.MY + 24,
                    58,
                    15,
                    "ALL OFF",
                    bg=1,
                    border=8,
                    text_col=8,
                )
            )
            btns.append(
                ModalButton("brk_up", self.MX + self.MW - 24, self.MY + 44, 18, 16, "^", 1, 6, 7)
            )
            btns.append(
                ModalButton("brk_dn", self.MX + self.MW - 24, self.MY + 138, 18, 16, "v", 1, 6, 7)
            )

            items = (
                list(engine.state.generators.values())
                if self.breaker_tab == "GENS"
                else list(engine.state.loads.values())
            )
            visible = items[self.breaker_scroll : self.breaker_scroll + 6]
            for idx, item in enumerate(visible):
                ry = self.MY + 44 + idx * 18
                is_on = self.breaker_draft.get(item.id, item.is_connected)
                btns.append(
                    ModalButton(
                        f"brk_tog_{item.id}",
                        self.MX + self.MW - 78,
                        ry,
                        48,
                        15,
                        "ON" if is_on else "OFF",
                        bg=3 if is_on else 5,
                        border=11 if is_on else 8,
                        text_col=7,
                    )
                )

            btns.append(
                ModalButton(
                    "brk_apply",
                    self.MX + self.MW - 116,
                    self.MY + self.MH - 24,
                    108,
                    18,
                    "APPLY [ENTER]",
                    bg=3,
                    border=11,
                    text_col=7,
                )
            )

        elif self.active_modal == self.BUILD:
            all_types = list(GeneratorType)
            for idx, g_type in enumerate(all_types):
                ry = self.MY + 28 + idx * 24
                spec = engine.config.generators[g_type]
                unlocked = g_type in engine.state.available_generators
                affordable = engine.state.money >= spec.cost
                is_sel = self.build_selected_type == g_type
                btns.append(
                    ModalButton(
                        f"bld_type_{g_type.value}",
                        self.MX + 8,
                        ry,
                        230,
                        21,
                        f"[{idx+1}] {spec.short_name} Y{spec.cost:,}",
                        bg=3 if is_sel else (1 if unlocked else 0),
                        border=10 if is_sel else (6 if unlocked and affordable else 5),
                        text_col=7 if unlocked else 5,
                        enabled=unlocked,
                    )
                )

            empty_slots = [
                s for s in engine.state.build_slots.values() if s.occupied_by is None
            ]
            for idx, slot in enumerate(empty_slots[:5]):
                ry = self.MY + 42 + idx * 20
                is_sel = self.build_selected_slot_id == slot.id
                sub = engine.state.substations.get(slot.substation_id)
                sub_tag = sub.name if sub else slot.substation_id
                btns.append(
                    ModalButton(
                        f"bld_slot_{slot.id}",
                        self.MX + 246,
                        ry,
                        122,
                        17,
                        f"{slot.id} ({sub_tag})",
                        bg=3 if is_sel else 1,
                        border=11 if is_sel else 6,
                        text_col=7,
                    )
                )

            can_build = (
                self.build_selected_type is not None
                and self.build_selected_slot_id is not None
                and engine.state.money
                >= engine.config.generators[self.build_selected_type].cost
            )
            btns.append(
                ModalButton(
                    "bld_confirm",
                    self.MX + self.MW - 116,
                    self.MY + self.MH - 24,
                    108,
                    18,
                    "BUILD [ENTER]",
                    bg=3 if can_build else 5,
                    border=11 if can_build else 5,
                    text_col=7 if can_build else 6,
                    enabled=can_build,
                )
            )

        elif self.active_modal == self.UPGRADE:
            all_u = list(UpgradeType)
            for idx, u_type in enumerate(all_u):
                ry = self.MY + 30 + idx * 42
                spec = engine.config.upgrades[u_type]
                unlocked = u_type in engine.state.available_upgrades
                owned = u_type in engine.state.upgrades
                affordable = engine.state.money >= spec.cost
                label = "OWNED" if owned else ("LOCKED" if not unlocked else f"BUY Y{spec.cost:,}")
                can_buy = unlocked and not owned and affordable
                btns.append(
                    ModalButton(
                        f"upg_buy_{u_type.value}",
                        self.MX + self.MW - 96,
                        ry + 10,
                        86,
                        18,
                        label,
                        bg=3 if owned else (9 if can_buy else 5),
                        border=11 if owned else (10 if can_buy else 5),
                        text_col=7 if not can_buy else 0,
                        enabled=can_buy,
                    )
                )

        elif self.active_modal == self.LOG:
            btns.append(
                ModalButton("log_up", self.MX + self.MW - 24, self.MY + 28, 18, 18, "^", 1, 6, 7)
            )
            btns.append(
                ModalButton(
                    "log_dn",
                    self.MX + self.MW - 24,
                    self.MY + self.MH - 26,
                    18,
                    18,
                    "v",
                    1,
                    6,
                    7,
                )
            )

        self.buttons = btns

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def draw(self, engine: SimulationEngine, font: FontRenderer) -> None:
        if not self.is_open:
            return
        self._rebuild_buttons(engine)

        # Modal frame
        pyxel.clip(self.MX, self.MY, self.MW, self.MH)
        pyxel.rect(self.MX, self.MY, self.MW, self.MH, 0)
        pyxel.rectb(self.MX, self.MY, self.MW, self.MH, 7)
        pyxel.rect(self.MX + 1, self.MY + 1, self.MW - 2, 20, 1)
        pyxel.line(self.MX, self.MY + 21, self.MX + self.MW - 1, self.MY + 21, 5)

        titles = {
            self.BREAKER: "BREAKER PANEL (GRID SWITCHING)",
            self.BUILD: "BUILD NEW GENERATOR",
            self.UPGRADE: "DISPATCH CENTER UPGRADES",
            self.LOG: "OPERATION HISTORY LOG",
        }
        font.draw(self.MX + 8, self.MY + 7, titles.get(self.active_modal, ""), 10)

        if self.active_modal == self.BREAKER:
            self._draw_breaker_body(engine, font)
        elif self.active_modal == self.BUILD:
            self._draw_build_body(engine, font)
        elif self.active_modal == self.UPGRADE:
            self._draw_upgrade_body(engine, font)
        elif self.active_modal == self.LOG:
            self._draw_log_body(engine, font)

        for b in self.buttons:
            self._draw_btn(b, font)

        if self.modal_msg:
            font.draw_clipped(
                self.MX + 8, self.MY + self.MH - 18, self.modal_msg, 10, self.MW - 130
            )

        pyxel.clip()

    def _draw_breaker_body(self, engine: SimulationEngine, font: FontRenderer) -> None:
        items = (
            list(engine.state.generators.values())
            if self.breaker_tab == "GENS"
            else list(engine.state.loads.values())
        )
        visible = items[self.breaker_scroll : self.breaker_scroll + 6]
        for idx, item in enumerate(visible):
            ry = self.MY + 44 + idx * 18
            pyxel.rect(self.MX + 8, ry, self.MW - 92, 15, 1)
            pyxel.rectb(self.MX + 8, ry, self.MW - 92, 15, 5)
            mw = item.current_mw
            sub = engine.state.substations.get(item.substation_id)
            sub_str = sub.name if sub else item.substation_id
            line_txt = f"{item.name} ({sub_str})  {mw:5.1f}MW"
            font.draw_clipped(self.MX + 13, ry + 4, line_txt, 7, self.MW - 104)

        # Real-time post-change supply/demand preview
        prev = engine.preview_connections(self.breaker_draft)
        py = self.MY + 158
        pyxel.rect(self.MX + 8, py, self.MW - 16, 32, 1)
        pyxel.rectb(self.MX + 8, py, self.MW - 16, 32, 13)
        font.draw(self.MX + 14, py + 4, "PREVIEW AFTER APPLY:", 13)
        net = prev["net_power_mw"]
        net_col = 11 if abs(net) <= 5.0 else (9 if net > 0 else 8)
        font.draw(
            self.MX + 14,
            py + 16,
            f"GEN:{prev['total_gen_mw']:5.1f}MW   LD:{prev['total_load_mw']:5.1f}MW",
            7,
        )
        font.draw_right(
            self.MX + self.MW - 16,
            py + 16,
            f"NET:{net:+5.1f}MW",
            net_col,
        )

    def _draw_build_body(self, engine: SimulationEngine, font: FontRenderer) -> None:
        font.draw(
            self.MX + 246,
            self.MY + 28,
            f"SLOTS  (Y{engine.state.money_int:,})",
            10,
        )
        if not any(s.occupied_by is None for s in engine.state.build_slots.values()):
            font.draw(self.MX + 246, self.MY + 46, "NO EMPTY SLOTS", 8)

        # Selected generator spec details
        if self.build_selected_type is not None:
            spec = engine.config.generators[self.build_selected_type]
            dy = self.MY + 152
            pyxel.rect(self.MX + 8, dy, self.MW - 16, 38, 1)
            pyxel.rectb(self.MX + 8, dy, self.MW - 16, 38, 5)
            font.draw_clipped(
                self.MX + 14,
                dy + 5,
                f"{spec.name}  MAX:{spec.max_mw:.0f}MW  BUILD:{spec.build_time:.0f}s",
                15,
                self.MW - 28,
            )
            extra = (
                f"RAMP:{spec.ramp_rate:.0f}MW/s  LINE:{spec.default_line_capacity:.0f}MW"
                if spec.ramp_rate > 0
                else f"AUTO OUTPUT  LINE:{spec.default_line_capacity:.0f}MW"
            )
            font.draw(self.MX + 14, dy + 19, extra, 6)

    def _draw_upgrade_body(self, engine: SimulationEngine, font: FontRenderer) -> None:
        all_u = list(UpgradeType)
        for idx, u_type in enumerate(all_u):
            ry = self.MY + 30 + idx * 42
            spec = engine.config.upgrades[u_type]
            owned = u_type in engine.state.upgrades
            is_cur = idx == self.upgrade_cursor
            pyxel.rect(self.MX + 8, ry, self.MW - 16, 36, 1)
            pyxel.rectb(
                self.MX + 8,
                ry,
                self.MW - 16,
                36,
                11 if owned else (10 if is_cur else 5),
            )
            font.draw_clipped(
                self.MX + 14,
                ry + 6,
                f"[{idx+1}] {spec.name}",
                11 if owned else 7,
                self.MW - 122,
            )
            font.draw_clipped(
                self.MX + 14,
                ry + 20,
                spec.description,
                6,
                self.MW - 122,
            )

    def _draw_log_body(self, engine: SimulationEngine, font: FontRenderer) -> None:
        logs = engine.state.logs
        visible = logs[self.log_scroll : self.log_scroll + 14]
        for idx, entry in enumerate(visible):
            ry = self.MY + 28 + idx * 13
            col = (
                8
                if entry.level == "ALERT"
                else (10 if entry.level in ("WARN", "EVENT") else 7)
            )
            hh = int(entry.hour) % 24
            mm = int((entry.hour - int(entry.hour)) * 60.0)
            txt = f"D{entry.day} {hh:02d}:{mm:02d} [{entry.level}] {entry.message}"
            font.draw_clipped(self.MX + 8, ry, txt, col, self.MW - 38)

        if not logs:
            font.draw(self.MX + 12, self.MY + 36, "NO LOG ENTRIES YET.", 6)

    def _draw_btn(self, b: ModalButton, font: FontRenderer) -> None:
        pyxel.rect(b.x, b.y, b.w, b.h, b.bg)
        pyxel.rectb(b.x, b.y, b.w, b.h, b.border)
        ty = b.y + (b.h - font.char_h) // 2
        font.draw_clipped(b.x + 4, ty, b.label, b.text_col, b.w - 8)
