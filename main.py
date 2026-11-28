"""Entry point for Power Grid Simulator v2.0."""

from __future__ import annotations

from ui.app import PowerGridApp


def main() -> None:
    app = PowerGridApp(init_pyxel=True)
    app.run()


if __name__ == "__main__":
    main()
