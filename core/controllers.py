"""Generator controllers, load curves, and time-of-day calculations (Pyxel-independent)."""

from __future__ import annotations

import math

from core.models import (
    Generator,
    GeneratorType,
    Load,
    PumpedHydroMode,
    SimConfig,
    WeatherType,
)


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def interpolate_curve(hour: float, points: list[tuple[float, float]]) -> float:
    """Linearly interpolate a 24-hour curve defined by sorted (hour, value) knots."""
    h = hour % 24.0
    if h <= points[0][0]:
        return points[0][1]
    for i in range(len(points) - 1):
        h0, v0 = points[i]
        h1, v1 = points[i + 1]
        if h0 <= h <= h1:
            if h1 == h0:
                return v1
            ratio = (h - h0) / (h1 - h0)
            return v0 + (v1 - v0) * ratio
    return points[-1][1]


def get_time_of_day(
    elapsed_sec: float,
    day_duration_sec: float,
    start_hour_offset_sec: float = 0.0,
) -> tuple[int, float]:
    """Return (day, hour_in_0_24)."""
    day = int(elapsed_sec // day_duration_sec) + 1
    sec_per_hour = day_duration_sec / 24.0
    clock_sec = (elapsed_sec + start_hour_offset_sec) % day_duration_sec
    hour = clock_sec / sec_per_hour
    return day, hour


def calc_solar_factor(hour: float) -> float:
    """Solar output curve S(t_hour) in [0.0, 1.0] for 06:00..18:00."""
    h = hour % 24.0
    if 6.0 <= h <= 18.0:
        return math.sin(math.pi * (h - 6.0) / 12.0)
    return 0.0


def calc_load_noise(elapsed_sec: float, phase: float, amplitude: float = 0.02) -> float:
    """Smooth low-frequency sine wave fluctuation bounded within [-amplitude, +amplitude]."""
    wave = (
        0.65 * math.sin(0.23 * elapsed_sec + phase)
        + 0.35 * math.sin(0.51 * elapsed_sec + 1.7 * phase)
    )
    return amplitude * wave


def update_generator(
    gen: Generator,
    dt: float,
    freq: float,
    hour: float,
    weather: WeatherType,
    config: SimConfig,
    lfc_active: bool = False,
    event_hydro_mult: float = 1.0,
) -> tuple[float, float]:
    """Advance a single generator by dt seconds and return (gen_mw, pump_mw)."""
    if gen.cooldown_remaining > 0.0:
        gen.cooldown_remaining = max(0.0, gen.cooldown_remaining - dt)
    if gen.construction_remaining > 0.0:
        gen.construction_remaining = max(0.0, gen.construction_remaining - dt)
    if gen.fault_remaining > 0.0:
        gen.fault_remaining = max(0.0, gen.fault_remaining - dt)

    if not gen.is_operational:
        gen.current_mw = 0.0
        gen.pump_mw = 0.0
        return 0.0, 0.0

    spec = config.generators[gen.gen_type]

    if gen.gen_type in (GeneratorType.THERMAL, GeneratorType.ADVANCED_THERMAL):
        e_f = config.nominal_freq - freq

        # LFC auto-adjusts target_mw for advanced_thermal with GF enabled
        if (
            gen.gen_type == GeneratorType.ADVANCED_THERMAL
            and gen.gf_enabled
            and lfc_active
        ):
            gen.target_mw = clamp(
                gen.target_mw + e_f * spec.lfc_gain * dt,
                gen.min_mw,
                gen.max_mw,
            )

        # Ramp base_mw toward target_mw
        step_delta = clamp(
            gen.target_mw - gen.base_mw,
            -gen.ramp_rate * dt,
            gen.ramp_rate * dt,
        )
        gen.base_mw = clamp(gen.base_mw + step_delta, gen.min_mw, gen.max_mw)

        # Governor-free (GF) proportional droop for advanced_thermal
        if gen.gen_type == GeneratorType.ADVANCED_THERMAL and gen.gf_enabled:
            if abs(e_f) < spec.gf_deadband:
                p_gf = 0.0
            else:
                p_gf = clamp(e_f * spec.gf_gain, -spec.gf_limit, spec.gf_limit)
            gen.current_mw = clamp(gen.base_mw + p_gf, gen.min_mw, gen.max_mw)
        else:
            gen.current_mw = gen.base_mw

        gen.pump_mw = 0.0
        return gen.current_mw, 0.0

    if gen.gen_type == GeneratorType.HYDRO:
        w_mult = config.weather_multipliers[weather]["hydro"]
        gen.current_mw = max(0.0, gen.max_mw * w_mult * event_hydro_mult)
        gen.base_mw = gen.current_mw
        gen.pump_mw = 0.0
        return gen.current_mw, 0.0

    if gen.gen_type == GeneratorType.SOLAR:
        w_mult = config.weather_multipliers[weather]["solar"]
        gen.current_mw = max(0.0, gen.max_mw * calc_solar_factor(hour) * w_mult)
        gen.base_mw = gen.current_mw
        gen.pump_mw = 0.0
        return gen.current_mw, 0.0

    if gen.gen_type == GeneratorType.PUMPED_HYDRO:
        # Guard against starting/continuing when empty or full
        if gen.pumped_mode == PumpedHydroMode.GEN and gen.energy_mws <= 0.0:
            gen.pumped_mode = PumpedHydroMode.STOP
            gen.base_mw = 0.0
        elif (
            gen.pumped_mode == PumpedHydroMode.PUMP
            and gen.energy_mws >= gen.max_energy_mws
        ):
            gen.pumped_mode = PumpedHydroMode.STOP
            gen.base_mw = 0.0

        if gen.pumped_mode == PumpedHydroMode.GEN:
            gen_tgt = gen.target_mw if gen.target_mw > 0.0 else gen.max_mw
            signed_target = clamp(gen_tgt, 0.0, gen.max_mw)
        elif gen.pumped_mode == PumpedHydroMode.PUMP:
            pump_tgt = gen.target_mw if gen.target_mw > 0.0 else gen.pump_max_mw
            signed_target = -clamp(pump_tgt, 0.0, gen.pump_max_mw)
        else:
            signed_target = 0.0

        step_delta = clamp(
            signed_target - gen.base_mw,
            -gen.ramp_rate * dt,
            gen.ramp_rate * dt,
        )
        gen.base_mw = clamp(gen.base_mw + step_delta, -gen.pump_max_mw, gen.max_mw)
        gen.current_mw = max(0.0, gen.base_mw)
        gen.pump_mw = max(0.0, -gen.base_mw)

        if gen.current_mw > 0.0:
            gen.energy_mws = max(0.0, gen.energy_mws - gen.current_mw * dt)
            if gen.energy_mws <= 0.0 and gen.pumped_mode == PumpedHydroMode.GEN:
                gen.energy_mws = 0.0
                gen.pumped_mode = PumpedHydroMode.STOP
                gen.base_mw = 0.0
                gen.current_mw = 0.0
        elif gen.pump_mw > 0.0:
            gen.energy_mws = min(
                gen.max_energy_mws,
                gen.energy_mws + gen.pump_mw * gen.pump_efficiency * dt,
            )
            if (
                gen.energy_mws >= gen.max_energy_mws
                and gen.pumped_mode == PumpedHydroMode.PUMP
            ):
                gen.energy_mws = gen.max_energy_mws
                gen.pumped_mode = PumpedHydroMode.STOP
                gen.base_mw = 0.0
                gen.pump_mw = 0.0

        return gen.current_mw, gen.pump_mw

    gen.current_mw = 0.0
    gen.pump_mw = 0.0
    return 0.0, 0.0


def update_load(
    load: Load,
    elapsed_sec: float,
    hour: float,
    config: SimConfig,
    event_load_mult: float = 1.0,
    enable_day_night_curve: bool = True,
    enable_noise: bool = True,
) -> float:
    """Compute and update a load's current MW demand."""
    if not load.is_connected:
        load.current_mw = 0.0
        return 0.0

    c_time = (
        interpolate_curve(hour, config.demand_curve)
        if enable_day_night_curve
        else 1.0
    )
    noise = (
        calc_load_noise(elapsed_sec, load.noise_phase, config.load_noise_amplitude)
        if enable_noise
        else 0.0
    )
    load.current_mw = max(0.0, load.base_mw * c_time * event_load_mult * (1.0 + noise))
    return load.current_mw
