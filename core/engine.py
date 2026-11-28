"""Simulation engine orchestrating physics, controllers, events, and player commands."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any, Optional

from core.controllers import (
    clamp,
    get_time_of_day,
    interpolate_curve,
    update_generator,
    update_load,
)
from core.loader import (
    DEFAULT_DATA_DIR,
    build_initial_state,
    load_config,
    load_endless_pool,
    load_endless_stage,
    load_scenarios,
    load_stages,
)
from core.models import (
    ActiveEvent,
    EventType,
    GameStatus,
    Generator,
    GeneratorType,
    LineStatus,
    Load,
    LogEntry,
    PowerLine,
    PumpedHydroMode,
    ResultEvaluation,
    ScheduledEvent,
    SimConfig,
    SimulationState,
    StageDefinition,
    TrendSample,
    UpgradeType,
    WeatherType,
)
from core.physics import (
    calc_result_evaluation,
    calc_system_inertia,
    step_frequency,
    update_power_lines,
    update_violation_timer,
)


class SimulationEngine:
    """Headless simulation engine for Power Grid Simulator v2.0."""

    def __init__(
        self,
        state: SimulationState,
        config: SimConfig,
        enable_load_noise: bool = True,
        scenarios: Optional[dict[str, dict[str, Any]]] = None,
        endless_pool: Optional[list[dict[str, Any]]] = None,
        rng_seed: Optional[int] = None,
    ) -> None:
        self.state = state
        self.config = config
        self.enable_load_noise = enable_load_noise
        self._scenarios = scenarios or {}
        self._endless_pool = endless_pool or []
        self._rng = random.Random(rng_seed)
        self._next_endless_event_sec: float = 45.0
        self._endless_event_seq: int = 1
        self._last_growth_day: int = 1
        self._recalculate_snapshot(dt=0.0)

    @classmethod
    def from_stage_id(
        cls,
        stage_id: str,
        data_dir: Path | str = DEFAULT_DATA_DIR,
        enable_load_noise: bool = True,
    ) -> SimulationEngine:
        config = load_config(data_dir)
        scenarios = load_scenarios(data_dir)
        stages = load_stages(data_dir)
        if stage_id not in stages:
            raise ValueError(f"Unknown stage_id: '{stage_id}'")
        stage: StageDefinition = stages[stage_id]
        state = build_initial_state(stage, config, scenarios)
        engine = cls(
            state=state,
            config=config,
            enable_load_noise=enable_load_noise,
            scenarios=scenarios,
        )
        engine.add_log("INFO", f"ステージ開始: {stage.title}")
        return engine

    @classmethod
    def from_endless(
        cls,
        difficulty_id: str = "normal",
        data_dir: Path | str = DEFAULT_DATA_DIR,
        enable_load_noise: bool = True,
        rng_seed: Optional[int] = None,
    ) -> SimulationEngine:
        config = load_config(data_dir)
        scenarios = load_scenarios(data_dir)
        pool = load_endless_pool(data_dir)
        stage = load_endless_stage(difficulty_id, config, data_dir)
        state = build_initial_state(stage, config, scenarios)
        engine = cls(
            state=state,
            config=config,
            enable_load_noise=enable_load_noise,
            scenarios=scenarios,
            endless_pool=pool,
            rng_seed=rng_seed,
        )
        engine._schedule_next_endless_event()
        engine.add_log("INFO", f"エンドレス開始: {stage.title}")
        return engine

    def _schedule_next_endless_event(self) -> None:
        if not self.state.is_endless or not self._endless_pool:
            return
        choice = self._rng.choice(self._endless_pool)
        tmpl_id = str(choice["template"])
        tmpl = self._scenarios.get(tmpl_id)
        if tmpl is None:
            return
        ev = ScheduledEvent(
            id=f"endless_ev_{self._endless_event_seq}",
            trigger_sec=self._next_endless_event_sec,
            duration_sec=float(choice.get("duration_sec", 25.0)),
            event_type=EventType(tmpl["event_type"]),
            title=str(tmpl["title"]),
            description=str(tmpl["description"]),
            params=dict(tmpl.get("params", {})),
        )
        self._endless_event_seq += 1
        self._next_endless_event_sec += self._rng.uniform(38.0, 52.0)
        self.state.scheduled_events.append(ev)

    # ------------------------------------------------------------------
    # Logging & Helpers
    # ------------------------------------------------------------------
    def add_log(self, level: str, message: str) -> None:
        self.state.logs.append(
            LogEntry(
                elapsed_sec=self.state.elapsed_sec,
                day=self.state.day,
                hour=self.state.hour,
                level=level,
                message=message,
            )
        )
        if len(self.state.logs) > 200:
            self.state.logs = self.state.logs[-200:]

    def get_warning_lead_sec(self) -> float:
        if UpgradeType.RADAR in self.state.upgrades:
            lead = self.config.upgrades[UpgradeType.RADAR].warning_lead_sec
            if lead is not None:
                return lead
        return self.config.default_warning_lead_sec

    def get_command_cooldown_sec(self) -> float:
        base = self.config.command_cooldown_sec
        if UpgradeType.QUICK_CMD in self.state.upgrades:
            mult = self.config.upgrades[UpgradeType.QUICK_CMD].cooldown_multiplier or 0.5
            return base * mult
        return base

    def get_upcoming_events(self) -> list[ScheduledEvent]:
        lead = self.get_warning_lead_sec()
        now = self.state.elapsed_sec
        return [
            ev
            for ev in self.state.scheduled_events
            if not ev.started and 0.0 <= (ev.trigger_sec - now) <= lead
        ]

    # ------------------------------------------------------------------
    # Pause & Time Step
    # ------------------------------------------------------------------
    def set_paused(self, paused: bool) -> None:
        self.state.paused = paused

    def toggle_pause(self) -> bool:
        self.state.paused = not self.state.paused
        return self.state.paused

    def step(self, dt: float) -> None:
        """Advance simulation by dt seconds. No-op when paused or ended."""
        if dt <= 0.0:
            return
        if self.state.paused or self.state.status != GameStatus.PLAYING:
            return

        self.state.elapsed_sec += dt
        self.state.day, self.state.hour = get_time_of_day(
            self.state.elapsed_sec,
            self.config.day_duration_sec,
            self.state.start_hour_offset_sec,
        )

        # 1. Update emergency help timers
        if self.state.emergency_help_remaining > 0.0:
            self.state.emergency_help_remaining = max(
                0.0, self.state.emergency_help_remaining - dt
            )
            if self.state.emergency_help_remaining <= 0.0:
                self.state.emergency_help_cooldown = self.config.emergency_help.cooldown_sec
                self.add_log("INFO", "緊急ヘルプ電力の供給が終了しました。")
        elif self.state.emergency_help_cooldown > 0.0:
            self.state.emergency_help_cooldown = max(
                0.0, self.state.emergency_help_cooldown - dt
            )

        # 2. Process scheduled and active events (+ endless growth / random events)
        if self.state.is_endless:
            if self.state.day > self._last_growth_day:
                self._last_growth_day = self.state.day
                for ld in self.state.loads.values():
                    ld.base_mw = round(ld.base_mw * 1.06, 1)
                self.add_log(
                    "WARN",
                    f"Day {self.state.day}: 街の発展により需要が+6%増加しました！",
                )
            if self.state.elapsed_sec + self.get_warning_lead_sec() >= self._next_endless_event_sec - 5.0:
                self._schedule_next_endless_event()
        self._update_events(dt)

        # 3. Compute active event multipliers
        event_load_mult, event_hydro_mult, event_price_mult = self._active_multipliers()

        # 4. Update all generators
        lfc_active = UpgradeType.LFC in self.state.upgrades
        total_gen = 0.0
        total_pump = 0.0
        for gen in self.state.generators.values():
            was_building = gen.is_under_construction
            was_faulted = gen.is_faulted
            g_mw, p_mw = update_generator(
                gen=gen,
                dt=dt,
                freq=self.state.frequency,
                hour=self.state.hour,
                weather=self.state.weather,
                config=self.config,
                lfc_active=lfc_active,
                event_hydro_mult=event_hydro_mult,
            )
            if was_building and not gen.is_under_construction:
                self.add_log("INFO", f"{gen.name} の建設が完了し稼働を開始しました。")
            if was_faulted and not gen.is_faulted:
                self.add_log("INFO", f"{gen.name} が故障から復旧しました。")
            total_gen += g_mw
            total_pump += p_mw

        if self.state.emergency_help_remaining > 0.0:
            total_gen += self.config.emergency_help.power_mw

        # 5. Update all loads
        total_customer_load = 0.0
        for load in self.state.loads.values():
            total_customer_load += update_load(
                load=load,
                elapsed_sec=self.state.elapsed_sec,
                hour=self.state.hour,
                config=self.config,
                event_load_mult=event_load_mult,
                enable_day_night_curve=self.state.enable_day_night_curve,
                enable_noise=self.enable_load_noise,
            )

        # 6. Update power lines & check overheat trips
        trips = update_power_lines(self.state, dt, self.config)
        if trips:
            for tr in trips:
                if tr["kind"] == "tie":
                    shed_name = tr.get("shed_load_name")
                    if shed_name:
                        self.add_log(
                            "ALERT",
                            f"連系線が過熱トリップ！{shed_name} が強制遮断されました。",
                        )
                    else:
                        self.add_log("ALERT", "連系線が過熱により5秒間遮断されました！")
                else:
                    self.add_log(
                        "ALERT",
                        f"{tr['target_name']} の送電線が過熱により遮断されました！",
                    )
            # Re-sum supply/load after any tripped lines
            total_gen = sum(
                g.current_mw for g in self.state.generators.values() if g.is_operational
            )
            if self.state.emergency_help_remaining > 0.0:
                total_gen += self.config.emergency_help.power_mw
            total_pump = sum(
                g.pump_mw for g in self.state.generators.values() if g.is_operational
            )
            total_customer_load = sum(
                ld.current_mw for ld in self.state.loads.values() if ld.is_connected
            )

        total_load = total_customer_load + total_pump
        self.state.total_gen_mw = total_gen
        self.state.total_load_mw = total_load
        self.state.net_power_mw = total_gen - total_load

        # 7. Frequency dynamics & blackout violation timer
        self.state.system_inertia = calc_system_inertia(
            self.state.generators.values(), self.config
        )
        self.state.frequency = step_frequency(
            current_freq=self.state.frequency,
            total_gen_mw=total_gen,
            total_load_mw=total_load,
            inertia=self.state.system_inertia,
            dt=dt,
            config=self.config,
        )

        if abs(self.state.frequency - self.config.nominal_freq) <= self.config.stable_freq_band:
            self.state.stable_time_sec += dt

        self.state.violation_timer = update_violation_timer(
            violation_timer=self.state.violation_timer,
            freq=self.state.frequency,
            freq_tolerance=self.state.freq_tolerance,
            dt=dt,
            config=self.config,
        )

        # 8. Economy (revenue from connected customer loads only)
        c_price_time = interpolate_curve(self.state.hour, self.config.price_curve)
        self.state.price_multiplier = c_price_time * event_price_mult
        delta_money = (
            total_customer_load
            * self.config.base_price_per_mw_sec
            * self.state.price_multiplier
            * dt
        )
        self.state.money += delta_money
        self.state.total_revenue += delta_money

        # 9. Record trend sample
        self._record_trend()

        # 10. Check Game Over / Stage Clear
        if self.state.violation_timer >= self.state.max_violation_sec:
            self.state.status = GameStatus.GAME_OVER
            self.state.game_over_reason = (
                f"周波数逸脱 ({self.state.frequency:.2f}Hz) による系統崩壊 (BLACKOUT)"
            )
            self.add_log("ALERT", self.state.game_over_reason)
            return

        if not self.state.is_endless:
            clear_sec = self.state.target_days * self.config.day_duration_sec
            if self.state.elapsed_sec >= clear_sec:
                self.state.status = GameStatus.STAGE_CLEAR
                self.add_log("INFO", f"ステージクリア！ ({self.state.target_days}日間達成)")

    def _recalculate_snapshot(self, dt: float = 0.0) -> None:
        """Compute initial instantaneous generation, load, and inertia."""
        event_load_mult, event_hydro_mult, event_price_mult = self._active_multipliers()
        total_gen = 0.0
        total_pump = 0.0
        for gen in self.state.generators.values():
            g_mw, p_mw = update_generator(
                gen=gen,
                dt=dt,
                freq=self.state.frequency,
                hour=self.state.hour,
                weather=self.state.weather,
                config=self.config,
                lfc_active=UpgradeType.LFC in self.state.upgrades,
                event_hydro_mult=event_hydro_mult,
            )
            total_gen += g_mw
            total_pump += p_mw

        total_customer_load = 0.0
        for load in self.state.loads.values():
            total_customer_load += update_load(
                load=load,
                elapsed_sec=self.state.elapsed_sec,
                hour=self.state.hour,
                config=self.config,
                event_load_mult=event_load_mult,
                enable_day_night_curve=self.state.enable_day_night_curve,
                enable_noise=self.enable_load_noise,
            )

        self.state.total_gen_mw = total_gen
        self.state.total_load_mw = total_customer_load + total_pump
        self.state.net_power_mw = self.state.total_gen_mw - self.state.total_load_mw
        self.state.system_inertia = calc_system_inertia(
            self.state.generators.values(), self.config
        )
        c_price_time = interpolate_curve(self.state.hour, self.config.price_curve)
        self.state.price_multiplier = c_price_time * event_price_mult
        self._record_trend()

    def _record_trend(self) -> None:
        if (
            self.state.elapsed_sec - self.state.last_trend_sample_sec
            >= self.config.trend_sample_interval_sec
        ):
            self.state.last_trend_sample_sec = self.state.elapsed_sec
            self.state.trend.append(
                TrendSample(
                    elapsed_sec=self.state.elapsed_sec,
                    frequency=self.state.frequency,
                    total_gen=self.state.total_gen_mw,
                    total_load=self.state.total_load_mw,
                    price_multiplier=self.state.price_multiplier,
                )
            )
            cutoff = self.state.elapsed_sec - self.config.trend_history_sec
            while self.state.trend and self.state.trend[0].elapsed_sec < cutoff:
                self.state.trend.pop(0)

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def _update_events(self, dt: float) -> None:
        lead = self.get_warning_lead_sec()
        now = self.state.elapsed_sec

        # Tick active timed events
        remaining_active: list[ActiveEvent] = []
        for ae in self.state.active_events:
            ae.remaining_sec -= dt
            if ae.remaining_sec > 0.0:
                remaining_active.append(ae)
            else:
                self.add_log("INFO", f"イベント終了: {ae.title}")
        self.state.active_events = remaining_active

        # Check scheduled events for announcement / start
        for ev in self.state.scheduled_events:
            if not ev.announced and not ev.started and (ev.trigger_sec - now) <= lead:
                ev.announced = True
                sec_left = max(0, int(round(ev.trigger_sec - now)))
                self.add_log("WARN", f"[予告 {sec_left}秒後] {ev.title}: {ev.description}")

            if not ev.started and now >= ev.trigger_sec:
                ev.started = True
                self._apply_event(ev)

    def _apply_event(self, ev: ScheduledEvent) -> None:
        self.add_log("EVENT", f"[発生] {ev.title}: {ev.description}")

        if ev.event_type == EventType.WEATHER:
            new_weather = WeatherType(ev.params["weather"])
            self.state.weather = new_weather
            if ev.duration_sec > 0.0:
                self.state.active_events.append(
                    ActiveEvent(
                        id=ev.id,
                        event_type=ev.event_type,
                        title=ev.title,
                        remaining_sec=ev.duration_sec,
                        params=dict(ev.params),
                    )
                )

        elif ev.event_type in (
            EventType.LOAD_MULTIPLIER,
            EventType.HYDRO_MULTIPLIER,
            EventType.PRICE_MULTIPLIER,
        ):
            dur = ev.duration_sec if ev.duration_sec > 0.0 else 30.0
            self.state.active_events.append(
                ActiveEvent(
                    id=ev.id,
                    event_type=ev.event_type,
                    title=ev.title,
                    remaining_sec=dur,
                    params=dict(ev.params),
                )
            )

        elif ev.event_type == EventType.GEN_FAULT:
            fault_sec = float(ev.params.get("fault_sec", 20.0))
            target_id = ev.params.get("generator_id")
            target_gen: Optional[Generator] = None
            if target_id and target_id in self.state.generators:
                target_gen = self.state.generators[target_id]
            else:
                # Pick highest-output operational generator
                operational = [
                    g for g in self.state.generators.values() if g.is_operational
                ]
                if operational:
                    target_gen = max(operational, key=lambda g: g.current_mw)
            if target_gen is not None:
                target_gen.fault_remaining = fault_sec
                target_gen.current_mw = 0.0
                target_gen.pump_mw = 0.0
                self.add_log(
                    "ALERT",
                    f"{target_gen.name} が緊急停止！復旧まで {int(fault_sec)}秒",
                )

        elif ev.event_type == EventType.ADD_LOAD:
            l_raw = ev.params.get("load")
            if isinstance(l_raw, dict):
                load_id = str(l_raw["id"])
                if load_id not in self.state.loads:
                    phase = float(
                        l_raw.get(
                            "noise_phase",
                            (len(self.state.loads) + 1) * math.pi / 3.0,
                        )
                    )
                    new_load = Load(
                        id=load_id,
                        name=str(l_raw["name"]),
                        substation_id=str(l_raw["substation_id"]),
                        x=int(l_raw["x"]),
                        y=int(l_raw["y"]),
                        base_mw=float(l_raw["base_mw"]),
                        line_capacity=float(l_raw["line_capacity"]),
                        is_connected=bool(l_raw.get("is_connected", True)),
                        noise_phase=phase,
                    )
                    self.state.loads[load_id] = new_load
                    line_id = f"line_{load_id}"
                    self.state.power_lines[line_id] = PowerLine(
                        id=line_id,
                        from_id=new_load.substation_id,
                        to_id=load_id,
                        kind="load",
                        capacity_mw=new_load.line_capacity,
                        is_connected=new_load.is_connected,
                    )

    def _active_multipliers(self) -> tuple[float, float, float]:
        load_mult = 1.0
        hydro_mult = 1.0
        price_mult = 1.0
        for ae in self.state.active_events:
            if "load_multiplier" in ae.params:
                load_mult *= float(ae.params["load_multiplier"])
            if "hydro_multiplier" in ae.params:
                hydro_mult *= float(ae.params["hydro_multiplier"])
            if "price_multiplier" in ae.params:
                price_mult *= float(ae.params["price_multiplier"])
        return load_mult, hydro_mult, price_mult

    # ------------------------------------------------------------------
    # Player Commands
    # ------------------------------------------------------------------
    def set_generator_target(
        self,
        gen_id: str,
        target_mw: float,
        gf_enabled: Optional[bool] = None,
    ) -> tuple[bool, str]:
        gen = self.state.generators.get(gen_id)
        if gen is None:
            return False, "発電所が見つかりません。"
        if gen.gen_type not in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
            return False, "この発電所は出力調整できません。"
        if gen.is_under_construction:
            return False, "建設中のため指令できません。"
        if gen.is_faulted:
            return False, "故障中のため指令できません。"
        if gen.cooldown_remaining > 0.0:
            return False, f"指令クールダウン中です ({gen.cooldown_remaining:.1f}秒)。"

        clamped = clamp(float(target_mw), gen.min_mw, gen.max_mw)
        gen.target_mw = clamped
        if gf_enabled is not None and gen.gen_type == GeneratorType.ADVANCED_THERMAL:
            gen.gf_enabled = bool(gf_enabled)
        gen.cooldown_remaining = self.get_command_cooldown_sec()
        gf_text = (
            f" / GF:{'ON' if gen.gf_enabled else 'OFF'}"
            if gen.gen_type == GeneratorType.ADVANCED_THERMAL
            else ""
        )
        self.add_log("INFO", f"{gen.name} へ指令: 目標 {clamped:.0f}MW{gf_text}")
        return True, "指令を送信しました。"

    def set_pumped_hydro_mode(
        self,
        gen_id: str,
        mode: PumpedHydroMode,
        target_mw: Optional[float] = None,
    ) -> tuple[bool, str]:
        gen = self.state.generators.get(gen_id)
        if gen is None:
            return False, "発電所が見つかりません。"
        if gen.gen_type != GeneratorType.PUMPED_HYDRO:
            return False, "揚水発電所ではありません。"
        if gen.is_under_construction:
            return False, "建設中のため指令できません。"
        if gen.is_faulted:
            return False, "故障中のため指令できません。"
        if gen.cooldown_remaining > 0.0:
            return False, f"指令クールダウン中です ({gen.cooldown_remaining:.1f}秒)。"
        if mode == PumpedHydroMode.GEN and gen.energy_mws <= 0.0:
            return False, "ダムが空のため発電できません。"
        if mode == PumpedHydroMode.PUMP and gen.energy_mws >= gen.max_energy_mws:
            return False, "ダムが満タンのため揚水できません。"

        gen.pumped_mode = mode
        if mode == PumpedHydroMode.GEN:
            desired = gen.max_mw if target_mw is None else float(target_mw)
            gen.target_mw = clamp(desired, 5.0, gen.max_mw)
            detail = f"{mode.value} {gen.target_mw:.0f}MW"
        elif mode == PumpedHydroMode.PUMP:
            desired = gen.pump_max_mw if target_mw is None else float(target_mw)
            gen.target_mw = clamp(desired, 5.0, gen.pump_max_mw)
            detail = f"{mode.value} {gen.target_mw:.0f}MW"
        else:
            gen.target_mw = 0.0
            detail = mode.value

        gen.cooldown_remaining = self.get_command_cooldown_sec()
        self.add_log("INFO", f"{gen.name} 指令: {detail}")
        return True, f"モードを変更しました ({detail})。"

    def set_connection(self, obj_id: str, is_connected: bool) -> tuple[bool, str]:
        return self.batch_set_connections({obj_id: is_connected})

    def batch_set_connections(self, changes: dict[str, bool]) -> tuple[bool, str]:
        changed_count = 0
        for obj_id, desired in changes.items():
            if obj_id in self.state.generators:
                gen = self.state.generators[obj_id]
                if gen.is_connected != desired:
                    gen.is_connected = desired
                    line = self.state.power_lines.get(f"line_{gen.id}")
                    if line is not None:
                        line.is_connected = desired
                        if desired:
                            line.status = LineStatus.NORMAL
                            line.overheat_timer = 0.0
                        else:
                            line.status = LineStatus.DISCONNECTED
                    if not desired:
                        gen.current_mw = 0.0
                        gen.pump_mw = 0.0
                    changed_count += 1
            elif obj_id in self.state.loads:
                load = self.state.loads[obj_id]
                if load.is_connected != desired:
                    load.is_connected = desired
                    line = self.state.power_lines.get(f"line_{load.id}")
                    if line is not None:
                        line.is_connected = desired
                        if desired:
                            line.status = LineStatus.NORMAL
                            line.overheat_timer = 0.0
                        else:
                            line.status = LineStatus.DISCONNECTED
                    if not desired:
                        load.current_mw = 0.0
                        load.disconnect_count += 1
                        self.state.total_load_disconnects += 1
                    changed_count += 1
            else:
                return False, f"不明な設備ID: {obj_id}"

        if changed_count > 0:
            self.add_log("INFO", f"系統開閉盤: {changed_count}件の接続状態を変更しました。")
        return True, f"{changed_count}件を変更しました。"

    def preview_connections(self, changes: dict[str, bool]) -> dict[str, float]:
        """Estimate total supply, load, and net balance after hypothetical connection changes."""
        event_load_mult, event_hydro_mult, _ = self._active_multipliers()
        pred_gen = 0.0
        pred_pump = 0.0
        for gid, gen in self.state.generators.items():
            conn = changes.get(gid, gen.is_connected)
            if not conn or gen.is_under_construction or gen.is_faulted:
                continue
            if gen.is_connected:
                pred_gen += gen.current_mw
                pred_pump += gen.pump_mw
            else:
                # Estimate output if reconnected right now
                if gen.gen_type == GeneratorType.HYDRO:
                    w = self.config.weather_multipliers[self.state.weather]["hydro"]
                    pred_gen += gen.max_mw * w * event_hydro_mult
                elif gen.gen_type == GeneratorType.SOLAR:
                    from core.controllers import calc_solar_factor

                    w = self.config.weather_multipliers[self.state.weather]["solar"]
                    pred_gen += gen.max_mw * calc_solar_factor(self.state.hour) * w
                elif gen.gen_type in (
                    GeneratorType.THERMAL,
                    GeneratorType.ADVANCED_THERMAL,
                ):
                    pred_gen += gen.base_mw
                elif gen.gen_type == GeneratorType.PUMPED_HYDRO:
                    if gen.pumped_mode == PumpedHydroMode.GEN and gen.energy_mws > 0.0:
                        pred_gen += gen.target_mw if gen.target_mw > 0.0 else gen.max_mw
                    elif (
                        gen.pumped_mode == PumpedHydroMode.PUMP
                        and gen.energy_mws < gen.max_energy_mws
                    ):
                        pred_pump += gen.target_mw if gen.target_mw > 0.0 else gen.pump_max_mw

        if self.state.emergency_help_remaining > 0.0:
            pred_gen += self.config.emergency_help.power_mw

        pred_customer_load = 0.0
        c_time = (
            interpolate_curve(self.state.hour, self.config.demand_curve)
            if self.state.enable_day_night_curve
            else 1.0
        )
        for lid, ld in self.state.loads.items():
            conn = changes.get(lid, ld.is_connected)
            if not conn:
                continue
            if ld.is_connected:
                pred_customer_load += ld.current_mw
            else:
                pred_customer_load += ld.base_mw * c_time * event_load_mult

        pred_load = pred_customer_load + pred_pump
        return {
            "total_gen_mw": pred_gen,
            "total_load_mw": pred_load,
            "net_power_mw": pred_gen - pred_load,
        }

    def build_generator(
        self,
        gen_type: GeneratorType,
        slot_id: str,
    ) -> tuple[bool, str]:
        if gen_type not in self.state.available_generators:
            return False, "このステージでは建設できない設備です。"
        slot = self.state.build_slots.get(slot_id)
        if slot is None:
            return False, "建設スロットが見つかりません。"
        if slot.occupied_by is not None:
            return False, "このスロットにはすでに発電所があります。"

        spec = self.config.generators[gen_type]
        if self.state.money < spec.cost:
            return False, f"資金が不足しています (必要: ¥{spec.cost:,})。"

        self.state.money -= spec.cost
        gen_id = f"gen_new_{self.state.next_gen_seq}"
        self.state.next_gen_seq += 1

        initial_mw = (
            spec.min_mw
            if gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL)
            else 0.0
        )
        energy_mws = (
            spec.max_energy_mws * spec.initial_energy_ratio
            if gen_type == GeneratorType.PUMPED_HYDRO
            else 0.0
        )

        new_gen = Generator(
            id=gen_id,
            name=f"{spec.short_name}{self.state.next_gen_seq - 1}号",
            gen_type=gen_type,
            substation_id=slot.substation_id,
            x=slot.x,
            y=slot.y,
            max_mw=spec.max_mw,
            min_mw=spec.min_mw,
            ramp_rate=spec.ramp_rate,
            is_sync=spec.is_sync,
            line_capacity=spec.default_line_capacity,
            base_mw=initial_mw,
            target_mw=initial_mw,
            current_mw=0.0,
            is_connected=True,
            gf_enabled=(gen_type == GeneratorType.ADVANCED_THERMAL),
            pumped_mode=PumpedHydroMode.STOP,
            energy_mws=energy_mws,
            max_energy_mws=spec.max_energy_mws,
            pump_max_mw=spec.pump_max_mw,
            pump_efficiency=spec.pump_efficiency,
            construction_remaining=spec.build_time,
            construction_total=spec.build_time,
        )
        slot.occupied_by = gen_id
        self.state.generators[gen_id] = new_gen
        line_id = f"line_{gen_id}"
        self.state.power_lines[line_id] = PowerLine(
            id=line_id,
            from_id=gen_id,
            to_id=new_gen.substation_id,
            kind="gen",
            capacity_mw=new_gen.line_capacity,
            is_connected=True,
        )
        self.add_log(
            "INFO",
            f"{new_gen.name} の建設を開始しました (工期 {spec.build_time:.0f}秒)。",
        )
        return True, f"{new_gen.name} を着工しました。"

    def purchase_upgrade(self, upgrade_type: UpgradeType) -> tuple[bool, str]:
        if upgrade_type not in self.state.available_upgrades:
            return False, "このステージでは購入できないアップグレードです。"
        if upgrade_type in self.state.upgrades:
            return False, "すでに取得済みです。"
        spec = self.config.upgrades[upgrade_type]
        if self.state.money < spec.cost:
            return False, f"資金が不足しています (必要: ¥{spec.cost:,})。"

        self.state.money -= spec.cost
        self.state.upgrades.add(upgrade_type)
        self.add_log("INFO", f"アップグレード取得: {spec.name}")
        return True, f"{spec.name} を導入しました。"

    def activate_emergency_help(self) -> tuple[bool, str]:
        if not self.state.enable_emergency_help:
            return False, "このステージでは緊急ヘルプ電力を使用できません。"
        if self.state.emergency_help_remaining > 0.0:
            return False, "緊急ヘルプ電力はすでに稼働中です。"
        if self.state.emergency_help_cooldown > 0.0:
            return (
                False,
                f"クールダウン中です ({self.state.emergency_help_cooldown:.1f}秒)。",
            )
        eh = self.config.emergency_help
        if self.state.money < eh.cost:
            return False, f"資金が不足しています (必要: ¥{eh.cost:,})。"

        self.state.money -= eh.cost
        self.state.emergency_help_remaining = eh.duration_sec
        self.add_log(
            "WARN",
            f"緊急ヘルプ電力を要請！+{eh.power_mw:.0f}MW ({eh.duration_sec:.0f}秒間)",
        )
        return True, "緊急ヘルプ電力を受電開始しました。"

    def evaluate_result(self) -> ResultEvaluation:
        return calc_result_evaluation(self.state, self.config)
