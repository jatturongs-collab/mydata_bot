# คู่มือ: fetch_sync.py — ตรวจว่าหุ้นมีข้อมูลอะไรแล้ว แล้วดึงเฉพาะที่ขาด

แดชบอร์ด: หน้า **Fetch → แท็บ fetch_set → แท็บย่อย fetch_sync** · โค้ด `scripts\fetch_sync.py`
(ใช้แทน **Quick update** ที่เคยอยู่แถบซ้าย ตั้งแต่ 21 พ.ย. 2569)

## ทำอะไร

ตรวจก่อนว่าคลังมีข้อมูลดิบของหุ้นอะไรบ้าง แสดงสถานะเป็นไฟ แล้วเสนอเฉพาะรายการที่ขาดหรือล้าหลังให้ติ๊กดึง

Quick update เดิมใช้ `fetch_set --quick` ซึ่ง **ไม่ดึง MD&A, FS2, FS3 และ One Report** MD&A ของไตรมาสใหม่จึงขาดได้โดยไม่มีใครรู้
fetch_sync แก้เรื่องนี้ ถ้า FS, MD&A หรือ One Report ขาด จะขึ้นไฟแดงเป็น error

| รายการ | ประเภท | 🟢 เมื่อ |
| :--- | :--- | :--- |
| FS | **บังคับ** | มี FS ของไตรมาสล่าสุดที่เลยกำหนดส่งแล้ว (สิ้นไตรมาส +45 วัน · ไตรมาส 4 / งบปี +60 วัน) |
| MD&A | **บังคับ** | มี MD&A ของไตรมาสเดียวกัน |
| One Report | **บังคับ** | มี One Report ของปีบัญชีล่าสุด เมื่อพ้น 90 วันหลังสิ้นปีแล้ว (ตั้งแต่ 1 เม.ย.) |
| Oppday | ไม่บังคับ | ห่างจากไตรมาสที่ควรมีไม่เกินหนึ่งไตรมาส (⚪ = ไม่มีเลย เพราะไม่ใช่ทุกบริษัทจัด Oppday) |
| ThaiVI | ไม่บังคับ | ดึงครั้งล่าสุดไม่เกิน 7 วัน |
| Broker | ไม่บังคับ | บทวิเคราะห์ฉบับใหม่สุดไม่เกิน 90 วัน |
| SET news | ไม่บังคับ | ข่าวใหม่สุดที่เก็บไว้ไม่เกิน 30 วัน (ไม่ติ๊กให้อัตโนมัติ) |
| NotebookLM | ไม่บังคับ | ทุกไฟล์ที่ควรแพ็กอยู่ในสมุดและตรวจแล้ว |

- รายการบังคับที่ขาด = 🔴 error · รายการไม่บังคับไม่เคยเป็นสีแดง
- บริษัทที่ปีบัญชีไม่ได้จบเดือนธันวาคม อาจขึ้นแดงที่ FS หรือ One Report ให้อ่านรายละเอียดในแถว

## เอาข้อมูลจากไหน

- **ตอนตรวจ**: อ่านจากคลังและฐานข้อมูลในเครื่องเท่านั้น ไม่ใช้เน็ต (`D:\data_lake\TH\<T>\filings\`, `transcripts\`,
  `data\thaivi.db`, `data\broker_research.db`, `data\set_news.db`, `_nlm_staged\manifest.json`)
- **ตอนดึง**: ใช้แหล่งของแต่ละสคริปต์ คือ SET / ก.ล.ต. iDisc / YouTube (ผ่าน fetch_update → fetch_set),
  board.thaivi.org, Settrade + พอร์ทัลโบรกเกอร์ และข่าว SET

## ไฟล์ที่ได้

- ไฟล์ใหม่ในคลัง `D:\data_lake\TH\<T>\filings\`, `transcripts\`, `references\` (ชื่อมาตรฐาน + `.txt` คู่) ตามรายการที่ติ๊ก
- `INDEX.csv` / `MANIFEST.md` สร้างใหม่ทุกครั้ง
- NotebookLM (ถ้าเลือก Upload): แหล่งใหม่ใน `<T>\_nlm_staged\` และในสมุด NotebookLM ของหุ้น
- log: `logs\fetch_sync_runs\` · บันทึก: หนึ่งบรรทัด `fetch_sync` ต่อหุ้นใน `logs\activity_audit.jsonl`

## ทำเสร็จแล้วดูได้อย่างไร

- กล่องความคืบหน้าด้านบนของแท็บ: หุ้นและขั้นที่กำลังทำ, log และ **การ์ด Readiness** เมื่อจบ
- ถ้ารายการบังคับ **ยังขาดหลังรันจบ** (SET ยังไม่ประกาศ หรือดึงไม่สำเร็จ) จะขึ้นกล่องแดง "Still missing after the run"
- เลือกหุ้นเดิมอีกครั้ง ตารางจะแสดงสถานะล่าสุด

## วิธีรัน

**บนแดชบอร์ด**

**A · หุ้นเดียว** (ส่วนบน)

1. เลือกหุ้น ตารางสถานะขึ้นทันที
2. กล่องแดงบอกรายการบังคับที่ขาด แต่ละแถวมีช่อง **Fetch** ให้ติ๊ก (ติ๊กไว้ให้แล้วถ้าขาดหรือล้าหลัง)
3. **After the fetch: NotebookLM** เลือก Upload (ค่าเริ่มต้นเมื่อสมุดยังไม่ทันสมัย) / Preview / Off
4. กด **Run for \<T>** รันเบื้องหลัง · **Stop** หยุดหลังขั้นปัจจุบัน บรรทัดใต้ปุ่มบอกขั้นที่จะรัน

**B · รายชื่อหุ้น** (ส่วนล่าง)

1. เลือกรายชื่อ (Holdlist + watchlist · Watchlist · Holdlist · All in lake) แล้วกด **Check all**
2. ได้หนึ่งแถวไฟต่อหุ้น หุ้นที่รายการบังคับขาดอยู่บนสุด
3. เลือกรายการไม่บังคับที่ยอมให้ดึง (Oppday, ThaiVI, Broker, SET news) และโหมด NotebookLM
4. กด **Fetch what's missing** แต่ละหุ้นดึงเฉพาะที่การตรวจของหุ้นนั้นบอกว่าขาด

**สิ่งที่หนึ่งรอบทำ**: FS / MD&A / One Report / Oppday → `fetch_update --period <ไตรมาสที่ควรมี> --case 7 --parts ...` หนึ่งครั้ง ·
ThaiVI → `fetch_thaivi` · Broker → `fetch_broker --step consensus pack export` · SET news → `set_news --symbol`
แล้วทุกครั้ง: `rebuild_index` → NotebookLM (Upload = `nlm_update --apply`, Preview = ดูก่อน) → `readiness`

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\fetch_sync.py VIH,RJH --check                # ดูสถานะอย่างเดียว
python -X utf8 scripts\fetch_sync.py VIH --do mda,report --nlm upload
python -X utf8 scripts\fetch_sync.py VIH,RJH,BH --do auto --include oppday,thaivi
python -X utf8 scripts\fetch_sync.py VIH --do none --nlm upload     # เฉพาะ index + NotebookLM + readiness
python -X utf8 scripts\fetch_sync.py --stop
```

| ตัวเลือก | ผล |
| :--- | :--- |
| `--check` | ตรวจอย่างเดียว ไม่ดึง (`--json` ได้ผลแบบโปรแกรมอ่าน) |
| `--do fs,mda,report,oppday,thaivi,broker,news` | ดึงเฉพาะรายการเหล่านี้ |
| `--do auto` | ต่อหุ้น: ดึงสิ่งที่การตรวจบอกว่าขาด (ใช้ในส่วน B) |
| `--include oppday,thaivi,broker` | ใช้กับ `--do auto`: รายการไม่บังคับที่ยอมให้ดึง |
| `--do none` | ไม่ดึงอะไร ทำแค่ rebuild_index / NotebookLM / readiness |
| `--nlm upload\|preview\|off` | NotebookLM หลังดึง (ไม่ใส่ = Upload ถ้าสมุดยังไม่ทันสมัย) |
| `--stop` | หยุดหลังขั้นปัจจุบัน |

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- **ตรวจก่อนดึง**: ดึงเฉพาะรายการที่ติ๊ก ซึ่งค่าเริ่มต้นคือรายการที่ขาดหรือล้าหลังเท่านั้น รายการที่ 🟢 ไม่ถูกดึง
- **ดึงเฉพาะไตรมาสเดียว**: งบใช้ `fetch_update --period` ไม่ดึงประวัติทั้งหมด
- **คลังเพิ่มอย่างเดียว**: ขั้นเข้าคลังคัดลอกเฉพาะไฟล์ใหม่ ตรวจ sha256 ไม่เขียนทับ ไม่ลบ
- **NotebookLM**: แพ็กเฉพาะไฟล์ที่ยังไม่อยู่ในสมุด ไม่อัปโหลดแหล่งเดิมซ้ำ
- รันได้ทีละรอบ (`data\fetch_sync\run.lock`) และแดชบอร์ดรอถ้า fetch_update หรือ fetch_set กำลังทำงาน

## ข้อควรรู้

- หุ้นใน blacklist และหุ้นที่ยังไม่มีโฟลเดอร์ในคลังจะถูกปฏิเสธ → ใช้ **Fetch → new stock**
- หุ้นที่ **ยังไม่มีงบในคลังเลย** แถว FS จะบอกว่า "no filings yet" และส่วน B มีกล่องเหลืองรายชื่อหุ้นเหล่านี้ fetch_sync ดึงแค่หนึ่งไตรมาส
  ประวัติเต็มต้องใช้ new stock (ณ 21 พ.ย. 2569 มี 39 จาก 50 ตัวใน holdlist + watchlist)
- ขั้นที่ล้มไม่หยุดขั้นถัดไป
- `update_stock.py` และ `dashboard\quick_update_ui.py` ยังเก็บไว้ แต่แดชบอร์ดไม่ได้ใช้แล้ว
