"""Font loading, text measurement, alignment, and clipped drawing helpers."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import pyxel


def _resolve_assets_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


ASSETS_DIR = _resolve_assets_dir()
CANDIDATE_FONTS = ("misaki_gothic.bdf", "k8x12.bdf")

# Compact ASCII fallback map for common UI words when no Japanese BDF is installed
_ASCII_FALLBACK_MAP: dict[str, str] = {
    "電力運用シミュレータ": "POWER GRID SIM",
    "中央変電所": "CENTER SUB",
    "第1火力": "THERMAL 1",
    "山間水力": "HYDRO 1",
    "渓谷水力": "HYDRO 1",
    "黒部揚水ダム": "PUMPED 1",
    "高地揚水ダム": "PUMPED 1",
    "新型火力1号": "ADV-THM 1",
    "メガソーラー東": "SOLAR E",
    "中央タウン": "CENTER TOWN",
    "駅前商店街": "STATION ST",
    "北住宅地": "NORTH HOMES",
    "メトロシティ": "METRO CITY",
    "臨海工業団地": "BAY FACTORY",
    "商業モール": "MALL",
    "サンシャイン市": "SUNSHINE CTY",
    "ハイテクパーク": "HITECH PARK",
    "火力発電所": "THERMAL",
    "新型火力発電所": "ADV THERMAL",
    "水力発電所": "HYDRO",
    "太陽光発電所": "SOLAR",
    "揚水発電所": "PUMPED HYDRO",
    "街の明かりを守れ": "STAGE 1: PROTECT THE LIGHTS",
    "昼と夜の波に乗れ": "STAGE 2: DAY & NIGHT WAVE",
    "太陽が沈むとき": "STAGE 3: WHEN THE SUN SETS",
    "過熱する送電網": "STAGE 4: OVERHEATING GRID",
    "嵐と寒波の総力戦": "STAGE 5: STORM & COLD WAVE",
    "エンドレス・グリッド": "ENDLESS GRID",
    "西変電所": "WEST SUB",
    "東変電所": "EAST SUB",
    "西新型火力": "WEST ADV",
    "西渓谷水力": "WEST HYD",
    "西水力ダム": "WEST HYD",
    "西水力": "WEST HYD",
    "西揚水ダム": "WEST PMP",
    "東太陽光": "EAST SOL",
    "東メガソーラー": "EAST SOL",
    "東揚水ダム": "EAST PMP",
    "東火力1号": "EAST THM",
    "西住宅街": "WEST HOMES",
    "西メトロ": "WEST METRO",
    "西シティ": "WEST CITY",
    "東ビジネス街": "EAST BIZ",
    "東港湾工場": "EAST PORT",
    "東中央都市": "EAST METRO",
    "東重工エリア": "EAST IND",
    "東工業区": "EAST IND",
    "東DC": "EAST DC",
    "伝説の中央給電司令官": "LEGENDARY DISPATCHER",
    "熟練の系統マスター": "VETERAN GRID MASTER",
    "頼れる電力ディスパッチャー": "RELIABLE DISPATCHER",
    "見習い運用オペレーター": "TRAINEE OPERATOR",
    "初級": "EASY",
    "中級": "NORMAL",
    "上級": "HARD",
    "晴れ": "SUNNY",
    "くもり": "CLOUDY",
    "雨": "RAIN",
}


class FontRenderer:
    """Wraps pyxel.Font (BDF) with safe fallback to Pyxel built-in 4x6 ASCII font."""

    def __init__(self, assets_dir: Path | str = ASSETS_DIR) -> None:
        self.bdf_font: Optional[pyxel.Font] = None
        self.font_path: Optional[Path] = None
        self.char_h: int = 6
        self.ascii_w: int = 4
        self.wide_w: int = 8

        base = Path(assets_dir)
        for name in CANDIDATE_FONTS:
            candidate = base / name
            if candidate.exists():
                try:
                    self.bdf_font = pyxel.Font(str(candidate))
                    self.font_path = candidate
                    self.char_h = 12 if "12" in name else 8
                    self.ascii_w = 4 if self.char_h == 8 else 6
                    self.wide_w = 8
                    break
                except Exception:
                    self.bdf_font = None

    @property
    def has_bdf(self) -> bool:
        return self.bdf_font is not None

    def normalize(self, text: str) -> str:
        """Convert non-ASCII text cleanly if BDF font is unavailable."""
        if self.bdf_font is not None:
            return text
        out = text
        for jp, en in _ASCII_FALLBACK_MAP.items():
            if jp in out:
                out = out.replace(jp, en)
        # Replace remaining non-ASCII characters safely with '?' or drop
        cleaned = "".join(ch if 32 <= ord(ch) < 127 else "" for ch in out)
        return cleaned.strip() or "?"

    def text_width(self, text: str) -> int:
        s = self.normalize(text)
        if self.bdf_font is not None:
            try:
                return int(self.bdf_font.text_width(s))
            except Exception:
                pass
            return sum(self.ascii_w if ord(c) < 128 else self.wide_w for c in s)
        return len(s) * self.ascii_w

    def draw(self, x: int, y: int, text: str, col: int) -> None:
        s = self.normalize(text)
        if self.bdf_font is not None:
            pyxel.text(x, y, s, col, self.bdf_font)
        else:
            pyxel.text(x, y, s, col)

    def draw_center(self, cx: int, y: int, text: str, col: int) -> None:
        w = self.text_width(text)
        self.draw(int(cx - w // 2), y, text, col)

    def draw_right(self, right_x: int, y: int, text: str, col: int) -> None:
        w = self.text_width(text)
        self.draw(int(right_x - w), y, text, col)

    def draw_clipped(
        self,
        x: int,
        y: int,
        text: str,
        col: int,
        max_w: int,
    ) -> None:
        """Draw text truncated with '..' so it never exceeds max_w pixels."""
        if max_w <= 0:
            return
        s = self.normalize(text)
        if self.text_width(s) <= max_w:
            self.draw(x, y, s, col)
            return

        ellipsis = ".."
        ell_w = self.text_width(ellipsis)
        if max_w <= ell_w:
            return
        acc = ""
        for ch in s:
            if self.text_width(acc + ch) + ell_w > max_w:
                break
            acc += ch
        self.draw(x, y, acc + ellipsis, col)
