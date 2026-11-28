"""JSON data loader and validator for Power Grid Simulator v2.0."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from core.models import (
    BuildSlot,
    DifficultySpec,
    EmergencyHelpSpec,
    EventType,
    Generator,
    GeneratorSpec,
    GeneratorType,
    Load,
    PowerLine,
    PumpedHydroMode,
    RankSpec,
    ScheduledEvent,
    SimConfig,
    SimulationState,
    StageDefinition,
    Substation,
    UpgradeSpec,
    UpgradeType,
    WeatherType,
)

def _resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


DEFAULT_DATA_DIR = _resolve_base_dir() / "data"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Required data file not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def load_config(data_dir: Path | str = DEFAULT_DATA_DIR) -> SimConfig:
    data_path = Path(data_dir)
    raw = _read_json(data_path / "config.json")

    sim = raw["simulation"]
    eh = raw["emergency_help"]
    emergency_help = EmergencyHelpSpec(
        cost=int(eh["cost"]),
        power_mw=float(eh["power_mw"]),
        duration_sec=float(eh["duration_sec"]),
        cooldown_sec=float(eh["cooldown_sec"]),
    )

    weather_multipliers: dict[WeatherType, dict[str, float]] = {}
    for w_key, w_vals in raw["weather_multipliers"].items():
        w_enum = WeatherType(w_key)
        weather_multipliers[w_enum] = {
            "hydro": float(w_vals["hydro"]),
            "solar": float(w_vals["solar"]),
        }

    demand_curve = [(float(h), float(v)) for h, v in raw["demand_curve"]]
    price_curve = [(float(h), float(v)) for h, v in raw["price_curve"]]
    if len(demand_curve) < 2 or len(price_curve) < 2:
        raise ValueError("demand_curve and price_curve must have at least 2 points")

    generators: dict[GeneratorType, GeneratorSpec] = {}
    for g_key, g_raw in raw["generators"].items():
        g_type = GeneratorType(g_key)
        generators[g_type] = GeneratorSpec(
            gen_type=g_type,
            name=str(g_raw["name"]),
            short_name=str(g_raw["short_name"]),
            max_mw=float(g_raw["max_mw"]),
            min_mw=float(g_raw["min_mw"]),
            ramp_rate=float(g_raw["ramp_rate"]),
            cost=int(g_raw["cost"]),
            build_time=float(g_raw["build_time"]),
            default_line_capacity=float(g_raw["default_line_capacity"]),
            is_sync=bool(g_raw["is_sync"]),
            gf_gain=float(g_raw.get("gf_gain", 0.0)),
            gf_limit=float(g_raw.get("gf_limit", 0.0)),
            gf_deadband=float(g_raw.get("gf_deadband", 0.02)),
            lfc_gain=float(g_raw.get("lfc_gain", 0.0)),
            pump_max_mw=float(g_raw.get("pump_max_mw", 0.0)),
            max_energy_mws=float(g_raw.get("max_energy_mws", 0.0)),
            initial_energy_ratio=float(g_raw.get("initial_energy_ratio", 0.5)),
            pump_efficiency=float(g_raw.get("pump_efficiency", 0.80)),
        )

    upgrades: dict[UpgradeType, UpgradeSpec] = {}
    for u_key, u_raw in raw["upgrades"].items():
        u_type = UpgradeType(u_key)
        upgrades[u_type] = UpgradeSpec(
            upgrade_type=u_type,
            name=str(u_raw["name"]),
            description=str(u_raw["description"]),
            cost=int(u_raw["cost"]),
            warning_lead_sec=(
                float(u_raw["warning_lead_sec"])
                if "warning_lead_sec" in u_raw
                else None
            ),
            capacity_multiplier=(
                float(u_raw["capacity_multiplier"])
                if "capacity_multiplier" in u_raw
                else None
            ),
            cooldown_multiplier=(
                float(u_raw["cooldown_multiplier"])
                if "cooldown_multiplier" in u_raw
                else None
            ),
        )

    difficulties: dict[str, DifficultySpec] = {}
    for d_key, d_raw in raw["difficulties"].items():
        difficulties[d_key] = DifficultySpec(
            id=d_key,
            name=str(d_raw["name"]),
            freq_tolerance=float(d_raw["freq_tolerance"]),
            max_violation_sec=float(d_raw["max_violation_sec"]),
            start_money=int(d_raw["start_money"]),
        )

    ranks = [
        RankSpec(
            rank=str(r["rank"]),
            min_score=int(r["min_score"]),
            title=str(r["title"]),
        )
        for r in raw["ranks"]
    ]
    ranks.sort(key=lambda r: r.min_score, reverse=True)

    return SimConfig(
        fps=int(sim["fps"]),
        day_duration_sec=float(sim["day_duration_sec"]),
        nominal_freq=float(sim["nominal_freq"]),
        min_freq=float(sim["min_freq"]),
        max_freq=float(sim["max_freq"]),
        min_inertia=float(sim["min_inertia"]),
        inertia_factor=float(sim["inertia_factor"]),
        damping_factor=float(sim["damping_factor"]),
        violation_recovery_rate=float(sim["violation_recovery_rate"]),
        overheat_trip_sec=float(sim["overheat_trip_sec"]),
        tie_line_trip_duration_sec=float(sim["tie_line_trip_duration_sec"]),
        line_warning_ratio=float(sim["line_warning_ratio"]),
        line_overload_ratio=float(sim["line_overload_ratio"]),
        base_price_per_mw_sec=float(sim["base_price_per_mw_sec"]),
        command_cooldown_sec=float(sim["command_cooldown_sec"]),
        default_warning_lead_sec=float(sim["default_warning_lead_sec"]),
        stable_freq_band=float(sim["stable_freq_band"]),
        trend_history_sec=float(sim["trend_history_sec"]),
        trend_sample_interval_sec=float(sim["trend_sample_interval_sec"]),
        load_noise_amplitude=float(sim["load_noise_amplitude"]),
        emergency_help=emergency_help,
        weather_multipliers=weather_multipliers,
        demand_curve=demand_curve,
        price_curve=price_curve,
        generators=generators,
        upgrades=upgrades,
        difficulties=difficulties,
        ranks=ranks,
    )


def load_scenarios(data_dir: Path | str = DEFAULT_DATA_DIR) -> dict[str, dict[str, Any]]:
    data_path = Path(data_dir)
    raw = _read_json(data_path / "scenarios.json")
    templates = raw.get("templates", {})
    if not isinstance(templates, dict):
        raise ValueError("scenarios.json 'templates' must be an object")
    # Validate event_type values
    for tid, tmpl in templates.items():
        EventType(tmpl["event_type"])
    return templates


def load_endless_pool(data_dir: Path | str = DEFAULT_DATA_DIR) -> list[dict[str, Any]]:
    data_path = Path(data_dir)
    raw = _read_json(data_path / "scenarios.json")
    pool = raw.get("endless_pool", [])
    if not isinstance(pool, list):
        raise ValueError("scenarios.json 'endless_pool' must be a list")
    return list(pool)


def _parse_stage_definition(s: dict[str, Any]) -> StageDefinition:
    stage_id = str(s["id"])
    sub_ids = {str(sub["id"]) for sub in s["substations"]}
    if not sub_ids:
        raise ValueError(f"Stage '{stage_id}' must define at least one substation")

    for g in s["generators"]:
        GeneratorType(g["gen_type"])
        if g["substation_id"] not in sub_ids:
            raise ValueError(
                f"Generator '{g['id']}' references unknown substation '{g['substation_id']}'"
            )

    for ld in s["loads"]:
        if ld["substation_id"] not in sub_ids:
            raise ValueError(
                f"Load '{ld['id']}' references unknown substation '{ld['substation_id']}'"
            )

    for tl in s.get("tie_lines", []):
        if tl["from_substation"] not in sub_ids or tl["to_substation"] not in sub_ids:
            raise ValueError(f"Tie line '{tl['id']}' references unknown substation")

    return StageDefinition(
        id=stage_id,
        number=int(s["number"]),
        title=str(s["title"]),
        subtitle=str(s.get("subtitle", "")),
        target_days=int(s["target_days"]),
        start_hour=float(s.get("start_hour", 6.0)),
        start_weather=WeatherType(s.get("start_weather", "sunny")),
        start_money=int(s["start_money"]),
        freq_tolerance=float(s["freq_tolerance"]),
        max_violation_sec=float(s["max_violation_sec"]),
        target_revenue=int(s["target_revenue"]),
        enable_day_night_curve=bool(s.get("enable_day_night_curve", True)),
        available_generators=[GeneratorType(g) for g in s["available_generators"]],
        available_upgrades=[UpgradeType(u) for u in s.get("available_upgrades", [])],
        enable_emergency_help=bool(s.get("enable_emergency_help", False)),
        substations=list(s["substations"]),
        tie_lines=list(s.get("tie_lines", [])),
        generators=list(s["generators"]),
        loads=list(s["loads"]),
        build_slots=list(s.get("build_slots", [])),
        events=list(s.get("events", [])),
        is_endless=bool(s.get("is_endless", False)),
    )


def load_stages(data_dir: Path | str = DEFAULT_DATA_DIR) -> dict[str, StageDefinition]:
    data_path = Path(data_dir)
    raw = _read_json(data_path / "stages.json")
    stages_raw = raw.get("stages", [])
    if not isinstance(stages_raw, list) or not stages_raw:
        raise ValueError("stages.json must contain a non-empty 'stages' list")

    result: dict[str, StageDefinition] = {}
    for s in stages_raw:
        stage = _parse_stage_definition(s)
        result[stage.id] = stage
    return result


def load_endless_stage(
    difficulty_id: str,
    config: SimConfig,
    data_dir: Path | str = DEFAULT_DATA_DIR,
) -> StageDefinition:
    if difficulty_id not in config.difficulties:
        raise ValueError(f"Unknown difficulty_id: '{difficulty_id}'")
    data_path = Path(data_dir)
    raw = _read_json(data_path / "stages.json")
    endless_raw = raw.get("endless")
    if not isinstance(endless_raw, dict):
        raise ValueError("stages.json must define 'endless' object")
    diff = config.difficulties[difficulty_id]
    merged = dict(endless_raw)
    merged["id"] = f"endless_{difficulty_id}"
    merged["title"] = f"{endless_raw['title']} ({diff.name})"
    merged["freq_tolerance"] = diff.freq_tolerance
    merged["max_violation_sec"] = diff.max_violation_sec
    merged["start_money"] = diff.start_money
    merged["is_endless"] = True
    return _parse_stage_definition(merged)


def build_initial_state(
    stage: StageDefinition,
    config: SimConfig,
    scenarios: dict[str, dict[str, Any]],
) -> SimulationState:
    """Create a fresh SimulationState from a StageDefinition and SimConfig."""
    sec_per_hour = config.day_duration_sec / 24.0
    start_offset_sec = (stage.start_hour % 24.0) * sec_per_hour

    state = SimulationState(
        stage_id=stage.id,
        stage_title=stage.title,
        target_days=stage.target_days,
        target_revenue=stage.target_revenue,
        is_endless=stage.is_endless,
        enable_day_night_curve=stage.enable_day_night_curve,
        enable_emergency_help=stage.enable_emergency_help,
        available_generators=list(stage.available_generators),
        available_upgrades=list(stage.available_upgrades),
        elapsed_sec=0.0,
        start_hour_offset_sec=start_offset_sec,
        day=1,
        hour=stage.start_hour % 24.0,
        weather=stage.start_weather,
        frequency=config.nominal_freq,
        freq_tolerance=stage.freq_tolerance,
        max_violation_sec=stage.max_violation_sec,
        money=float(stage.start_money),
        total_revenue=0.0,
    )

    for sub in stage.substations:
        sub_obj = Substation(
            id=str(sub["id"]),
            name=str(sub["name"]),
            x=int(sub["x"]),
            y=int(sub["y"]),
        )
        state.substations[sub_obj.id] = sub_obj

    for slot in stage.build_slots:
        slot_obj = BuildSlot(
            id=str(slot["id"]),
            substation_id=str(slot["substation_id"]),
            x=int(slot["x"]),
            y=int(slot["y"]),
        )
        state.build_slots[slot_obj.id] = slot_obj

    for g_raw in stage.generators:
        g_type = GeneratorType(g_raw["gen_type"])
        spec = config.generators[g_type]
        initial_mw = float(g_raw.get("initial_mw", 0.0))
        if g_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
            initial_mw = max(spec.min_mw, min(spec.max_mw, initial_mw))
        elif g_type == GeneratorType.HYDRO:
            w_mult = config.weather_multipliers[state.weather]["hydro"]
            initial_mw = spec.max_mw * w_mult
        elif g_type == GeneratorType.SOLAR:
            initial_mw = 0.0
        elif g_type == GeneratorType.PUMPED_HYDRO:
            initial_mw = 0.0

        energy_mws = (
            spec.max_energy_mws * float(g_raw.get("initial_energy_ratio", spec.initial_energy_ratio))
            if g_type == GeneratorType.PUMPED_HYDRO
            else 0.0
        )

        gen = Generator(
            id=str(g_raw["id"]),
            name=str(g_raw["name"]),
            gen_type=g_type,
            substation_id=str(g_raw["substation_id"]),
            x=int(g_raw["x"]),
            y=int(g_raw["y"]),
            max_mw=float(g_raw.get("max_mw", spec.max_mw)),
            min_mw=float(g_raw.get("min_mw", spec.min_mw)),
            ramp_rate=float(g_raw.get("ramp_rate", spec.ramp_rate)),
            is_sync=spec.is_sync,
            line_capacity=float(g_raw.get("line_capacity", spec.default_line_capacity)),
            base_mw=initial_mw,
            target_mw=initial_mw,
            current_mw=initial_mw if bool(g_raw.get("is_connected", True)) else 0.0,
            is_connected=bool(g_raw.get("is_connected", True)),
            gf_enabled=bool(g_raw.get("gf_enabled", False)),
            pumped_mode=PumpedHydroMode(g_raw.get("pumped_mode", "STOP")),
            energy_mws=energy_mws,
            max_energy_mws=spec.max_energy_mws,
            pump_max_mw=spec.pump_max_mw,
            pump_efficiency=spec.pump_efficiency,
        )
        state.generators[gen.id] = gen
        line_id = f"line_{gen.id}"
        state.power_lines[line_id] = PowerLine(
            id=line_id,
            from_id=gen.id,
            to_id=gen.substation_id,
            kind="gen",
            capacity_mw=gen.line_capacity,
            is_connected=gen.is_connected,
        )

    for idx, l_raw in enumerate(stage.loads):
        phase = float(l_raw.get("noise_phase", (idx + 1) * math.pi / 3.0))
        load = Load(
            id=str(l_raw["id"]),
            name=str(l_raw["name"]),
            substation_id=str(l_raw["substation_id"]),
            x=int(l_raw["x"]),
            y=int(l_raw["y"]),
            base_mw=float(l_raw["base_mw"]),
            line_capacity=float(l_raw["line_capacity"]),
            current_mw=float(l_raw["base_mw"]) if bool(l_raw.get("is_connected", True)) else 0.0,
            is_connected=bool(l_raw.get("is_connected", True)),
            noise_phase=phase,
        )
        state.loads[load.id] = load
        line_id = f"line_{load.id}"
        state.power_lines[line_id] = PowerLine(
            id=line_id,
            from_id=load.substation_id,
            to_id=load.id,
            kind="load",
            capacity_mw=load.line_capacity,
            is_connected=load.is_connected,
        )

    for tl_raw in stage.tie_lines:
        tl_id = str(tl_raw["id"])
        state.power_lines[tl_id] = PowerLine(
            id=tl_id,
            from_id=str(tl_raw["from_substation"]),
            to_id=str(tl_raw["to_substation"]),
            kind="tie",
            capacity_mw=float(tl_raw["capacity_mw"]),
            is_connected=True,
        )

    for ev_raw in stage.events:
        if "template" in ev_raw:
            tmpl_id = str(ev_raw["template"])
            if tmpl_id not in scenarios:
                raise ValueError(f"Unknown scenario template '{tmpl_id}' in stage '{stage.id}'")
            tmpl = scenarios[tmpl_id]
            event_type = EventType(tmpl["event_type"])
            title = str(ev_raw.get("title", tmpl["title"]))
            description = str(ev_raw.get("description", tmpl["description"]))
            params = dict(tmpl.get("params", {}))
            params.update(ev_raw.get("params", {}))
        else:
            event_type = EventType(ev_raw["event_type"])
            title = str(ev_raw["title"])
            description = str(ev_raw.get("description", ""))
            params = dict(ev_raw.get("params", {}))

        state.scheduled_events.append(
            ScheduledEvent(
                id=str(ev_raw["id"]),
                trigger_sec=float(ev_raw["trigger_sec"]),
                duration_sec=float(ev_raw.get("duration_sec", 0.0)),
                event_type=event_type,
                title=title,
                description=description,
                params=params,
            )
        )

    state.scheduled_events.sort(key=lambda e: e.trigger_sec)
    return state
