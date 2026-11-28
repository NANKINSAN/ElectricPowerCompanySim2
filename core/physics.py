"""Grid physics: frequency dynamics, power flow, line overheating, and result scoring."""

from __future__ import annotations

from typing import Any, Iterable

from core.controllers import clamp
from core.models import (
    Generator,
    LineStatus,
    ResultEvaluation,
    SimConfig,
    SimulationState,
    UpgradeType,
)


def calc_system_inertia(
    generators: Iterable[Generator],
    config: SimConfig,
) -> float:
    """Calculate system inertia H = max(min_inertia, sum(sync_max_mw))."""
    c_sync = sum(
        g.max_mw for g in generators if g.is_sync and g.is_operational
    )
    return max(config.min_inertia, c_sync)


def step_frequency(
    current_freq: float,
    total_gen_mw: float,
    total_load_mw: float,
    inertia: float,
    dt: float,
    config: SimConfig,
) -> float:
    """Update grid frequency according to 02_SIMULATION_MATH.md section 4.2."""
    delta_p = total_gen_mw - total_load_mw
    df_dt = (
        delta_p / (inertia * config.inertia_factor)
        - config.damping_factor * (current_freq - config.nominal_freq)
    )
    next_freq = current_freq + df_dt * dt
    return clamp(next_freq, config.min_freq, config.max_freq)


def update_violation_timer(
    violation_timer: float,
    freq: float,
    freq_tolerance: float,
    dt: float,
    config: SimConfig,
) -> float:
    """Update blackout grace timer based on frequency deviation."""
    if abs(freq - config.nominal_freq) > freq_tolerance:
        return violation_timer + dt
    return max(0.0, violation_timer - dt * config.violation_recovery_rate)


def _effective_capacity(base_capacity: float, state: SimulationState, config: SimConfig) -> float:
    if UpgradeType.COOLING in state.upgrades:
        mult = config.upgrades[UpgradeType.COOLING].capacity_multiplier or 1.3
        return base_capacity * mult
    return base_capacity


def update_power_lines(
    state: SimulationState,
    dt: float,
    config: SimConfig,
) -> list[dict[str, Any]]:
    """Compute O(N) power flows, overheating timers, and automatic trips.

    Returns a list of trip event descriptors for logging / UI notification.
    """
    trips: list[dict[str, Any]] = []

    # Pre-compute net surplus per substation for tie-line calculations
    area_surplus: dict[str, float] = {sub_id: 0.0 for sub_id in state.substations}
    for gen in state.generators.values():
        if gen.is_operational and gen.substation_id in area_surplus:
            area_surplus[gen.substation_id] += gen.current_mw - gen.pump_mw
    for load in state.loads.values():
        if load.is_connected and load.substation_id in area_surplus:
            area_surplus[load.substation_id] -= load.current_mw

    for line in state.power_lines.values():
        eff_cap = max(1e-6, _effective_capacity(line.capacity_mw, state, config))

        if line.kind == "gen":
            gen = state.generators.get(line.from_id)
            if gen is None:
                continue
            line.is_connected = gen.is_connected
            if not gen.is_operational:
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = max(0.0, line.overheat_timer - dt * 1.5)
                if line.status != LineStatus.TRIPPED or gen.is_connected:
                    line.status = (
                        LineStatus.DISCONNECTED
                        if not gen.is_connected
                        else LineStatus.NORMAL
                    )
                continue

            # Positive flow: generator -> substation; negative flow: substation -> generator (pumping)
            line.flow_mw = gen.current_mw if gen.current_mw > 0.0 else -gen.pump_mw
            line.load_ratio = abs(line.flow_mw) / eff_cap
            _update_line_thermal_state(line, dt, config)

            if line.overheat_timer >= config.overheat_trip_sec:
                gen.is_connected = False
                gen.current_mw = 0.0
                gen.pump_mw = 0.0
                line.is_connected = False
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = 0.0
                line.status = LineStatus.TRIPPED
                trips.append(
                    {
                        "line_id": line.id,
                        "kind": "gen",
                        "target_id": gen.id,
                        "target_name": gen.name,
                    }
                )

        elif line.kind == "load":
            load = state.loads.get(line.to_id)
            if load is None:
                continue
            line.is_connected = load.is_connected
            if not load.is_connected:
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = max(0.0, line.overheat_timer - dt * 1.5)
                if line.status != LineStatus.TRIPPED:
                    line.status = LineStatus.DISCONNECTED
                continue

            line.flow_mw = load.current_mw
            line.load_ratio = abs(line.flow_mw) / eff_cap
            _update_line_thermal_state(line, dt, config)

            if line.overheat_timer >= config.overheat_trip_sec:
                load.is_connected = False
                load.current_mw = 0.0
                load.disconnect_count += 1
                state.total_load_disconnects += 1
                line.is_connected = False
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = 0.0
                line.status = LineStatus.TRIPPED
                trips.append(
                    {
                        "line_id": line.id,
                        "kind": "load",
                        "target_id": load.id,
                        "target_name": load.name,
                    }
                )

        elif line.kind == "tie":
            if line.trip_remaining > 0.0:
                line.trip_remaining = max(0.0, line.trip_remaining - dt)
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                if line.trip_remaining <= 0.0:
                    line.is_connected = True
                    line.status = LineStatus.NORMAL
                else:
                    line.is_connected = False
                    line.status = LineStatus.TRIPPED
                continue

            if not line.is_connected:
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = max(0.0, line.overheat_timer - dt * 1.5)
                line.status = LineStatus.DISCONNECTED
                continue

            s_a = area_surplus.get(line.from_id, 0.0)
            s_b = area_surplus.get(line.to_id, 0.0)
            line.flow_mw = (s_a - s_b) / 2.0
            line.load_ratio = abs(line.flow_mw) / eff_cap
            _update_line_thermal_state(line, dt, config)

            if line.overheat_timer >= config.overheat_trip_sec:
                # Overloaded side is the deficit area receiving power
                deficit_sub_id = line.to_id if line.flow_mw >= 0.0 else line.from_id
                candidates = [
                    ld
                    for ld in state.loads.values()
                    if ld.substation_id == deficit_sub_id and ld.is_connected
                ]
                shed_load = (
                    max(candidates, key=lambda ld: ld.current_mw)
                    if candidates
                    else None
                )
                if shed_load is not None:
                    shed_load.is_connected = False
                    shed_load.current_mw = 0.0
                    shed_load.disconnect_count += 1
                    state.total_load_disconnects += 1
                    shed_line = state.power_lines.get(f"line_{shed_load.id}")
                    if shed_line is not None:
                        shed_line.is_connected = False
                        shed_line.flow_mw = 0.0
                        shed_line.load_ratio = 0.0
                        shed_line.status = LineStatus.TRIPPED

                line.is_connected = False
                line.trip_remaining = config.tie_line_trip_duration_sec
                line.flow_mw = 0.0
                line.load_ratio = 0.0
                line.overheat_timer = 0.0
                line.status = LineStatus.TRIPPED
                trips.append(
                    {
                        "line_id": line.id,
                        "kind": "tie",
                        "deficit_substation": deficit_sub_id,
                        "shed_load_id": shed_load.id if shed_load else None,
                        "shed_load_name": shed_load.name if shed_load else None,
                    }
                )

    return trips


def _update_line_thermal_state(line, dt: float, config: SimConfig) -> None:
    if line.load_ratio > config.line_overload_ratio:
        line.status = LineStatus.OVERLOAD
        line.overheat_timer += dt
    elif line.load_ratio >= config.line_warning_ratio:
        line.status = LineStatus.WARNING
        line.overheat_timer = max(0.0, line.overheat_timer - dt * 0.5)
    else:
        line.status = LineStatus.NORMAL
        line.overheat_timer = max(0.0, line.overheat_timer - dt * 1.5)


def calc_result_evaluation(
    state: SimulationState,
    config: SimConfig,
) -> ResultEvaluation:
    """Calculate final score (0..100) and rank according to 02_SIMULATION_MATH.md 6.3."""
    if state.elapsed_sec > 0.0:
        freq_keep_ratio = clamp(state.stable_time_sec / state.elapsed_sec, 0.0, 1.0)
    else:
        freq_keep_ratio = 1.0
    freq_score = freq_keep_ratio * 50.0

    if state.target_revenue > 0:
        rev_ratio = min(1.0, state.total_revenue / float(state.target_revenue))
    else:
        rev_ratio = 1.0
    revenue_score = rev_ratio * 30.0

    if state.total_load_disconnects == 0:
        no_blackout_score = 20.0
    elif state.total_load_disconnects <= 2:
        no_blackout_score = 10.0
    else:
        no_blackout_score = 0.0

    total_score = int(round(freq_score + revenue_score + no_blackout_score))

    matched_rank = config.ranks[-1]
    for r in config.ranks:
        if total_score >= r.min_score:
            matched_rank = r
            break

    return ResultEvaluation(
        total_score=total_score,
        freq_score=freq_score,
        revenue_score=revenue_score,
        no_blackout_score=no_blackout_score,
        freq_keep_ratio=freq_keep_ratio,
        total_revenue=state.total_revenue_int,
        load_disconnect_count=state.total_load_disconnects,
        rank=matched_rank.rank,
        title=matched_rank.title,
    )
