"""Core data models for Power Grid Simulator v2.0 (Pyxel-independent)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class GeneratorType(str, Enum):
    THERMAL = "thermal"
    ADVANCED_THERMAL = "advanced_thermal"
    HYDRO = "hydro"
    SOLAR = "solar"
    PUMPED_HYDRO = "pumped_hydro"


class PumpedHydroMode(str, Enum):
    STOP = "STOP"
    GEN = "GEN"
    PUMP = "PUMP"


class WeatherType(str, Enum):
    SUNNY = "sunny"
    CLOUDY = "cloudy"
    RAIN = "rain"


class GameStatus(str, Enum):
    PLAYING = "PLAYING"
    STAGE_CLEAR = "STAGE_CLEAR"
    GAME_OVER = "GAME_OVER"


class UpgradeType(str, Enum):
    LFC = "lfc"
    RADAR = "radar"
    COOLING = "cooling"
    QUICK_CMD = "quick_cmd"


class LineStatus(str, Enum):
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    OVERLOAD = "OVERLOAD"
    TRIPPED = "TRIPPED"
    DISCONNECTED = "DISCONNECTED"


class EventType(str, Enum):
    WEATHER = "weather"
    LOAD_MULTIPLIER = "load_multiplier"
    HYDRO_MULTIPLIER = "hydro_multiplier"
    PRICE_MULTIPLIER = "price_multiplier"
    GEN_FAULT = "gen_fault"
    ADD_LOAD = "add_load"
    MESSAGE = "message"


@dataclass(frozen=True)
class GeneratorSpec:
    gen_type: GeneratorType
    name: str
    short_name: str
    max_mw: float
    min_mw: float
    ramp_rate: float
    cost: int
    build_time: float
    default_line_capacity: float
    is_sync: bool
    gf_gain: float = 0.0
    gf_limit: float = 0.0
    gf_deadband: float = 0.02
    lfc_gain: float = 0.0
    pump_max_mw: float = 0.0
    max_energy_mws: float = 0.0
    initial_energy_ratio: float = 0.5
    pump_efficiency: float = 0.80


@dataclass(frozen=True)
class UpgradeSpec:
    upgrade_type: UpgradeType
    name: str
    description: str
    cost: int
    warning_lead_sec: Optional[float] = None
    capacity_multiplier: Optional[float] = None
    cooldown_multiplier: Optional[float] = None


@dataclass(frozen=True)
class DifficultySpec:
    id: str
    name: str
    freq_tolerance: float
    max_violation_sec: float
    start_money: int


@dataclass(frozen=True)
class RankSpec:
    rank: str
    min_score: int
    title: str


@dataclass(frozen=True)
class EmergencyHelpSpec:
    cost: int
    power_mw: float
    duration_sec: float
    cooldown_sec: float


@dataclass(frozen=True)
class SimConfig:
    fps: int
    day_duration_sec: float
    nominal_freq: float
    min_freq: float
    max_freq: float
    min_inertia: float
    inertia_factor: float
    damping_factor: float
    violation_recovery_rate: float
    overheat_trip_sec: float
    tie_line_trip_duration_sec: float
    line_warning_ratio: float
    line_overload_ratio: float
    base_price_per_mw_sec: float
    command_cooldown_sec: float
    default_warning_lead_sec: float
    stable_freq_band: float
    trend_history_sec: float
    trend_sample_interval_sec: float
    load_noise_amplitude: float
    emergency_help: EmergencyHelpSpec
    weather_multipliers: dict[WeatherType, dict[str, float]]
    demand_curve: list[tuple[float, float]]
    price_curve: list[tuple[float, float]]
    generators: dict[GeneratorType, GeneratorSpec]
    upgrades: dict[UpgradeType, UpgradeSpec]
    difficulties: dict[str, DifficultySpec]
    ranks: list[RankSpec]


@dataclass
class Substation:
    id: str
    name: str
    x: int
    y: int


@dataclass
class BuildSlot:
    id: str
    substation_id: str
    x: int
    y: int
    occupied_by: Optional[str] = None


@dataclass
class Generator:
    id: str
    name: str
    gen_type: GeneratorType
    substation_id: str
    x: int
    y: int
    max_mw: float
    min_mw: float
    ramp_rate: float
    is_sync: bool
    line_capacity: float
    base_mw: float = 0.0
    target_mw: float = 0.0
    current_mw: float = 0.0
    pump_mw: float = 0.0
    is_connected: bool = True
    gf_enabled: bool = False
    pumped_mode: PumpedHydroMode = PumpedHydroMode.STOP
    energy_mws: float = 0.0
    max_energy_mws: float = 0.0
    pump_max_mw: float = 0.0
    pump_efficiency: float = 0.80
    construction_remaining: float = 0.0
    construction_total: float = 0.0
    fault_remaining: float = 0.0
    cooldown_remaining: float = 0.0

    @property
    def is_under_construction(self) -> bool:
        return self.construction_remaining > 0.0

    @property
    def is_faulted(self) -> bool:
        return self.fault_remaining > 0.0

    @property
    def is_operational(self) -> bool:
        return (
            self.is_connected
            and self.construction_remaining <= 0.0
            and self.fault_remaining <= 0.0
        )

    @property
    def energy_ratio(self) -> float:
        if self.max_energy_mws <= 0.0:
            return 0.0
        return max(0.0, min(1.0, self.energy_mws / self.max_energy_mws))


@dataclass
class Load:
    id: str
    name: str
    substation_id: str
    x: int
    y: int
    base_mw: float
    line_capacity: float
    current_mw: float = 0.0
    is_connected: bool = True
    noise_phase: float = 0.0
    disconnect_count: int = 0


@dataclass
class PowerLine:
    id: str
    from_id: str
    to_id: str
    kind: str  # "gen", "load", "tie"
    capacity_mw: float
    flow_mw: float = 0.0  # signed for tie (from -> to), positive for gen/load (or negative when pumping)
    load_ratio: float = 0.0
    status: LineStatus = LineStatus.NORMAL
    overheat_timer: float = 0.0
    trip_remaining: float = 0.0
    is_connected: bool = True


@dataclass
class ScheduledEvent:
    id: str
    trigger_sec: float
    duration_sec: float
    event_type: EventType
    title: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)
    announced: bool = False
    started: bool = False
    finished: bool = False


@dataclass
class ActiveEvent:
    id: str
    event_type: EventType
    title: str
    remaining_sec: float
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class LogEntry:
    elapsed_sec: float
    day: int
    hour: float
    level: str  # "INFO", "WARN", "ALERT", "EVENT"
    message: str


@dataclass
class TrendSample:
    elapsed_sec: float
    frequency: float
    total_gen: float
    total_load: float
    price_multiplier: float


@dataclass(frozen=True)
class ResultEvaluation:
    total_score: int
    freq_score: float
    revenue_score: float
    no_blackout_score: float
    freq_keep_ratio: float
    total_revenue: int
    load_disconnect_count: int
    rank: str
    title: str


@dataclass
class StageDefinition:
    id: str
    number: int
    title: str
    subtitle: str
    target_days: int
    start_hour: float
    start_weather: WeatherType
    start_money: int
    freq_tolerance: float
    max_violation_sec: float
    target_revenue: int
    enable_day_night_curve: bool
    available_generators: list[GeneratorType]
    available_upgrades: list[UpgradeType]
    enable_emergency_help: bool
    substations: list[dict[str, Any]]
    tie_lines: list[dict[str, Any]]
    generators: list[dict[str, Any]]
    loads: list[dict[str, Any]]
    build_slots: list[dict[str, Any]]
    events: list[dict[str, Any]]
    is_endless: bool = False


@dataclass
class SimulationState:
    stage_id: str
    stage_title: str
    target_days: int
    target_revenue: int
    is_endless: bool
    enable_day_night_curve: bool
    enable_emergency_help: bool
    available_generators: list[GeneratorType]
    available_upgrades: list[UpgradeType]

    elapsed_sec: float = 0.0
    start_hour_offset_sec: float = 0.0
    day: int = 1
    hour: float = 6.0
    weather: WeatherType = WeatherType.SUNNY
    status: GameStatus = GameStatus.PLAYING
    game_over_reason: str = ""
    paused: bool = False

    frequency: float = 60.0
    freq_tolerance: float = 0.50
    max_violation_sec: float = 5.0
    violation_timer: float = 0.0
    system_inertia: float = 80.0

    total_gen_mw: float = 0.0
    total_load_mw: float = 0.0
    net_power_mw: float = 0.0
    price_multiplier: float = 1.0

    money: float = 0.0
    total_revenue: float = 0.0

    emergency_help_remaining: float = 0.0
    emergency_help_cooldown: float = 0.0

    upgrades: set[UpgradeType] = field(default_factory=set)
    substations: dict[str, Substation] = field(default_factory=dict)
    generators: dict[str, Generator] = field(default_factory=dict)
    loads: dict[str, Load] = field(default_factory=dict)
    build_slots: dict[str, BuildSlot] = field(default_factory=dict)
    power_lines: dict[str, PowerLine] = field(default_factory=dict)

    scheduled_events: list[ScheduledEvent] = field(default_factory=list)
    active_events: list[ActiveEvent] = field(default_factory=list)
    logs: list[LogEntry] = field(default_factory=list)
    trend: list[TrendSample] = field(default_factory=list)
    last_trend_sample_sec: float = -999.0

    stable_time_sec: float = 0.0
    total_load_disconnects: int = 0
    next_gen_seq: int = 1

    @property
    def money_int(self) -> int:
        return int(self.money)

    @property
    def total_revenue_int(self) -> int:
        return int(self.total_revenue)
