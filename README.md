# 超市價格查詢及單位價格計算：交接說明

## 組成
- `public/`：網站（Cloudflare Workers 靜態資產，設定見 `wrangler.jsonc`）
- `public/config.js`：Supabase 網址、publishable key、聯絡電郵
- `ingest_pricewatch.py`、`.github/workflows/ingest.yml`：每日抓取價格

## 新環境部署
1. 建立 Supabase 專案，依次執行 `smart_consumer_schema.sql`、`002_auto_verification.sql`（請一併放入 repo）。
2. GitHub Secret `DATABASE_URL`：Session pooler 連線字串。
3. 在 Actions 手動執行一次 `ingest-pricewatch`。
4. 填好 `public/config.js`。
5. Cloudflare 匯入 repo；Worker 名稱須與 `wrangler.jsonc` 的 `name` 相同。

## 日常維護
- 檢查 Actions 是否成功。
- Supabase 中篩選 `observations.status = pending`，人手覆核。

## 資料及權利
- 價格資料來自消委會，經 DATA.GOV.HK 發布；須註明出處，資料本身不可轉售。
- 來源不保證持續提供。
- 不要交出自己的密碼或金鑰；買家使用自己的帳戶。
