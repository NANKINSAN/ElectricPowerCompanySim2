# 電力運用シミュレータ v2.0 - シミュレーション数式仕様書 (02_SIMULATION_MATH.md)

本ドキュメントは `core/` 層に実装するすべての物理計算・制御ロジック・ゲームバランス定数を定義する。
AIエージェントは独自に数式を創作せず、以下の式とパラメータに厳密に従うこと。

---

## 1. 時間進行と基本単位

- **フレームレート**: `30 FPS`（1ステップの時間刻み $\Delta t = 1/30 \approx 0.0333\text{ 秒}$）
- **時間停止（ポーズ）**: ポーズ中はシミュレーション更新（`engine.step(dt)`）を実行しない。ただし UI 描画と入力受付は継続する。
- **ゲーム内24時間サイクル**:
  - 実時間 `120.0 秒` ＝ ゲーム内 `24時間`（ゲーム内1時間 ＝ 実時間 `5.0 秒`）
  - 現在時刻（時）：$t_{\text{hour}} = (\text{elapsed\_sec} \bmod 120.0) / 5.0 \in [0.0, 24.0)$
  - 経過日数：$day = \lfloor \text{elapsed\_sec} / 120.0 \rfloor + 1$
- **基本単位**: 電力 `MW`、周波数 `Hz`、時間 `sec`、資金 `円 (int)`

---

## 2. 発電所ごとの出力計算式

各発電所は `is_connected == True`（系統接続中）、`construction_remaining <= 0`（建設完了）、`fault_remaining <= 0`（正常稼働）のときのみ系統に電力を供給する。遮断中・建設中・故障中の系統供給出力は `0.0 MW` とする。

### 2.1 火力発電所 (`thermal`) / 新型火力発電所 (`advanced_thermal`)
- プレイヤーは目標出力 $P_{\text{target}} \in [P_{\min}, P_{\max}]$ を設定する。
- **ランプ追従（毎ステップ更新）**:
  $$P_{\text{base}}(t + \Delta t) = P_{\text{base}}(t) + \text{clamp}(P_{\text{target}} - P_{\text{base}}(t),\ -R_{\text{ramp}} \cdot \Delta t,\ +R_{\text{ramp}} \cdot \Delta t)$$
  - `thermal`: $P_{\max} = 80\text{ MW}, P_{\min} = 10\text{ MW}, R_{\text{ramp}} = 6.0\text{ MW/s}$
  - `advanced_thermal`: $P_{\max} = 120\text{ MW}, P_{\min} = 15\text{ MW}, R_{\text{ramp}} = 14.0\text{ MW/s}$

- **オート調整（GF：ガバナフリー）**（※`advanced_thermal` のみ、`gf_enabled == True` 時）:
  - 周波数偏差 $e_f = 60.0 - f$ を計算する。
  - 不感帯 $\vert{}e_f\vert{} < 0.02\text{ Hz}$ のときは $P_{\text{gf}} = 0$。
  - それ以外のとき：
    $$P_{\text{gf}} = \text{clamp}(e_f \times 45.0,\ -18.0,\ +18.0)$$
  - 最終出力：$P_{\text{out}} = \text{clamp}(P_{\text{base}} + P_{\text{gf}},\ P_{\min},\ P_{\max})$

- **オート制御システム（LFCアップグレード解放後）**:
  - 対象：`gf_enabled == True` かつ接続中の全 `advanced_thermal`。
  - 毎ステップ、周波数偏差 $e_f = 60.0 - f$ に応じて、対象発電所の $P_{\text{target}}$ 自体を自動微調整する：
    $$P_{\text{target}} \leftarrow \text{clamp}(P_{\text{target}} + e_f \times 12.0 \cdot \Delta t,\ P_{\min},\ P_{\max})$$

### 2.2 水力発電所 (`hydro`)
- ベースロード電源（操作不可）。天候とイベント倍率で出力が決まる。
  $$P_{\text{out}} = P_{\max} \times M_{\text{weather\_hydro}} \times M_{\text{event\_hydro}}$$
  - 標準スペック：$P_{\max} = 45\text{ MW}$
  - 天候係数 $M_{\text{weather\_hydro}}$：`sunny = 1.0`, `cloudy = 1.0`, `rain = 1.25`

### 2.3 太陽光発電所 (`solar`)
- 操作不可。時刻（6:00〜18:00）と天候で自動変動する。
  $$S(t_{\text{hour}}) = \begin{cases} \sin\left(\pi \cdot \frac{t_{\text{hour}} - 6.0}{12.0}\right) & (6.0 \le t_{\text{hour}} \le 18.0) \\ 0.0 & (\text{それ以外}) \end{cases}$$
  $$P_{\text{out}} = P_{\max} \times S(t_{\text{hour}}) \times M_{\text{weather\_solar}}$$
  - 標準スペック：$P_{\max} = 70\text{ MW}$
  - 天候係数 $M_{\text{weather\_solar}}$：`sunny = 1.0`, `cloudy = 0.45`, `rain = 0.15`

### 2.4 揚水発電所 (`pumped_hydro`)
- モード：`STOP`（停止）/ `GEN`（発電）/ `PUMP`（揚水）。
- ダム貯水量 $E \in [0, E_{\max}]$（単位：`MW・秒`、標準 $E_{\max} = 4200\text{ MW・秒}$ ≒ 70MWで60秒間連続発電可能）。初期貯水率は `50%`。
- 定格出力：$P_{\text{gen\_max}} = 70\text{ MW}$、定格揚水消費：$P_{\text{pump\_max}} = 60\text{ MW}$、応答速度：$R_{\text{ramp}} = 35.0\text{ MW/s}$（超高速）。
- **貯水量の更新**:
  - `GEN` モード時：系統へ $+P_{\text{out}}$ 供給。$E \leftarrow \max(0, E - P_{\text{out}} \cdot \Delta t)$。$E == 0$ になったら自動で `STOP` モードへ移行。
  - `PUMP` モード時：系統から消費（供給側としては $-P_{\text{pump}}$ 扱い、または総需要に $+P_{\text{pump}}$ 加算）。揚水効率 $\eta = 0.80$ として $E \leftarrow \min(E_{\max}, E + P_{\text{pump}} \cdot \eta \cdot \Delta t)$。$E == E_{\max}$ になったら自動で `STOP` モードへ移行。

### 2.5 緊急ヘルプ電力（他エリア応援）
- プレイヤーが実行すると資金 `¥15,000` を即座に消費し、`15.0 秒間` 総供給に `+50.0 MW` を加算する。
- 効果終了後、`30.0 秒間` のクールダウンが発生する。

---

## 3. 需要家（街・工場）の負荷計算式

各需要家は `is_connected == True` のときのみ系統の負荷となる（遮断時は `0.0 MW`）。
$$L_i(t) = L_{\text{base}, i} \times C_{\text{time}}(t_{\text{hour}}) \times M_{\text{event\_load}} \times (1.0 + \text{noise}_i(t))$$

- **24時間需要カーブ $C_{\text{time}}(t_{\text{hour}})$**（線形補間で滑らかに接続）：
  - `00:00`: 0.65 / `04:00`: 0.55 / `08:00`: 0.95 / `12:00`: 1.00 / `15:00`: 0.95 / `18:00`: 1.35 / `20:00`: 1.25 / `22:00`: 0.90 / `24:00`: 0.65
- **微小ゆらぎ $\text{noise}_i(t)$**：$\pm 2\%$ の緩やかなサイン波合成（急激なランダムノイズによるチラつきを防ぐため、各需要家固有の位相を持つ低周波サイン波を使用）。

---

## 4. 周波数ダイナミクスとブラックアウト判定

### 4.1 系統総需給
- 総供給：$P_{\text{total\_gen}} = \sum_{\text{接続中発電所}} P_{\text{out}} + P_{\text{help}}$
- 総需要：$P_{\text{total\_load}} = \sum_{\text{接続中需要家}} L_i + \sum_{\text{揚水中}} P_{\text{pump}}$
- 需給差：$\Delta P = P_{\text{total\_gen}} - P_{\text{total\_load}}$

### 4.2 周波数更新式
同期発電機（`thermal`, `advanced_thermal`, `hydro`, `pumped_hydro`）の接続中定格容量の合計を $C_{\text{sync}}$ とし、系統慣性 $H = \max(80.0,\ C_{\text{sync}})$ とする（太陽光は慣性に寄与しないため、太陽光比率が高いと周波数が振れやすくなる）。

$$f(t + \Delta t) = f(t) + \left( \frac{\Delta P}{H \times 0.45} - 0.12 \times (f(t) - 60.0) \right) \cdot \Delta t$$

- 表示および計算上のクランプ：$f \in [55.00,\ 65.00]\text{ Hz}$。

### 4.3 ブラックアウト猶予タイマー
許容幅を $f_{\text{tol}}$（例：中級 `0.50 Hz`）、最大許容時間を $T_{\text{max}}$（例：中級 `5.0 秒`）とする。
- $\vert{}f - 60.0\vert{} > f_{\text{tol}}$ のとき：`violation_timer += dt`
- $\vert{}f - 60.0\vert{} \le f_{\text{tol}}$ のとき：`violation_timer = max(0.0, violation_timer - dt * 1.5)`（安全圏に戻れば素早く回復）
- `violation_timer >= T_max` に達した瞬間、`GAME_OVER (BLACKOUT)` とする。

---

## 5. 送電線の潮流計算と過熱トリップ（軽量・確実モデル）

本ゲームでは、すべての発電所と需要家は必ず「1つの変電所（エリア）」に所属し、複数変電所があるステージ（Stage 4〜5）では「変電所A ↔ 変電所B」が1本の幹線（連系線）で結ばれるトポロジーを採用する。これにより、複雑な連立方程式を使わず全送電線の潮流を厳密に $O(N)$ で計算できる。

1. **発電所 ↔ 変電所の送電線**：潮流 $F = \vert{}P_{\text{out}}\vert{}$（揚水時は $P_{\text{pump}}$）。向きは発電時は変電所へ、揚水時は発電所へ。
2. **変電所 ↔ 需要家の送電線**：潮流 $F = L_i$。向きは変電所から需要家へ。
3. **変電所A ↔ 変電所B の幹線**：
   - エリアAの純余剰 $S_A = \sum_{g \in A} P_{\text{out}, g} - \sum_{l \in A} L_l$
   - エリアBの純余剰 $S_B = \sum_{g \in B} P_{\text{out}, g} - \sum_{l \in B} L_l$
   - 幹線潮流（A→Bを正とする）：$F_{AB} = \frac{S_A - S_B}{2}$ （総需給が一致しているときは $F_{AB} = S_A$ となる）
   - もし幹線が切断（トリップ）された場合、エリアAとエリアBは分離状態になるが、シンプルさを保つため「幹線トリップ時は需要超過側のエリアの需要家負荷を自動で一部制限する」のではなく、**「幹線容量オーバーによるペナルティとして、幹線が5秒間遮断され、その間は過負荷側エリアの最大規模の需要家1つが強制遮断される」**挙動とする（プレイヤーが系統の過熱を直感的に理解し対処できる設計）。

### 過熱ゲージとトリップ判定
- 各送電線の実効容量：$C_{\text{eff}} = C_{\text{base}} \times (1.3 \text{ if クーリング強化済 else } 1.0)$
- 負荷率：$u = \vert{}F\vert{} / C_{\text{eff}}$
  - $u < 0.80$：正常（緑〜青系パルス）
  - $0.80 \le u \le 1.00$：警戒（オレンジ色）
  - $u > 1.00$：過負荷（赤色点滅、`overheat_timer += dt`）
- `overheat_timer >= 5.0 秒` でその送電線が自動遮断（トリップ）され、対象オブジェクトが `is_connected = False` になる（ログと警報音で通知）。クールダウン後、系統開閉盤から再接続可能。

---

## 6. 経済・単価・リザルト評価

### 6.1 売電収入（プラスのみのシンプル経済）
- 市場単価倍率：$M_{\text{price}} = C_{\text{price\_time}}(t_{\text{hour}}) \times M_{\text{event\_price}}$
  - 時間帯単価倍率 $C_{\text{price\_time}}$：昼(11-15時) `0.7x`、夕方ピーク(17-20時) `1.5x`、その他 `1.0x`（線形補間）
- 1ステップあたりの獲得資金：
  $$\Delta \text{Money} = \left(\sum_{\text{接続中需要家}} L_i\right) \times 30.0 \times M_{\text{price}} \times \Delta t$$
- `money`（所持資金）と `total_revenue`（累計売電スコア）の両方に $\Delta \text{Money}$ を加算する。

### 6.2 指令クールダウンと建設工期
- **指令クールダウン**：基本 `2.5 秒`（クイック指令通信アップグレード取得時は `1.25 秒`）。クールダウン中はその設備を再選択しても指令送信不可。
- **設備の建設工期**：着工から完成まで `10.0〜15.0 秒`（`config.json` で設備ごとに定義）。

### 6.3 総合リザルト評価（S / A / B / C）
以下の3指標の合計点（最大100点）でランクを決定する。
1. **周波数キープ率（最大50点）**：全プレイ時間のうち $\vert{}f - 60.0\vert{} \le 0.15\text{ Hz}$ だった割合 $\times 50$
2. **売電達成度（最大30点）**：$\min(1.0,\ \text{total\_revenue} / \text{stage\_target\_revenue}) \times 30$
3. **無停電ボーナス（最大20点）**：需要家の遮断回数 0回＝20点、1〜2回＝10点、3回以上＝0点

- **Sランク**: 90点以上（「伝説の中央給電司令官」）
- **Aランク**: 75〜89点（「熟練の系統マスター」）
- **Bランク**: 55〜74点（「頼れる電力ディスパッチャー」）
- **Cランク**: 54点以下（「見習い運用オペレーター」）