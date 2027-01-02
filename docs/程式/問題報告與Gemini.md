# 問題報告與Gemini

賽後問題報告、Gemini 判讀、整理成 GitHub 工作單。
相關檔案：`issues.py`、`judge.py`、`gemini.py`、`labels.py`、`digest.py`、`tickets.py`、`menunames.py`。

> 2026-12-22 從 `AGENTS.md` 原文搬來（那份太大，Antigravity 只讀得到前 24 KB）。文字沒改；寫「見上面／下面」而這份找不到的，在 `docs/程式/` 裡搜尋。

- **問題紀錄＋賽後問題報告**（v2.0.13，P2-1／P2-2）：`engine/issues.py`。比賽結束後（即時、重新整理都會；之後讀影片也用同一個）只讀這場存下來的東西（pitches.csv、events.csv、存下來的圖、資料庫），寫 `issues.jsonl`、`issues.json`、`issues.md`（＋`issues\` 新玩家／新投手卡的名字圖）。每個問題有 type、severity、idx、guess、conf、img（場次資料夾裡的相對路徑）、ask（要問的事）、answer_keys（回答欄位）——Gemini 判讀（P2-3）照這個回答。類型：new_pitch、check_pitch（影片：這場某個球種分數中位數 <0.86，v2.0.21）、no_pitch_name、no_speed、odd_speed（<100 或 >175）、no_pitcher_card、no_team、wrong_player_id、no_scoreboard、count_jump（一球一球跟球數：接不起來＝漏球或讀錯；兩球隔 <4 秒球數沒變＝同一球記了兩次）、new_player、new_pitcher_card（v2.0.58：開著連打好幾場時資料庫記的是 `bbo_…_1`、`_2`，也算這次；以前只認整個場次名字，連打的場次從來不問新投手卡）。規則測試 `python tests/test_issues.py`（GitHub Actions 每次跑）。手動重寫一場：`python engine/issues.py 場次`。

- **Gemini 判讀＋每晚整理成 GitHub issue**（v2.0.57，P2-3／P2-4；使用者 12/12：都做、直接發布）：
  - `engine/gemini.py`：只用 urllib（不用另外裝套件）；金鑰 `BBO_GEMINI_API_KEY`、模型 `BBO_GEMINI_MODEL`（預設 `gemini-3.5-flash-lite`）；temperature 0＋responseSchema（固定 JSON）；每次至少隔 `MIN_GAP` 4.5 秒（免費額度，`BBO_GEMINI_MIN_GAP`）；429 照 retryDelay 等、3 次不行就停（這次額度用完）；401／403／404＝fatal（之後都不試）。測試用 `Client(transport=…)`。
  - `engine/judge.py`（比賽中不做事）：每一場的 issues.json → ① **新球種取正名**：每個「新球種N」拿 2 張字卡各問一次（STRIKE/BALL、球種、球速）；讀得清楚、STRIKE/BALL 跟程式一樣、球速跟程式差 ≤`SPEED_TOL` 0.15 的才算證據（`good_read`，證明讀的是同一張、讀得清楚）；證據可以跨場次湊（資料庫資料夾 `gemini\attempts_<電腦>.json`），≥2 次而且全部一樣 → 別名（`labels.add_alias`）；跟已知樣板一樣（NFKC、拿掉空白）就用樣板的寫法；不一樣＝可能混了兩種球種，不改；同一個新球種最多試 `MAX_ATTEMPTS` 3 場。② **字卡抽查**（只記錄、不改紀錄）：check_pitch、odd_speed、no_pitch_name、no_speed 最多 8 張＋每場平均挑 3 張讀得好好的 → `compare`：agree／name_diff（球速一樣、球種不一樣＝其中一邊認錯）／speed_diff／both_diff／gemini_only／unreadable／other_card。③ **新投手卡、新玩家取名字**：名字條（issues\ 的 `<id>_bar.png`）→ 投手卡「年份 名字」、玩家遊戲 ID；讀得清楚、原本沒有名字才寫 pitchers.json（`name_by` gemini）。輸出 judge.json、judge.md（`VERSION` 改了 --pending 會重來）；有改名字就重寫 issues.*；`digest.export` 放雲端 `learned\reports\<場次>\`。收集器收尾（打包後）在背景開（v2.0.62 `engine/aftergame.py`，Windows 不開視窗、低於標準優先順序、不等它）：這次有放進資料庫的比賽 → `tools/nightly.py --after-game`（判讀最多 3 場、問 150 次＋重學＋學習報告＋GitHub issue，輸出 `data\learn_log.txt`）；讀影片、電腦場、0 球 → 有金鑰才開 `judge.py --pending --max-games 3 --max-calls 150`（輸出 `data\judge_log.txt`）。判讀鎖檔 `data\judge.lock`（60 分鐘）。`judge.spawn_background()` 留著（2.0.57 的開法），收集器不再用。`python engine/judge.py 場次 [--force]`、`--pending [--max-games N] [--max-calls N]`（這台還沒判讀的，新的先；fatal 的會重來）、`--list`、`--undo [--since 2026-12-12] [--kind alias|card|player]`、`--ping`（試問一次）。
  - `engine/labels.py`（讀的一邊不 import cv2／numpy）：別名在資料庫資料夾（雲端）`gemini\aliases_<電腦名稱>.json`，`{space: {"新球種N": {name, by, model, game, evidence}}}`——「新球種N」是每個資料庫自己編的號（平常比賽＝main、直播 db_own＝它的 space）；每台只寫自己的檔、讀的時候合起來，兩台給同一個新球種不同名字就都不用；`gemini\log_<電腦>.json` 記每一筆（undo 用）。套用：`cardreader.read_name`（之後讀到的；`set_new_names_path` 時讀一次）、`store.load`（以前的球；原本的放 `pitch_raw`）、`opponents.load`（SQLite 讀不到時）、`issues.py`（不再問、算有正名）。`PitcherDB.save` 先讀磁碟、保留別人剛寫的名字（收集器開著時判讀寫進同一個 pitchers.json）。
  - `engine/digest.py`：雲端 `learned\reports` 還沒整理過的（`learned\digest_state.json`；`DAYS` 7 天內的）→ 分類 self-check（那場 ≥30 球、球種有正名 <75%、球速 <90%、投手卡 <95%、誰投誰打／記分板／球數接得起來 <90%）、card-misread、new-pitch（還沒有正名的；後來有別名的不列）、auto-labels（新球種正名、投手卡名字；玩家只寫幾位）、judge-error（「這台沒有金鑰」同一句 7 天一次）→ **同一類一個 issue**（body 有 `<!-- bbo-nightly:類別 -->`、標 nightly），第一次開新的、之後每次整理加一則留言（打完自動跑時隔 12 小時以上才整理一次）、不自己關。**公開 repo：不放玩家 ID**（玩家只寫數量；保險：讀到的玩家名字出現在哪一行就整行拿掉），字卡圖只寫使用者電腦上的位置（data\captures\…）。權限：`BBO_GITHUB_TOKEN`（fine-grained，只給這個 repo 的 Issues 讀寫）→ 沒有就用 `gh`；**`BBO_DATA`（測試）或 `BBO_NO_GITHUB` 時一定不發**；沒權限只寫 `learned\digest_draft.md`、不記整理過（有權限之後 7 天內的還會發）。`python engine/digest.py --check`（這台的金鑰、GitHub 權限）、`--dry-run`。
  - `tools/nightly.py`（v2.0.62 起打完自動跑 `--after-game`，見「自我學習」）：開頭判讀這台還沒判讀的（手動／排程最多問 `JUDGE_MAX_CALLS` 250 次；`--after-game` 最多 3 場、150 次）＋這台每一場的報告放雲端，最後整理成 GitHub issue；`learn_report.md` 多一段「Gemini 判讀、每晚整理」；`--no-judge`、`--no-github`。
  - 免費額度：Google 可能拿送去的內容改進產品；送的只有字卡、投手卡名字條、玩家 ID 名字條（遊戲裡公開的 ID）。
  - 測試 `python tests/test_judge.py`（假的 Gemini、假的 GitHub；真字卡 `tests/baseline/cards`；GitHub Actions）。

- **v2.0.79（使用者 12/22：AI 分工要接近自動）：一個問題一張工作單**（`engine/tickets.py`，`digest.run` 裡用）：
  - **原因**：以前同一類一個 issue、一直加留言，4 個 issue 開了 10 天、17 則留言沒人接；看不出下一件是什麼、怎樣算做完；Claude 的 GitHub 觸發只有 issue、PR、release 的事件，留言叫不醒它。
  - 現在：自我檢查偏低（每一項分比賽當下／讀直播）、同一對球種分不清、字卡球速讀錯、同一個名字被拆成好幾個「新球種N」、判讀沒跑成、以前場次補不了 → 各自一張。用 `<!-- bbo-ticket:類別:編號 -->` 認同一個問題，開著就補證據（留言只寫新的）。
  - **累積到夠了才開**（`NEED` 2 個；自我檢查比門檻低一成以上、沒有金鑰、補不了＝1 個就開），一次最多 `MAX_NEW` 3 張，其他的記在 `learned\digest_state.json` 的 `tickets`，學習報告寫「還在累積 N 種」。第一次收 14 天內的場次；30 天沒再出現就丟掉。
  - 不開的：少讀開頭的「1」（2.0.64 起會自己補）、已經有正名的、Gemini 讀不清楚的、「這次最多問 N 次，到了」。
  - 固定格式：目標｜證據（場次、記錄時的版本、數字）｜怎樣算完成｜會動到｜建議的顏色和誰接。標籤 `nightly`＋`ticket`＋`triage`（還沒分派）；**程式不分派、不關**。
  - 關掉以後只算關掉之後打的場次，又出現夠多次才開新的、寫「以前開過 #N」。
  - 每開一張就存一次（中途斷線下次不會重複開）。玩家名字出現在哪一條就整條拿掉；`safe()` 把 @、記號拿掉。沒有權限只寫草稿 `learned\digest_draft.md`。
  - 舊的「同一類一個 issue」只剩「自動取的名字」（`digest.LOG_CATS`，#4）。#3、#5、#6 不會再加留言，可以關。
  - 測試 `python tests/test_tickets.py`（GitHub Actions）、`tests/test_judge.py`（從真的判讀結果開出一張）。

- **v2.0.82：同一種球被拆成好幾個「新球種N」，合起來取名**（`judge.same_names`；工作單 #9）：
  - **原因**：直播的字卡糊，「飛刀卡特」被拆成 新球種35～38，每個只有一張 → 每個都「只有一張，先不改」，永遠湊不到兩張。其實 Gemini 四張都讀到一樣、球速也都對。
  - **規則**：同一個資料庫裡，`SAME_NAME_CARDS` 3 張以上不同的字卡（已經取好名的，它的證據也算）讀到同一個名字 → 那些還沒名字的都用這個名字。同一個新球種讀到兩種名字的不算；人拿掉過的（`--undo`）不再自己加回來。
  - 不多問 Gemini，只看 `attempts_*.json` 已經存的可信讀法；`run_pending` 最後跑（打完、每晚），所以以前的也會自動補。別名多一格 `rule=same_name`。
  - 拿使用者 12/22 的紀錄試：會補 23 個（EP橫掃球 3、PN蝴蝶球 3、飛刀卡特 4、LG曲球 2、四縫線 2、SO-橫掃球 2…），每個球種都是 Gemini 至少讀過 3 張。
  - 測試在 `tests/test_judge.py`。

- **v2.0.90：只有一張的「新球種N」，用現在的讀法重讀同一張字卡**（`judge.reread_names`；工作單 #22）：
  - Gemini 要兩張讀到一樣才取名，只有一張的永遠沒有正名。讀法改好之後（雜點、光線，見 `docs/程式/畫面與樣板.md`），同一張字卡程式自己也讀得出來了。
  - **規則**：Gemini 讀到的名字，跟現在的讀法重讀同一張字卡**一樣**（兩邊各自讀到同一個）→ 取正名。Gemini 讀到兩種名字的不算；人拿掉過的（`--undo`）不再加回來；字卡圖不在這台電腦的不做（另一台會做）。
  - 不多問 Gemini，不寫新球種的字形檔；`run_pending` 最後跑（打完、每晚），以前的也會補。別名多一格 `rule=reread`。
  - 拿使用者 12/26 的紀錄試：會補 11 個，看圖全對（新球種169、直播的 45 → S-指叉；136、189 → EC卡特球；185、201 → JF滑曲球；197、215 → 強化curv；188 → S-曲球；192 → R-速球；209 → AP卡特球）。沒有字卡樣板的球種（K-曲球…）不會補；勇者變速 2.0.92 補了樣板，兩個（216、217）下次打完會自己補上（工作單 #37）。
  - 測試在 `tests/test_judge.py`。
