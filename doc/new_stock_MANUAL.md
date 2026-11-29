# คู่มือ: new_stock.py — เพิ่มหุ้นใหม่เข้าคลังในครั้งเดียว

แดชบอร์ด: หน้า **Fetch → แท็บ new stock** · โค้ด `scripts\new_stock.py`

## ทำอะไร

หุ้นที่คลังยังไม่มี (หรือมีแค่ ThaiVI / บทวิเคราะห์ แต่ยังไม่มีงบ) กดครั้งเดียวได้ครบทุกอย่าง ทีละขั้น:

```
1 fetch_set T (ประวัติเต็ม)      งบ FS, MD&A, One Report, Oppday, transcript, JUMP+, factsheet
2 fetch_thaivi T                 กระทู้ ThaiVI
3 fetch_broker backfill consensus pack export   บทวิเคราะห์โบรกเกอร์
4 rebuild_index T                INDEX.csv + MANIFEST.md
5 NotebookLM                     auto = แพ็กและอัปโหลด · ask = ดูก่อน (dry run) · off = ข้าม
6 readiness T                    ไฟสถานะ
```

ขั้นที่ล้มไม่หยุดขั้นถัดไป ขั้นที่สคริปต์นั้นกำลังรันอยู่ที่อื่นจะขึ้น BUSY แล้วทำขั้นต่อไป

## เอาข้อมูลจากไหน

รวมแหล่งของทุกขั้น: SET / ก.ล.ต. iDisc / Jitta / YouTube (fetch_set), board.thaivi.org (fetch_thaivi),
Settrade + พอร์ทัลโบรกเกอร์ + Thstock (fetch_broker)

## ไฟล์ที่ได้

- `D:\data_lake\TH\<T>\filings\`, `transcripts\`, `references\` ครบตามแต่ละขั้น (ดูคู่มือของแต่ละขั้น)
- `<T>\MANIFEST.md`, `manifest.json`, `D:\data_lake\INDEX.csv`
- ถ้า NotebookLM = Auto: `<T>\_nlm_staged\` และสมุด NotebookLM ชื่อ `<T>`
- ถ้าเลือก **Add to list**: ชื่อหุ้นถูกเพิ่มใน `config\watchlist.txt` หรือ `holdlist.txt` (เก็บสำเนา `.bak` ก่อนแก้)
- log: `logs\new_stock_runs\` · บันทึก: `logs\activity_audit.jsonl`

## ทำเสร็จแล้วดูได้อย่างไร

- แผงบนแดชบอร์ดแสดงรายการขั้น ✅ / ❌ / ⏳ / ➖ ทีละขั้น และท้าย log
- จบแล้วมี **การ์ด Readiness** (raw data, index, NotebookLM) พร้อมปุ่ม Rebuild index / Update NotebookLM
- แท็บ **fetch_sync** เลือกหุ้นแล้วดูว่า FS, MD&A, One Report ครบหรือยัง

## วิธีรัน

**บนแดชบอร์ด**: พิมพ์ **Ticker** → **Add to list** (Watchlist / Holdlist / None) → **NotebookLM** (Off / Ask / Auto) →
**Start new stock** · **Stop after current step**

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\new_stock.py BH --list watchlist --nlm ask
python -X utf8 scripts\new_stock.py BH --list none --nlm auto
python -X utf8 scripts\new_stock.py --stop
```

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- แต่ละขั้นใช้กลไกกันซ้ำของตัวเอง: fetch_set คัดลอกเข้าคลังเฉพาะไฟล์ใหม่ (sha256), ThaiVI ไม่ดาวน์โหลดหน้าที่มีแล้ว,
  fetch_broker ข้ามไฟล์ที่ไบต์หรือข้อความซ้ำ, NotebookLM แพ็กเฉพาะไฟล์ใหม่
- รันกับหุ้นที่มีอยู่แล้วได้ ไม่ทำให้คลังซ้ำหรือเสีย แต่เปลืองเวลา เพราะ fetch_set ประวัติเต็มดาวน์โหลดลงที่พักไฟล์ใหม่ทั้งหมด
  → หุ้นที่มีงบแล้วใช้ **fetch_sync** หรือ **fetch_update** แทน
- รันได้ทีละรอบ (`data\new_stock\run.lock`) · หุ้นใน blacklist ถูกปฏิเสธ

## ข้อควรรู้

- หุ้นหนึ่งตัวใช้เวลาหลายสิบนาที (เบราว์เซอร์ + PDF จำนวนมาก + ThaiVI ครั้งแรก 1–3 นาที)
- ณ 21 พ.ย. 2569 หุ้น 39 จาก 50 ตัวใน holdlist + watchlist ยังไม่มีงบในคลังเลย ตัวเหล่านี้ต้องใช้ new stock (เรื่องค้าง: วางแผนดึงย้อนหลัง)
