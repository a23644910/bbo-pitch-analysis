# BBO 投球分析 v2：開發說明（給之後接手的 AI／開發者）

《全民打棒球2》懷舊服即時讀畫面，逐球記錄對手投球，跨場累積投手卡資料庫，手機 HUD 即時提示。
使用者：KDBear。所有回覆用繁體中文；說「好球帶外」不要只說「帶外」；HUD 每頁不能上下捲、左右滑換頁。

v2（2026-12）從頭重寫：舊版（2026-11-10o，PaddleOCR＋0~1 比例座標＋state/tracker.py）已刪除，要參考用 git 歷史（commit 606e810）。
舊版還留著 `predict/`（numpy 下一球落點 AI＋時間序回測），之後要改寫成「卡片＋玩家」的球種＋位置預測。

## 執行流程
- `2_啟動.bat` → `.venv\Scripts\python.exe engine\bbo_collector.py`
- `engine/bbo_collector.py` 主迴圈：找「全民打棒球」視窗、mss 截遊戲畫面（`bbo_core.py`），平常每秒 10 次；◎ 出現後 1.2 秒改每秒 30 次記藍圈路線（tracks.jsonl）。
  - 燈號（S/B/O 有顏色的像素）變了 → 讀記分板（`sbreader.py`）。
  - ◎／⊗ 標記 → 找字卡（`cardreader.py`：STRIKE/BALL、球種、球速）。
  - 右下面板名字條 → 投手卡 P0001…（`pitcherdb.py` PitcherTracker，白字形狀比對，不讀中文）。
  - 2v2／3v3 左右隊伍欄（`teams.py`）：守備方投的人名字變黃、進攻方打的人「nP」標籤變黃；玩家 U0001…（db/players）。
    位置→玩家不能永久記：新的一場 `TeamTracker.reset()`，比賽中每次讀面板都核對名字，連續 3 次對不上就重新認（12/4 第二場隊友跟使用者換了 1P／2P、對手整隊換人，舊版全部沿用第一場）。
  - 1v1 記分板雙方 ID（`sbnames.py`）：玩家 S0001…（db/players1v1）。
  - 打者左右打（`stance.py`，頭盔在好球帶左＝右打）。
  - 開著連打好幾場：GameSplitter（0-0-0、總分變少或回到 1 上 0:0）。
  - 結束（關遊戲 15 秒／F10／手機按更新）：fill_multi、電腦場不進資料庫、寫 report.html、db/report.html、zip。
- `engine/hud_server.py`＋`hud_live.html`：0.0.0.0:8765，/state 每秒輪詢（沒變只回版本號）、/update、POST /update/apply。
- `engine/reprocess.py`：用存下來的截圖（count/ 裡燈號變化時的畫面）重新整理一場。v0.6.2 以後的紀錄：即時記的誰投／誰打／投手卡有值就保留，只補空白（即時每 0.5～1 秒看面板，比重播準）。

## 遊戲畫面的事實（踩過的坑）
- 遊戲 UI 是**固定像素大小**，不跟解析度等比例縮放。樣板都在 1360×768 原尺寸做（使用者筆電全螢幕 1360×768）。
  直播／1920 截圖縮下來的位置是錯的（v0.4.2 的 2v2 座標就是這樣錯）。
- 字也是固定像素畫的：認對的相似度都 ≥0.95。球種門檻 0.88，不夠像就叫「新球種N」（db/new_pitch_names.npz），不要硬套（KJ曲球 曾被認成 S-曲球 0.78）。
- 球種名常是「選手縮寫＋球種」：DW＝崔東原、KJ＝曹圭帝、HH＝韓賢熙、CMW＝王鏡銘、PN＝尼克羅、JF＝J.費南德茲、GC＝G.科爾、巨怪＝巨怪強森、查克火球＝Z.布里頓。
- 12/4 兩場 2v2 新增：巨怪滑球、S-指叉、JF滑曲球、伸卡球、威力曲、強化slid、GC滑球、變速球、KY-快指球、AJ滑球、屠牛慢曲、小火車曲、查克火球（內建樣板）。
- 筆電左上有效能監控字（FPS／CPU）會蓋到記分板：局數比對不看最上面 6 行；1v1 名字範圍避開。
- 2v2 記分板兩行寫 Away Team／Home Team（team_label，不是玩家）。換投手規則：**失分後才換玩家**；隊友會共用同一張投手卡。
- 卡色看名字條顏色（`pitcherdb.bar_color`：取條的中間、避開白字和 SP/RP 框）：黑卡是深藍黑（V≈53，V<100＝黑）；有的卡條有金色外框（陳毅信），不能取最上面幾行。橙卡 h 10～14（94 陳憲彰）。
- 藍圈在球還在飛時就出現，不是最後落點；字卡約在藍圈後 0.8 秒出現；被打到的球沒有字卡。
- 好球帶 (864,751)-(1057,901)（1920 基準）；球心超出 5% 內算擦邊、10% 以上才算追打。

## 樣板
- 內建樣板在 `engine/*.npz`（跟著程式更新）。使用者電腦上新加的球種樣板在 `data/learned/card_names.npz`（更新不會蓋掉），`cardreader` 兩邊合併讀。
- 加球種：`python engine/add_name_samples.py 字卡圖.png=球種名`（預設存 learned；`--base` 加進內建樣板，發版用）。
- 記分板數字：`sb_templates.npz`（score|d|…、inn|d|…）。

## 資料（`engine/paths.py`）
`data/`（git 不追蹤、更新不動）：`captures/bbo_日期_時間/`、`db/`（pitchers.json、players/、players1v1/、all_pitches.csv、new_pitch_names.npz、report.html）、`learned/`。
環境變數 `BBO_DATA` 可以指定別的資料夾（測試用，這時不看 local_settings.json）。第一次啟動會從桌面「BBO card」搬舊資料（`engine/import_old.py`）。
- 兩台電腦共用（v2.0.3）：`4_資料放雲端.bat` → `engine/cloud_setup.py` 找 Google 雲端硬碟（X:\我的雲端硬碟）或 OneDrive，把 db、learned 放到「BBO投球分析」資料夾，寫程式資料夾的 `local_settings.json`（git 不追蹤、更新不動）。captures 留在本機。
  雲端已經有資料庫 → 直接接上、本機 db 改名備份。每次寫資料庫都更新 `db/last_writer.json`（哪台電腦、時間），收集器開頭會印出來。
  使用者筆電程式在 `Downloads\bbo-pitch-analysis-main\bbo-pitch-analysis-main`；12/4 晚筆電已改用雲端資料庫 `G:\我的雲端硬碟\BBO投球分析\db`（本機 data\db 留著當備份）。桌機還沒裝（要裝 Google 雲端硬碟電腦版、同一個帳號，再跑 4_資料放雲端.bat）。之後改 SQLite 時要注意雲端同步跟資料庫鎖檔的問題。

## 版本與發佈
- 版本號只寫在 `version.json`（collector、HUD、updater 都讀它），格式一定要是 `主.次.修`（例如 2.0.1）：updater 用數字比大小，只有遠端比較大才提示；遠端版本用 GitHub API 讀（raw.githubusercontent.com 會快取幾分鐘，只當備用）。
- 發新版：改程式 → `version.json` 的 version +1、notes 一句話 → commit、push 到 main。
- 使用者端：手機 HUD 上方「有新版」→ 更新（`tools/updater.py` 下載 main.zip、只換程式檔，不動 data/ 和 .venv/；requirements 變了自動 pip install），收集器收尾後自動重開（`2_啟動.bat --after-update`）。
- 使用者朋友已不再使用，main 直接發。

## 測試
- 回歸：把幾場比賽和 db 放到暫存資料夾，`BBO_DATA=暫存 python engine/reprocess.py bbo_xxx`，跟上一版結果比對（pitches.csv、all_pitches.csv 要一樣或只多修正）。
- 程式在 Linux 也能 import／跑 reprocess、HUD；擷取視窗只能在 Windows。

## 待做（順序已跟使用者確認）
1. 即時和重新整理合成同一套事件流程（重播＝把存的畫面餵給同一套程式），資料改 SQLite。
2. 下一球預測（卡片＋玩家＋球數＋上一球 → 球種＋位置），每球自己對答案、每場「先考試再學習」（參考 `predict/`）。
3. RapidOCR 只當備援：遇到新球種／新玩家名時在背景讀一次，存成樣板（使用者已同意，安裝會多約 100 MB）。
4. 截圖拆成獨立執行緒；平常只存軌跡數字和小圖，異常才存完整畫面（現在每場 zip 350～470 MB）。
5. 軌跡學球種與落點（特徵加天氣、風、投手能量條；能量條讀法參考舊版 detect/environment.py）。
- 使用者想要「壞球時鎖鍵盤」：已提醒可能被當外掛封帳號、對真人對手不公平，等使用者回答前不做。
