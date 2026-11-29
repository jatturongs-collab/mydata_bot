# daily_run + News status

ดึงข้อมูลอัตโนมัติวันละ 2 รอบ (09:00 และ 18:00) แล้วดูว่าหุ้นตัวไหนมีอะไรใหม่ในหน้า **News status** ของ dashboard

## รอบอัตโนมัติ (`scripts\daily_run.py`)

Windows Task Scheduler เรียก `daily_run.py --log --actor SCHEDULED` (ไม่ใช้ Claude ไม่ใช้ WSL cron)
คิวหุ้น = holdlist แล้ว watchlist (ข้าม blacklist) ทำทีละขั้น ขั้นไหนพังก็ทำขั้นต่อไป

| ขั้น | ทำอะไร |
|---|---|
| fetch_sync `--do auto --include oppday --nlm off` | FS / MD&A / One Report / Oppday ที่ยังขาด |
| set_news | ข่าว SET ต่อจากครั้งก่อน |
| fetch_thaivi `--queue` | กระทู้ ThaiVI |
| fetch_broker `--step email consensus pack export --no-gmail` | อีเมล KS (Outlook) + บทวิเคราะห์ Settrade แทน task เดิม "MyData fetch_broker" 12:30 (ปิดแล้ว 2026-11-21) Tisco ยังทำมือ |
| fetch_ir_web `<T>` | **dry run เท่านั้น** เฉพาะหุ้นที่บันทึก URL ไว้ เจ้าของกด apply เอง |
| rebuild_index | INDEX.csv + MANIFEST ทั้งคลัง |

รันทีละรอบเดียว (`data\daily_run\run.lock`) ผลรอบล่าสุดอยู่ที่ `data\daily_run\last_run.json` log ที่ `logs\daily_run\`
และ 1 บรรทัดใน `logs\activity_audit.jsonl` ถ้ามี `TELEGRAM_*` ใน `.env` จะส่งสรุปของใหม่ไป Telegram

```powershell
python -X utf8 scripts\daily_run.py --dry-run
```

ติดตั้ง task (ทำครั้งเดียว): `powershell -ExecutionPolicy Bypass -File scripts\register_daily_run.ps1`

## หน้า News status

- เลือก Holdlist (ค่าเริ่ม) / Watchlist / Both แถวละ 10 หุ้น
- ป้ายสี 9 แบบ: News, FS (FS + MD&A), Opp, ThaiVI, Broker, Jump+, One (One Report), IR (รอ apply), Other
- ป้ายติดสีเมื่อมีของใหม่ **ค้างไว้จนกด mark seen** สีเทา = ไม่มีของใหม่
- กดชื่อหุ้น → รายการของใหม่ แยกตามป้าย พร้อมปุ่ม Mark seen ทีละป้าย หรือทั้งหุ้น

ที่มาข้อมูล: `data\registry.db` (ไฟล์ที่เข้าคลัง + เวลาเข้า), `data\set_news.db`, `data\ir_web\<T>\plan.csv`
เครื่องหมาย seen เก็บใน `data\news_status.db` ดูแบบข้อความ: `python -X utf8 scripts\news_status.py --list queue`
