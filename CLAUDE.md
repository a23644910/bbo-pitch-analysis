@AGENTS.md

## Claude 專用
- 共用的規則、程式說明都在 AGENTS.md（Gemini／Antigravity 也讀那份）。改共用內容就改 AGENTS.md 或 `docs/`，這裡只放 Claude 才需要的。
- 審 PR（Antigravity 開的）：看有沒有動到 `data/`、GitHub Actions 的回歸測試有沒有過、有沒有影響即時收集器的效能；沒問題才合併。
- 用裝置橋接把檔案傳到使用者電腦時：剛寫好的檔案等幾秒再傳；傳完要再拉回來比對。PNG 會被重新編碼，比對要比像素，不要比檔案大小。
- 跟使用者定案的事寫進 `docs/決策紀錄.md`；進度有變更新 `docs/進度總表.md`，並同步到 claude.ai「BBO」專案的「BBO進度總表」（架構、知識庫的副本有改也同步）。
