# 電力運用シミュレータ v2.0 - アーキテクチャ・データ設計書 (03_ARCHITECTURE_DATA.md)

## 1. ディレクトリ構成とレイヤー分離ルール

```text
PowerGridSim/
├── main.py                  # エントリーポイント（Pyxel初期化とApp起動のみ）
├── build_exe.py             # PyInstallerビルドスクリプト
├── assets/
│   └── misaki_gothic.bdf    # 日本語8x8ドットフォント（または k8x12.bdf）
├── data/
│   ├── config.json          # 設備スペック・アップグレード・難易度定義
│   ├── stages.json          # キャンペーン全5ステージ＋エンドレス定義
│   └── scenarios.json       # イベント定義（固定＆ランダム）
├── core/                    # 【重要】Pyxelを絶対に import しない純粋Python層
│   ├── __init__.py
│   ├── models.py            # Enum, Dataclass定義
│   ├── physics.py           # 周波数・潮流・過熱計算
│   ├── controllers.py       # 発電所出力・GF/LFC・揚水・需要カーブ計算
│   ├── engine.py            # シミュレーション統括・コマンド受付・イベント管理
│   └── loader.py            # JSON読み込み＆バリデーション
├── ui/                      # Pyxel依存層（描画・入力・サウンドのみ）
│   ├── __init__.py
│   ├── app.py               # 画面状態管理（TITLE / PLAYING / RESULT / GAMEOVER）
│   ├── font.py              # BDFフォント描画＆幅計算ヘルパー
│   ├── hud_view.py          # 上部HUD・周波数計・24hバー・右トレンドグラフ
│   ├── map_view.py          # マップ・発電所アニメ・送電線潮流パルス
│   ├── panel_view.py        # 下部操作パネル
│   ├── modal_view.py        # 系統開閉盤・新設・アップグレード・履歴ログ
│   └── sound.py             # Pyxel 4ch SE・警告音制御
└── tests/                   # pytest 自動テスト群
    ├── test_physics.py
    ├── test_controllers.py
    └── test_stages.py