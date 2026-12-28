# Taiwan Disaster Monitor — Render migration

此分支為雲端測試版，main 與 NAS 保持原樣。網站與背景監控共用單一 Web Service（單 instance、單 Gunicorn worker），無須額外資料庫或付費磁碟。

## Render 部署設定（須經費用批准）
- Git repository: lixiang890421/taiwan-disaster-monitor
- Branch: render-migration
- Runtime: Docker；Dockerfile 預設；Region: Singapore
- Compute: 0.5c-512mb（Starter）
- Health check: /health（僅檢查網站存活，資料狀態另見 /api/ticker）
- Environment: CHECK_INTERVAL=60; CWA_API_KEY 在 Render Dashboard Environment 安全填寫，禁止 commit。
- 不修改正式網域，先測 onrender.com。成功後才驗證自訂網域並切換 Cloudflare DNS CNAME，留存原 Tunnel DNS 記錄供回復。

## 監控
- CWA W-C0033-001：逐縣市與有效期間，預設每 60 秒；人事總處：同日官方表格逐列原文，預設每 60 秒；臺南市府新聞：日期與個別公告連結，每 180 秒。
- 網頁每 60 秒讀 /api/ticker，跑馬燈保持 120 秒，滑鼠移入及鍵盤聚焦可暫停。
- 來源故障、未設定或逾時獨立顯示，連續失敗暫時放慢請求；不將錯誤當災情。上次成功資料有限期保留且標記，逾時不再展示。重啟後必須重新取得資料。
- 地震、海嘯、臺南災害應變告示網及其餘地方公告目前仍為查證入口，不使用全頁關鍵字推斷警報。臺南新聞只展示近期標題，不推斷應變中心現況。
- 站內 L1–L4 中文標籤為自行分類，非政府分級；本網站非官方警報服務。
- 60 秒間隔需在實測中核對 API 配額、各來源頻率限制及 Render 出站連線情況；不可保證秒級告警。
- 單 instance 的暫存不做歷史保存。未申請真正 API key 前不宣稱資料已接通。

舊版 app/ticker_bot.py 僅保留做 NAS 歷史參考，Render 不執行該檔案。

## Local
```sh
docker build -t disaster-render .
docker run --rm -p 8088:8080 --env-file .env -e CHECK_INTERVAL=60 disaster-render
```
