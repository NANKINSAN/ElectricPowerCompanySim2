"""Pyxel 4-channel sound effects and alarm controller."""

from __future__ import annotations

import pyxel


class SoundController:
    """Manages UI SE, breaker clicks, 2-stage warning alarms, and fanfare."""

    # Sound slot indices
    SND_CLICK = 0
    SND_SELECT = 1
    SND_SEND = 2
    SND_CANCEL = 3
    SND_ERROR = 4
    SND_BREAKER = 5
    SND_WARN_LOW = 6
    SND_WARN_HIGH = 7
    SND_EVENT = 8
    SND_GAMEOVER = 9
    SND_CLEAR = 10

    def __init__(self) -> None:
        self.muted: bool = False
        self._alarm_cooldown: int = 0
        self._setup_sounds()

    def _setup_sounds(self) -> None:
        # ch0: crisp UI feedback
        pyxel.sounds[self.SND_CLICK].set("c3", "p", "4", "f", 5)
        pyxel.sounds[self.SND_SELECT].set("e3g3", "p", "5", "f", 6)
        pyxel.sounds[self.SND_SEND].set("c3e3g3c4", "p", "6", "f", 6)
        pyxel.sounds[self.SND_CANCEL].set("g3d3", "t", "4", "f", 6)
        pyxel.sounds[self.SND_ERROR].set("c2r c2", "n", "5", "f", 7)
        # ch1: breaker trip/switch & event notification chime
        pyxel.sounds[self.SND_BREAKER].set("g2c2c1", "n", "6", "f", 9)
        pyxel.sounds[self.SND_EVENT].set("g3b3d4g4", "t", "5", "f", 9)
        # ch2: 2-stage warning alarm (Stage 1: overload/caution, Stage 2: freq violation)
        pyxel.sounds[self.SND_WARN_LOW].set("a3r", "s", "4", "n", 11)
        pyxel.sounds[self.SND_WARN_HIGH].set("e4r e4a3", "p", "6", "n", 7)
        # ch3: end-of-run jingles
        pyxel.sounds[self.SND_GAMEOVER].set("c3b2a2g2f2e2d2c2", "p", "6", "f", 13)
        pyxel.sounds[self.SND_CLEAR].set("c3e3g3c4g3c4e4", "p", "6", "f", 11)

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        if self.muted:
            pyxel.stop()
        return self.muted

    def _play(self, ch: int, snd: int) -> None:
        if not self.muted:
            pyxel.play(ch, snd)

    def play_click(self) -> None:
        self._play(0, self.SND_CLICK)

    def play_select(self) -> None:
        self._play(0, self.SND_SELECT)

    def play_send(self) -> None:
        self._play(0, self.SND_SEND)

    def play_cancel(self) -> None:
        self._play(0, self.SND_CANCEL)

    def play_error(self) -> None:
        self._play(0, self.SND_ERROR)

    def play_breaker(self) -> None:
        self._play(1, self.SND_BREAKER)

    def play_event(self) -> None:
        self._play(1, self.SND_EVENT)

    def play_gameover(self) -> None:
        self._play(3, self.SND_GAMEOVER)

    def play_clear(self) -> None:
        self._play(3, self.SND_CLEAR)

    def update_alarm(self, freq_violating: bool, line_overloaded: bool) -> None:
        """Periodically trigger 2-stage warning beeps on channel 2."""
        if self._alarm_cooldown > 0:
            self._alarm_cooldown -= 1
            return

        if freq_violating:
            self._play(2, self.SND_WARN_HIGH)
            self._alarm_cooldown = 18
        elif line_overloaded:
            self._play(2, self.SND_WARN_LOW)
            self._alarm_cooldown = 28
