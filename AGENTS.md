# BBO 投球分析：所有 AI 共用的說明

Claude（Claude Code）、Gemini（Antigravity）都讀這份。這份＋`docs/` 就是大家共用的記憶，以 GitHub 上的版本為準。

《全民打棒球2》懷舊服對戰分析：即時讀畫面逐球記錄，跨場累積「對手檔案」，手機 HUD 即時提示；之後也能讀錄影自己學習。
使用者：KDBear（遊戲 ID）。常跟朋友打 2v2，分數高，常常配到**同一批黑卡課金大戶**（打者數值強、投手特殊姿勢＋特殊球種難打難選）。這套系統的目的就是打贏他們。

## 跟使用者溝通
- 一律用繁體中文。說「好球帶外」，不要只說「帶外」。
- 先查程式、`docs/`、知識庫；查不到、而且真的重要，才問。一次只問一個問題。
- 給具體建議，不要空泛。
- 手機 HUD：每頁不能上下捲，左右滑換頁；第一頁放最直覺的圖（九宮格）。

## 共用記憶（改東西前先讀相關的）
| 檔案 | 內容 | 什麼時候要更新 |
|---|---|---|
| `docs/進度總表.md` | 給使用者看的一頁總覽：現在在哪、接下來依序做什麼、等使用者做什麼 | 做完或開始一件事、每天早上自動檢查 |
| `docs/架構.md` | v3 自動學習系統架構、AI 分工、階段 | 架構或分工有變 |
| `docs/分工看板.md` | 每件工作的負責人、狀態 | 開始或做完一件工作 |
| `docs/決策紀錄.md` | 有日期的決定 | 跟使用者定案任何事 |
| `docs/遊戲知識庫.md` | 遊戲規則、畫面、策略（每條標來源） | 學到新的遊戲知識 |

- claude.ai「BBO」專案裡也有這些文件的副本，內容不同時以 GitHub 為準。
- v2 每次實測的詳細紀錄在 claude.ai 專案「BBO分析系統v2規劃」，重點已整理在這份下面幾節。
- 這是**公開** repo：不放 API 金鑰、密碼、使用者個人資料。Gemini API 金鑰放 Windows 使用者環境變數 `BBO_GEMINI_API_KEY`（故意不用 `GEMINI_API_KEY`，免得其他工具改用 API 計費）。

## 分工（詳見 `docs/架構.md`）
- **Claude**：架構、核心辨識引擎（engine/）、審 PR、分析賽後報告、維護 `docs/`。
- **Gemini／Antigravity**：使用者電腦上的工具和排程（影片下載、批次處理、每晚「報告 → GitHub issue」）、Gemini API 判讀程式。
- **GitHub Actions**：每次 push／PR 自動跑回歸測試（公開 repo 免費）。不用 AI。
- **使用者**：打比賽、回答報告裡的問題、同意合併。

## 工作規則
- 輕量化：即時收集器不能影響遊戲幀數（只截遊戲那塊、只看小區域）。
- 不動 `data/`（使用者的紀錄）。測試一律 `BBO_DATA=暫存資料夾`。開發用 git clone 的資料夾，不要直接改使用者平常玩的安裝版。
- 程式**不自己改自己的程式碼**。自動加樣板／標註可以，但要有信心門檻、可以回復、記在報告裡。
- 改了讀取規則就跑回歸測試（見「測試」，至少 `python tools/dev/accuracy.py --check`），結果寫進 PR。
- 別人的實況影片：資料標 `source=video_other`，預設不算進 HUD 統計，只拿來練辨識。
- 「預測壞球時鎖鍵盤」：不做（可能被當外掛封帳號、對真人不公平），等使用者決定。

## 執行流程
- `2_啟動.bat` → `.venv\Scripts\python.exe engine\bbo_collector.py`
- `engine/bbo_collector.py` 主迴圈：找「全民打棒球」視窗、截遊戲畫面（`bbo_core.GameSource`：平常 mss；v2.0.8 起偵測到畫面被 Windows 放大時才 `set_fast(True)` 改用 dxcam，不在主螢幕、出錯或連續 30 張黑畫面改回 mss；筆電全螢幕照舊 mss，避免獨占全螢幕截不到；`--no-dxcam` 強制 mss），平常每秒 10 次；◎ 出現後 1.2 秒改每秒 30 次記藍圈路線（tracks.jsonl）。`run(args, source, hotkeys)` 吃任何有 `grab()` 的畫面來源（`tools/dev/replay_test.py` 用假時鐘重播）。
  - 燈號（S/B/O 有顏色的像素）變了 → 讀記分板（`sbreader.py`）。
  - ◎／⊗ 標記 → 找字卡（`cardreader.py`：STRIKE/BALL、球種、球速）。
  - 右下面板名字條 → 投手卡 P0001…（`pitcherdb.py` PitcherTracker，白字形狀比對，不讀中文）。
  - 2v2／3v3 左右隊伍欄（`teams.py`）：守備方投的人名字變黃、進攻方打的人「nP」標籤變黃；玩家 U0001…（db/players）。
    位置→玩家不能永久記：新的一場 `TeamTracker.reset()`，比賽中每次讀面板都核對名字，連續 3 次對不上就重新認。
    v2.0.12（P1-8）：名字和「加 3 像素邊」的名字從同一次裁切取（放大畫面分開裁會差零點幾像素，同一人只剩 0.8 → 一直變新玩家，12/5 KDBear 被建了 100 多個編號）。玩家（U）一般比法對不到時再用模糊比法（`pitcherdb.SOFT_*`：兩邊模糊 σ=1 ≥0.93、贏第二名 0.05、一般比法 ≥0.65），認出來就存成那人的另一個樣子 `<id>_alt<n>_mask.png`（最多 4 個；刪檔就回復）——筆電清楚、桌機糊的同一個人才認得起來。這一場看過左右面板就算 2v2：沒看到面板的球誰投誰打留空（收尾 fill_multi 補），不再讀記分板名字（以前會記成 S 編號）。
    已經拆開的重複玩家：`6_整理玩家.bat`（`tools/merge_players.py`，先列出來、確定才合併、`--undo` 回復；同一球一投一打或同一場不同位置出現過的不合）。
  - 1v1 記分板雙方 ID（`sbnames.py`）：玩家 S0001…（db/players1v1）。1v1 和 2v2 字的大小不同，同一人目前是不同編號。
  - 打者左右打（`stance.py`，頭盔在好球帶左＝右打）。
  - 開著連打好幾場：GameSplitter（0-0-0、1 局上、比分回到 0:0；連續兩次讀到才算，超過 1 分鐘沒看到記分板之後一次就算）。
  - 狀態列每 15 秒印「抓圖 ms、處理 ms」（平均）；meta.json 有 grab_ms_avg、proc_ms_avg、capture_size、ui_fix。
  - 結束（關遊戲 15 秒／F10／手機按更新）：fill_multi、電腦場不進資料庫、寫 report.html、db/report.html、問題報告、zip。
- **問題紀錄＋賽後問題報告**（v2.0.13，P2-1／P2-2）：`engine/issues.py`。比賽結束後（即時、重新整理都會；之後讀影片也用同一個）只讀這場存下來的東西（pitches.csv、events.csv、存下來的圖、資料庫），寫 `issues.jsonl`、`issues.json`、`issues.md`（＋`issues\` 新玩家／新投手卡的名字圖）。每個問題有 type、severity、idx、guess、conf、img（場次資料夾裡的相對路徑）、ask（要問的事）、answer_keys（回答欄位）——Gemini 判讀（P2-3）照這個回答。類型：new_pitch、no_pitch_name、no_speed、odd_speed（<100 或 >175）、no_pitcher_card、no_team、wrong_player_id、no_scoreboard、count_jump（一球一球跟球數：接不起來＝漏球或讀錯；兩球隔 <4 秒球數沒變＝同一球記了兩次）、new_player、new_pitcher_card。規則測試 `python tests/test_issues.py`（GitHub Actions 每次跑）。手動重寫一場：`python engine/issues.py 場次`。
- **讀影片**（v2.0.14，P1-1／P1-3／P1-4）：`python engine/video_run.py 影片 [--kind own|other] [--start 1:49:30 --end … --epoch "2026-11-30 20:00"]`（`7_讀影片.bat`：拖自己的直播檔，`--kind own`）。`video_source.VideoSource` 當畫面來源、影片時間當時鐘（`source.clock`：sleep 只是往後看，不真的等），`run()` 跟即時同一套（平常每秒 10 格、球在飛 30 格；30 秒沒記分板也沒 TAB＝大廳、選單，每秒 2 格）。開頭版面校正：每 2 秒一張，記分板 B、O 字貼右上角試倍率（0.6～2.2）；對不到（有黑邊、旁邊有欄位）就在畫面右上找 B、O 字的位置推回遊戲範圍（假設 16:9、上下黑邊一樣寬）；3 張一致才定案。影片是壓縮過的（`lossy`，只有影片走這條，即時完全不變）：球種用亮度抓字（顏色只有一半解析度）＋模糊比對＋最左／右筆畫不見時補空白再比；字卡每格都讀、留最清楚那格，對不到樣板收尾才暫時命名「新球種N」；球速黏在一起的兩個數字切開；記分板讀不到的欄位用模糊那套補；tab 存 jpg、不存研究用軌跡圖；存檔不丟圖（等存完）。結果在 `data\video\captures\bbo_影片裡的時間\`，資料庫 `data\video\db_own`／`db_other`（不進平常比賽的資料庫；`reprocess.py` 看到 meta.json 的 `video` 也自動用影片的資料庫）。11/30 直播 3 段片段（5 分半、29 球）：球種 26/26（含 3 種新球種）、球速 26/26、記分板、誰投誰打都有；1 球盜壘時鏡頭切走、字卡不在好球帶 → 記成擊到（問題報告的 count_jump 有抓到）。速度：這裡 2 核心約 3.5 倍速。v2.0.15（Antigravity 跑 11/30 整部直播 2 小時 35 分、659 球後修的）：① 版面校正整部都找（前 1 分鐘每 2 秒、之後每 10 秒用 seek；有黑邊的找法每 30 秒一次；以前只找前 10 分鐘，直播開頭 17 分鐘在大廳就失敗）；② 投手卡：影片的名字用亮度分（`pitcherdb.read_panel(lossy)`：比名字條底色亮一截的就是字），門檻 `LOSSY_MATCH` 0.92——金色條（P.尼克羅）的奶油色字用「V>200、S<70」會斷成碎片，30 張卡被拆成 191 個編號，重認是 31 張；只差年份的不同卡（22／24 E.菲利浦斯）0.89 不會合；③ 分場（GameSplitter，即時也一樣）：新的一場要 0-0-0、局數是 1 上（讀不到也行）、比分回到 0:0——以前「總分變少」就切，比分讀錯（主隊 1 讀成 7）把 3 場切成 11 場；④ 字卡：從上通到下的直線（好球帶框線）不算字；影片門檻 `LOSSY_MATCH` 0.80＋贏第二名 0.10（前兩名只差一個字就不模糊再比）；新球種也用補空白的比法（522 張：新球種 29 個 → 22 個，都是真的不同球種或滑鼠游標擋住）。12/8 驗證：2.0.15 重跑 11/30 整部（不加 --start）自己跳過大廳、分成 3 場、投手卡 34 張（球用到的 28 張；另 6 張是技能特效蓋住名字條時多建的，沒有球用到）。12/6 直播用 YouTube 工作室下載的是 720p30（1.2 Mbps，倍率 0.665）：球速 0/618、球種有正名 11%、球數接得起來 53%、4 場併成 2 場 → **自己的直播一律用 yt-dlp 抓 1080p（`bv*[vcodec^=avc1][height<=1080]`）**；倍率小於 1 的讀法之後做（別人的 720p 影片會用到）。v2.0.16（12/6 直播 1080p：桌機 175% 放大再縮成 1080p 錄的，比 11/30 糊；802 球、4 場）：① 球速：影片白字用亮度分（`_luma_white_text`），讀不到或不在 100～175 再用原本的顏色門檻；數字差距門檻 0.26、下半部小點當小數點 → 283 → 578／616（抽 20 張人工對全對），11/30 不變；② 球種：影片比對模糊 σ 1.0 → 1.5（`LOSSY_BLUR`）、新球種合併門檻 0.85 → 0.80 → 已知球種 435 → 457／475、0 張認錯，新球種 55 組 → 32 組；③ 投手卡：影片整條 0.82～0.92 之間時再看最左邊年份數字那塊（≥0.78）→ 79 → 43 張（真的 34 張），沒有合錯，只差年份的卡還是分開；④ 分場：超過 1 分鐘沒看到記分板（大廳）之後第一次看到 1 局上 0:0、0-0-0 就算新的一場（開場按著 TAB，0-0-0 只讀到一次 → 第 4 場被併進第 3 場）；⑤ 記分板剛讀到（2 秒內）才記球數變化（大廳畫面那塊也會變色：9 分鐘記了 120 次、存了 360 張沒用的圖；即時也一樣）。12/8 驗證 2.0.16 重跑 12/6 整部：4 場（220／242／166／177 球）、投手卡 43 張、球速 597／619、球種有正名 75%、誰投誰打 96%、記分板 98%、球數接得起來 96.6%、44 分鐘（4.1 倍速）。還沒做：主隊進攻時主隊比分格反白，「1」會讀成 7／4（11/30 第 2、3 場）；別人一般視野影片的好球帶擬合、`view` 欄位。
- **SQLite 資料庫**（v2.0.17，P1-2）：`engine/store.py`。平常比賽的資料庫資料夾（db\，雲端）裡的 `store\bbo_<電腦名稱>.sqlite`：每台電腦只寫自己的檔（雲端單一寫入，不用鎖檔），讀的時候所有電腦的檔合起來、同一場用最後放進去的那份。表：games（source：live／video_own／video_other；space＝這場的編號是哪個投手卡／玩家資料庫的）、pitches（常用欄位＋整筆 JSON）、links（影片資料庫的編號 → 平常比賽資料庫的編號）。比賽當下的球還是以 `all_pitches.csv` 為準（HUD、報告、整理玩家都用它），`store.load()` 直接讀它；影片的場次才存進 SQLite（`video_run` 跑完自動放、接編號；重新整理影片場次也會換掉）。`store.load(include_other=False)` 回傳每一球＋接好的編號 card、pitcher_u、batter_u（接不上的寫「space:編號」，不會撞）——對手檔案（P3）用這個。接投手卡：兩邊都從名字條圖重算——名字條灰階（σ=1）≥0.97＋卡色一樣＋**年份要一樣**（用平常比賽資料庫裡有名字的卡當 0～9 樣板讀年份；同選手不同年份的卡灰階都 0.98 以上，只差一個數字）；12/6 直播 79 張接上 27 張、11/30 34 張接上 6 張，全對（只差年份的 22→23、19→18、26→25 都擋掉）。接玩家：認人那套比法（11/30 我修院卓 0.976、KDBear 0.981）。`python engine/store.py import 場次…｜rebuild｜link｜stats [--other]`。測試 `python tests/test_store.py`（GitHub Actions）。還沒做：比賽當下的球也搬進 SQLite、HUD 改讀 SQLite、平常比賽資料庫自己的重複投手卡（例如 P0046＝P0001 17 史博威）。
- **批次讀直播**（v2.0.18，P1-5，Antigravity 寫、Claude 審，PR #2）：`8_批次讀直播.bat` → `tools/video_batch.py [播放清單網址｜直播網址｜own_streams.csv] [--delete-video] [--dry-run] [--force]`（不給就讀雲端 `影片素材\own_streams.csv`）。一支一支：yt-dlp 抓 1080p（`bv*[vcodec^=avc1][height<=1080]`＋`.info.json`）到 `%USERPROFILE%\Videos\BBO\`（已下載就沿用）→ 直播中跳過 → ffprobe 不是 1920×1080 就跳過 → 用安裝版 `.venv` 跑 `video_run.py --kind own`（Windows 用低於標準優先順序）。紀錄寫雲端 `影片素材\batch_log.csv`（影片 ID、日期、長度、狀態、幾球、幾場、投手卡接上幾張、花多久、程式版本）；同影片同版本完成或解析度不符就跳過，失敗或中途停掉下次接著跑，升版會重跑。注意：「投手卡接上幾張」是整個 `db_own` 累計，不是這一支；把 mp4 拖上去會當成 CSV 讀失敗（本機影片用 `7_讀影片.bat`）；只有 720p 的直播會先整支下載完才跳過；別在打球的同一台電腦同時跑。結果是從 video_run 印出來的「[紀錄] 共 N 球」「[影片] 資料庫：N 場…投手卡接上 c/n 張」讀的：**改這幾行輸出要一起改 `parse_video_run_output`**。不公開直播的影片 ID 不寫進 repo（測試用假 ID）。測試 `python tests/test_video_batch.py`（GitHub Actions）。
- `engine/hud_server.py`＋`hud_live.html`：0.0.0.0:8765，/state 每秒輪詢（沒變只回版本號）、/update、POST /update/apply。
- `engine/reprocess.py`：用存下來的截圖重新整理一場。v0.6.2 以後：即時記的誰投／誰打／投手卡有值就保留，只補空白。

## 遊戲畫面的事實（踩過的坑）
- 遊戲 UI 是**固定像素大小**，不跟解析度等比例縮放。樣板都在 1360×768 原尺寸做（使用者筆電全螢幕 1360×768）。直播／1920 截圖縮下來的位置是錯的。記分板框寬固定 331 px。
  - v2.0.4 起程式照這個讀：`bbo_core.layout(w, h, ui_scale)`——UI（記分板、燈號、右下面板）貼角落、原像素裁；字卡 `read_card(z, ui_scale)` 不縮放；隊伍欄左貼左上、右貼右上；TAB「TEAM」字試置中／貼左／貼右。3D（好球帶、◎、打者）照比例。即時遊戲 ui_scale 永遠是 1（筆電 1360、桌機 1920 都一樣），1360 的裁切位置跟以前逐格相同。
  - 讀影片：ui_scale ＝ 框寬 ÷ 331（`docs/架構.md` 3.2）。檢查工具：`python tools/dev/layout_check.py 截圖資料夾`。
  - **Windows 顯示縮放**：遊戲不支援高 DPI，桌機螢幕縮放 175% 時「視窗模式」的遊戲被放大成 3360×1890（UI 也是 1.75 倍、字變糊、每次截圖 3 倍資料）。v2.0.5 起每秒用記分板 B、O 字試倍率（`detect_ui_scale`＋`sbreader.bo_match`，1 倍對得上就用 1），對上就照那個倍率讀，存檔在背景縮回原尺寸。不要每張畫面整張縮回去（3360→1920 一張 45 ms）。
    - 使用者 4K 螢幕不能改全螢幕 1920×1080（12/5）→ 程式要在視窗模式下做好。v2.0.6：字卡在放大的解析度直接讀（球種：兩邊都模糊 σ=1 再比，≥0.85 且贏第二名 0.12；球速：大小門檻乘倍率、下半部小點當小數點）；右下面板標題門檻放寬＋模糊比對；記分板讀不到的欄位用小記分板那套補。桌機實際 1.75 倍 9 張字卡：球種 9/9、球速 8/9。原尺寸（筆電、1920）走原本的路，完全不變。
    - v2.0.9：前兩名只差一個字（H-二縫／V-二縫 模糊後 0.95）→ 不模糊再比，贏 0.05 才算；新球種暫時命名在糊的畫面也模糊比對（之前同一個球種被拆成兩個新球種）；重新整理放大場次（meta 有 ui_fix）時字卡用同一套模糊比對（`read_name(..., soft=True)`）。12/5 桌機兩場 56 張沒認出的字卡人工讀名字加進內建樣板（11 種新球種＋H-二縫、曲球、KJ曲球、指叉球的糊樣本），56/56。
    - v2.0.10：重新整理放大場次時，存下來的字卡是縮回原尺寸的，比即時讀的更糊：球種分數只有 0.74～0.85（門檻 0.85，第一名都對、贏第二名 0.27 以上）→ 加 7 張糊樣本（PN蝴蝶球、伸卡球、強化slid、強化cut、AJ滑球）；同一球種有兩張糊樣本時，拿掉自己那張也讀得到（0.92～0.94）。球速：糊的字卡開頭的「1」讀不到（12/5 兩場 18 球變成 33.5～66.7，清晰的場次沒有低於 100 的）→ 放大場次重新整理時球速一律用即時讀的，不重讀（`reprocess.py`）。
    - 放大模式截圖很貴：平常每秒 5 次、球在飛每秒 15 次、研究用軌跡圖不存。`5_擷取測試.bat`（tools/dev/capture_probe.py）比較各種截圖方式，結果在 `data\captures\probe_*`。
    - 12/5 桌機實測（3360×1890）：mss 整張 45.6 ms、mss 只截 3 小塊 16.5 ms（GDI 每次呼叫本身就很貴）、**dxcam 整張 9 ms**（畫面跟 mss 一樣，也是放大過的）、PrintWindow 拿不到畫面、WGC 沒收到畫面。→ v2.0.7 改用 dxcam（v2.0.8 起只在放大畫面用）。2.0.5 那場（13 分鐘）每圈抓圖 45 ms＋處理 22 ms。
- 視野設定（使用者用「寬的視野」，很多實況主用一般視野）只影響 3D 畫面（球場、球、好球帶位置大小），UI 不變 → 落點用相對好球帶座標（`zone_u`、`zone_v`），軌跡要分視野。
- 字也是固定像素畫的：認對的相似度都 ≥0.95。球種門檻 0.88，不夠像就叫「新球種N」（db/new_pitch_names.npz），不要硬套（KJ曲球 曾被認成 S-曲球 0.78）。
- 球種名常是「選手縮寫＋球種」：DW＝崔東原、KJ＝曹圭帝、HH＝韓賢熙、CMW＝王鏡銘、PN＝尼克羅、JF＝J.費南德茲、GC＝G.科爾、巨怪＝巨怪強森、查克火球＝Z.布里頓。
- 筆電左上有效能監控字（FPS／CPU）會蓋到記分板：局數比對不看最上面 6 行；1v1 名字範圍避開。
- 2v2 記分板兩行寫 Away Team／Home Team（team_label，不是玩家）。換投手規則：**失分後才換玩家**；隊友會共用同一張投手卡。
- 卡色看名字條顏色（`pitcherdb.bar_color`）：黑卡是深藍黑（V<100＝黑）；有的卡條有金色外框，不能取最上面幾行。橙卡 h 10～14。
- 藍圈在球還在飛時就出現，不是最後落點；字卡約在藍圈後 0.8 秒出現；**被打到的球沒有字卡**；字卡分不出「看著進」和「揮空」。
- 好球帶 (864,751)-(1057,901)（1920 基準，寬視野，用好壞球標記擬合的，不是畫面上的白框；別的視野要重新擬合）；球心超出 5% 內算擦邊、10% 以上才算追打。
- 打擊時球被打出去（界內、界外）才看得到打者的框位置和大小（放框／縮框）。

## 樣板
- 內建樣板在 `engine/*.npz`（跟著程式更新）。使用者電腦上新加的球種樣板在 `data/learned/card_names.npz`（更新不會蓋掉），`cardreader` 兩邊合併讀。
- 加球種：`python engine/add_name_samples.py 字卡圖.png=球種名`（預設存 learned；`--base` 加進內建樣板，發版用）。
- 記分板數字：`sb_templates.npz`（score|d|…、inn|d|…）。

## 資料（`engine/paths.py`）
`data/`（git 不追蹤、更新不動）：`captures/bbo_日期_時間/`、`db/`（pitchers.json、players/、players1v1/、all_pitches.csv、new_pitch_names.npz、report.html）、`learned/`。
- 環境變數 `BBO_DATA` 可以指定別的資料夾（測試用，這時不看 local_settings.json）。
- 兩台電腦共用（v2.0.3）：`4_資料放雲端.bat` → `engine/cloud_setup.py`，db、learned 放 Google 雲端硬碟「我的雲端硬碟\BBO投球分析」，設定寫在 `local_settings.json`。captures 留本機。每次寫資料庫都更新 `db/last_writer.json`。
- 筆電：程式在 `Downloads\bbo-pitch-analysis-main\bbo-pitch-analysis-main`，資料庫 `G:\我的雲端硬碟\BBO投球分析\db`，遊戲全螢幕 1360×768。
- 桌機：程式在桌面（12/5 重新下載後在 `bbo-pitch-analysis-main (1)\bbo-pitch-analysis-main`），雲端硬碟是 **I:**（`I:\我的雲端硬碟\BBO投球分析`），遊戲 1920×1080、寬的視野；也是直播用的電腦。螢幕縮放 175%，遊戲開視窗模式時被放大成 3360×1890（見上面「Windows 顯示縮放」）。12/7 試過覆寫高 DPI 縮放（清楚但視窗／字太小），使用者決定維持放大的糊畫面 → 程式要在 1.75 倍下讀好，不要再建議改設定。
- SQLite（`db\store\bbo_<電腦名稱>.sqlite`）：每台電腦只寫自己的檔、journal 不用 WAL（雲端同步 -wal／-shm 會出事）；同一台兩個程式同時寫由 SQLite 自己排隊。
- 影片素材：`我的雲端硬碟\BBO投球分析\影片素材\`（candidates.csv、samples\、摘要.md、clips\：11/30 直播 3 段測試片段，切成 9 MB 分割檔，有其他玩家 ID → 不放 GitHub）。整部直播留在桌機 `%USERPROFILE%\Videos\BBO\`。（桌機上是 `I:\我的雲端硬碟\BBO投球分析\影片素材`）

## 版本與發佈
- 版本號只寫在 `version.json`，格式 `主.次.修`；updater 用數字比大小，只有遠端比較大才提示；遠端版本用 GitHub API 讀。
- 發新版：改程式 → `version.json` 的 version +1、notes 一句話 → commit、push 到 main（使用者朋友已不用，main 直接發）。只改 `docs/`、`AGENTS.md` 不用升版本。
- 使用者端：手機 HUD「有新版」→ 更新（`tools/updater.py` 下載 main.zip、只換程式檔，不動 data/ 和 .venv/），收集器收尾後自動重開。

## 測試
- 回歸：把幾場比賽和 db 放到暫存資料夾，`BBO_DATA=暫存 python engine/reprocess.py bbo_xxx`，跟上一版比對（pitches.csv、all_pitches.csv 要一樣或只多修正）。
- 程式在 Linux 也能 import／跑 reprocess、HUD；擷取視窗只能在 Windows。
- 版面：`python tools/dev/layout_check.py [截圖或資料夾] [--ui-scale N | --auto]`：先確認 1360 裁切位置跟舊做法一樣，再列出每張截圖讀到的記分板、字卡、面板、隊伍欄、TAB。
- **準確度基準**（2026-12-07）：`python tools/dev/accuracy.py [-v] [--check | --update]`。用 `tests/baseline/` 的截圖＋人工標的答案算各項準確率；`--check` 跟 `expected.json` 比，任何一項退步就失敗。GitHub Actions（`.github/workflows/accuracy.yml`）每次 push／PR 自動跑。
  - 目前有：12/5 桌機兩場（175% 放大、糊）156 張字卡、318 張記分板（60 張有答案）。細節、成績、限制見 `tests/baseline/README.md`。
  - 讀取規則變好了：`-v` 確認後跑 `--update`，連 `expected.json` 一起 commit。加新測試圖也要 `--update`。
  - `tests/` 在 `.gitattributes` 設了 export-ignore：使用者更新下載的 main.zip 不含測試圖。
  - 投手卡、誰投誰打：答案有其他玩家 ID，**不放 GitHub**，放使用者雲端硬碟 `BBO投球分析\測試資料\`（截圖在 `captures\給Claude\`）。`python tools/dev/accuracy.py --private 資料夾 [--scale 1.75] [-v] [--check|--update]`：資料夾放 `captures\`（解壓那 25 包）、`who_labels.csv`、`who_players.csv`、`players_start\`（比賽前的玩家資料庫）；基準 `expected_private_x1.json`、`_x1.75.json` 也在雲端硬碟。改認人的程式一定要跑（1 倍和 1.75 倍都跑）。
  - 還沒有：筆電／1920 清晰畫面、漏球。
- SQLite：`python tests/test_store.py`（假資料庫：放進去、重放換掉、兩台電腦的檔合起來用最新的、接編號（年份不同、卡色不同不接）、別人的影片預設不算）。
- 讀影片：`python tests/test_issues.py`、`python tests/test_video.py`（假影片：版面校正 1.75／1／1.5／1.2／0.8 倍＋黑邊、整個流程跑完、燈號變化對答案、不寫進平常資料庫）。GitHub Actions 每次跑。

## 待做
見 `docs/分工看板.md`（順序和負責人都在那裡）。
