# คู่มือ: fetch_broker.py — บทวิเคราะห์โบรกเกอร์และเอกสารอุตสาหกรรม

แดชบอร์ด: หน้า **Fetch → แท็บ fetch_broker → แท็บย่อย fetch_broker** · โค้ด `scripts\fetch_broker.py`
(+ `broker_email.py`, `broker_portals.py`, `broker_card.py`, `broker_db.py`, `broker_export.py`)
Tisco มีคู่มือแยก: `Tisco_broker_fetch.md`

## ทำอะไร

เก็บบทวิเคราะห์ของโบรกเกอร์ (PDF) เข้าโฟลเดอร์ `references\` ของหุ้น ทำข้อความ `.txt` และการ์ดอ่านเร็ว `.card.md`
บันทึกเรตติ้ง / ราคาเป้าลงฐานข้อมูล และทำไฟล์สรุป `broker_research.md` ต่อหุ้น แบ่งเป็นขั้น (step) เลือกได้

| step | ทำอะไร |
| :--- | :--- |
| `backfill` | PDF ที่เคยโหลดไว้ใน Thstock (`<thstock>\<T>\paper\*.pdf`) → คลัง ครั้งเดียวต่อไฟล์ |
| `email` | อีเมลบทวิเคราะห์: Gmail (บัวหลวง, หยวนต้า) + Outlook (กสิกร) |
| `consensus` | Settrade IAA (เรตติ้ง / ราคาเป้าย้อนหลัง → ฐานข้อมูล) + บทวิเคราะห์ที่ลิงก์ไว้ + พอร์ทัล FSSIA / ASPS / PI / Yuanta / Settrade CMS ย้อนหลัง N วัน (30) |
| `sector` | บทวิเคราะห์อุตสาหกรรมของ Settrade → `D:\data_lake\etc\sectors\<SubSector>\` |
| `tisco` | Tisco e-Research (ดู `Tisco_broker_fetch.md`) |
| `pack` | สร้างการ์ดใหม่ให้ฉบับที่การ์ดยังเป็นรูปแบบเก่า |
| `export` | `references\broker_research.md` ต่อหุ้น (ไม่มีราคาเป้า / เรตติ้ง) + `data\broker_digest.md` (สำหรับเจ้าของ) |

## เอาข้อมูลจากไหน

- กล่องอีเมลของเจ้าของ (Gmail, Outlook) — ต้องตั้งค่าใน `.env` เอง
- Settrade (IAA consensus, CMS, business analysis) และพอร์ทัลวิจัยของโบรกเกอร์ที่เปิดสาธารณะ
- PDF เก่าใน Thstock (`G:\My Drive\00_AI_Project\Thstock\<T>\paper\`)
- รายชื่อหุ้น: คิว (holdlist ก่อน แล้ว watchlist, ตัด blacklist) หรือเลือกเอง

## ไฟล์ที่ได้

**คลังข้อมูล** `D:\data_lake\TH\<T>\references\` (TYPE `BROKER`)

| ไฟล์ | เนื้อหา |
| :--- | :--- |
| `<วันที่>_BROKER_<โบรก>_<ชื่อ>.pdf` | ต้นฉบับ สำเนาจริง ตรวจ sha256 |
| `<วันที่>_BROKER_<โบรก>_<ชื่อ>.txt` | ข้อความ มี `<!-- page N -->` |
| `<วันที่>_BROKER_<โบรก>_<ชื่อ>.card.md` | การ์ด: หัวข้อ เรตติ้ง ราคาเป้า (ถ้ามีในหน้าแรก), What's new / Our view, เนื้อหาหน้าแรก |
| `broker_research.md` | สรุปทุกฉบับของหุ้น **ตัดราคาเป้าและเรตติ้งออก** (กันความเอนเอียง) |

**อื่น ๆ** `data\broker_research.db` (ทุกฉบับ, เรตติ้ง, ราคาเป้า, ข้อความทุกหน้า) · `data\broker_digest.md` ·
เอกสารอุตสาหกรรมใน `D:\data_lake\etc\sectors\<SubSector>\`

## ทำเสร็จแล้วดูได้อย่างไร

- หน้า **Broker papers** ในแดชบอร์ด: รายการฉบับ ค้นตามหุ้น / อุตสาหกรรม เปิดการ์ดได้
- การ์ด Readiness ไฟ `broker`: จำนวนฉบับและฉบับใหม่สุด (🟢 ถ้าใหม่สุดไม่เกิน 90 วัน)
- เปิด `references\broker_research.md` ของหุ้น
- ใบสรุปรอบ: `logs\receipts.jsonl` · บันทึก: `logs\activity_audit.jsonl`

## วิธีรัน

**บนแดชบอร์ด**: เลือก **Steps** (email, consensus, sector, pack, export) → **Stocks** Queue หรือ Choose →
Papers from the last N days · Skip Gmail · Dry run → **Run fetch_broker**

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\fetch_broker.py --step consensus pack export          # ประจำวัน: ฉบับใหม่ของคิว
python -X utf8 scripts\fetch_broker.py --step backfill --ticker BH --dry-run  # ดูว่าจะคัดลอกอะไร
python -X utf8 scripts\fetch_broker.py --step email --no-delete               # อีเมล ไม่ลบอีเมล
python -X utf8 scripts\fetch_broker.py --step sector --dry-run
python -X utf8 scripts\fetch_broker.py --step pack export --ticker BH
```

| ตัวเลือก | ผล |
| :--- | :--- |
| `--ticker A B` | เฉพาะหุ้นเหล่านี้ (ไม่ใส่ = คิว) |
| `--since-days N` | consensus: ฉบับใน N วันล่าสุด (30, 0 = ทั้งหมด) |
| `--no-portals` | consensus: เฉพาะ Settrade IAA |
| `--no-delete` | email: ไม่ย้ายอีเมลไปถังขยะ |
| `--no-gmail` / `--no-outlook` | ข้ามกล่องอีเมลนั้น |
| `--dry-run` | ดูอย่างเดียว ไม่เขียน |

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- **ไฟล์เดียวกัน**: ไบต์ตรงกัน (sha256) หรือข้อความเหมือนกันแต่ชื่อไฟล์ต่าง → ข้าม ตรวจทั้ง `data\registry.db` และ `data\broker_research.db`
- **ลิงก์เดียวกัน**: แต่ละ URL ของพอร์ทัลถูกดึงครั้งเดียว (บันทึกใน registry)
- **backfill**: ไฟล์ Thstock แต่ละไฟล์เข้าคลังครั้งเดียว
- **อีเมล**: อีเมลถูกย้ายไปถังขยะ **ก็ต่อเมื่อ** บทวิเคราะห์ทุกฉบับในอีเมลนั้นของหุ้นที่รู้จักเข้าคลังเรียบร้อยแล้ว (`--no-delete` = ไม่ลบเลย)
- คลังเป็นแบบสร้างใหม่อย่างเดียว ไม่เขียนทับ PDF / `.txt` (การ์ดและ `broker_research.md` สร้างใหม่ได้ เพราะเป็นไฟล์สรุป)

## ข้อควรรู้

- บทวิเคราะห์โบรกเกอร์เป็น **ความเห็น** ใช้ประกอบและตรวจทาน ไม่ใช้เป็นตัวเลขในรายงาน
- PDF ที่เป็นภาพสแกน: ถ้ามี Tesseract จะ OCR ทันที ถ้าไม่มี สถานะเป็น `scan` แล้วใช้ Tools → OCR ภายหลัง
- การรับ PDF/JPG ที่ได้มาเอง (ไม่ใช่ผ่านขั้นเหล่านี้) ยังเป็นเรื่องค้างที่ต้องคุยกัน
