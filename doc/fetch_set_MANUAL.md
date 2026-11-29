# คู่มือ: fetch_set.py — งบการเงิน MD&A One Report Oppday จาก SET / ก.ล.ต.

แดชบอร์ด: หน้า **Fetch → แท็บ fetch_set → แท็บย่อย fetch_set** · โค้ด `scripts\fetch_set.py`
(ปรับปรุงคู่มือ 21 พ.ย. 2569 · ส่วน Quarterly update ย้ายไป `fetch_update_MANUAL.md`)

## ทำอะไร

ดึงเอกสารที่บริษัทจดทะเบียนไทยยื่นเอง ลงที่พักไฟล์ (staging) แล้วทำเป็น Markdown ที่อ่านได้ จากนั้นคัดลอกไฟล์ใหม่เข้าคลัง
ตามชื่อมาตรฐาน (ชื่อทุกไฟล์มาจาก `make_name()` ใน `scripts\naming.py`)

```
SET / ก.ล.ต. iDisc / Jitta / YouTube ──► data\staging\<TICKER>\          ที่พักไฟล์ (ลบหลังคัดลอกเข้าคลังสำเร็จ)
                                     └─► D:\data_lake\TH\<TICKER>\
                                            filings\       FS, MD&A, One Report
                                            transcripts\   Oppday slides, Oppday transcript, JUMP+
                                            references\    SET factsheet, Jitta factsheet
```

ใช้ตอน: หุ้นใหม่ (ประวัติเต็ม), ไตรมาสใหม่ (`--period`), หรือรีเฟรช factsheet ถ้าแค่ไตรมาสใหม่ของหุ้นที่มีอยู่แล้ว ใช้
**fetch_update** หรือ **fetch_sync** จะง่ายกว่า

## เอาข้อมูลจากไหน

| ขั้น | แหล่ง | เข้าคลังที่ |
| :--- | :--- | :--- |
| งบ FS (ค่าเริ่มต้น 20 ไตรมาส) | ก.ล.ต. iDisc (zip) | filings |
| MD&A ไทย + อังกฤษ | ข่าว SET (PDF) | filings |
| FS2 งบรายไตรมาส / FS3 งบรายปี | ข่าว SET | filings |
| แบบ 56-1 One Report | SET | filings |
| Oppday slides + ลิงก์ YouTube | SET | transcripts |
| Oppday transcript (คำบรรยาย YouTube ผ่าน yt-dlp) | YouTube | transcripts |
| JUMP+ (แผนและความคืบหน้า) | SET | transcripts |
| SET factsheet, Jitta factsheet | set.or.th API, Jitta | references |

## ไฟล์ที่ได้

**คลังข้อมูล** `D:\data_lake\TH\<T>\` ชื่อแบบ `YYYY-MM-DD_<TYPE>_<PERIOD>[_subtype][_vN].<ext>` เช่น

- `filings\2026-11-13_FS_Q3-2569_statements.pdf` และ `.txt` คู่กัน
- `filings\2026-11-13_MDA_Q3-2569.pdf`
- `filings\2026-03-26_One-Report_2568.pdf`
- `transcripts\2026-11-16_Oppday_Q3-2569_slides.pdf`, `transcripts\2026-11-16_Oppday_Q3-2569_transcript.md`
- `transcripts\2026-03-26_JUMP-plus_2569_plan.pdf`

PDF ทุกไฟล์ที่เข้าคลังใหม่ได้ `.txt` คู่ทันที (ตั้งแต่ 20 พ.ย. 2569) เพื่อให้ agent และ NotebookLM อ่านได้

**อื่น ๆ** `D:\data_lake\INDEX.csv` และ `<T>\MANIFEST.md` / `manifest.json` สร้างใหม่หลังคัดลอก ·
`D:\data_lake\etc\_migration\mapping_thstock.csv` (ไฟล์ไหนไปไหน) · `needs_decision_thstock.csv` (ไฟล์ที่วันที่หรืองวดไม่แน่นอน ไม่คัดลอก
รอเจ้าของตัดสิน)

## ทำเสร็จแล้วดูได้อย่างไร

- แดชบอร์ด: เมื่อรอบจบ จะมี **การ์ด Readiness** ใต้แผง แสดงไฟของแต่ละหุ้น (raw data, index, NotebookLM) พร้อมปุ่มแก้
- หน้า **Readiness** หรือแท็บ **fetch_sync** เลือกหุ้นแล้วดูว่า FS, MD&A, One Report ครบหรือยัง
- เปิด `D:\data_lake\TH\<T>\MANIFEST.md` ดูรายการไฟล์ทั้งหมดของหุ้น
- log ของรอบที่สั่งจากแดชบอร์ด: `logs\fetch_set_runs\` · บันทึกการทำงาน: `logs\activity_audit.jsonl`

## วิธีรัน

**บนแดชบอร์ด** หน้า Fetch → fetch_set → fetch_set

- **Stocks**: Single, Multiple (คั่นด้วยจุลภาค), Holdlist หรือ Watchlist (ตัด blacklist ออกให้)
- **Mode**
  - **Quarter** (`--period`): เลือกปี พ.ศ. + Q1–Q4 หรือ Latest · **Also fetch** One Report / Transcripts / JUMP+
  - **Quick update** (`--quick`): ย้อนหลัง N วัน · **ไม่ดึง MD&A, FS2, FS3, One Report**
  - **Full history**: ทุกอย่าง (หุ้นใหม่)
  - **Factsheets only**, **Rebuild md (offline)** (ทำ Markdown ใหม่จากไฟล์ที่มี ไม่ใช้เน็ต, OCR ได้)
- **Toggles**: Overwrite existing files, **Publish to lake** (ปิด = ไม่เข้าคลัง), Lake dry run, Show browser
- **After fetch: NotebookLM**: Off / **Ask** (ค่าเริ่มต้น) / Auto
- **Advanced: skip steps, history depth**: **Click to Skip** ขั้นที่ไม่ต้องการรอบนี้ และจำนวนไตรมาส FS, ปี MD&A, ปี Oppday,
  จำนวน transcript สูงสุด, ภาษา MD&A
- แผงแสดงคำสั่งจริงก่อนเริ่ม (คัดลอกไปรันในเทอร์มินัลได้) · **Start fetch_set** รันเบื้องหลัง · **Stop after current stock**
- รันได้ทีละรอบ ระหว่างที่ fetch_update ทำงาน ปุ่ม Start จะกดไม่ได้

**บนบรรทัดคำสั่ง** (ในโฟลเดอร์ `D:\.AI\mydata_bot`)

```
python -X utf8 scripts\fetch_set.py VIH                          # หุ้นใหม่ ดึงทุกอย่าง
python -X utf8 scripts\fetch_set.py VIH,BCH,CHG --period 2569Q3  # เฉพาะไตรมาส
python -X utf8 scripts\fetch_set.py VIH --period latest --with-reports --with-transcripts
python -X utf8 scripts\fetch_set.py VIH --quick --quick-days 90
python -X utf8 scripts\fetch_set.py watchlist.txt --factsheets-only --overwrite
python -X utf8 scripts\fetch_set.py VIH --lake-dry-run           # ดูชื่อไฟล์ที่จะเข้าคลัง ไม่คัดลอก
python -X utf8 scripts\fetch_set.py --stop                       # หยุดหลังหุ้นตัวปัจจุบัน
```

| ตัวเลือก | ผล |
| :--- | :--- |
| `--period 2569Q3` | เฉพาะงวดนั้น (`2026Q3`, `Q3/2569`, `latest` ก็ได้) · ข้าม One Report, JUMP+, transcript ถ้าไม่ใส่ `--with-reports`, `--with-jump-plus`, `--with-transcripts` · FS3 เฉพาะ Q4 |
| `--quick`, `--quick-days N` | ย้อนหลัง N วัน (90) · ไม่ดึง MD&A, FS2, FS3, One Report |
| `--fs-periods N` / `--mda-years N` / `--oppday-years N` / `--limit N` | ความลึกย้อนหลัง |
| `--skip-fs --skip-fs2 --skip-fs3 --skip-mda --skip-reports --skip-oppday --skip-transcripts --skip-jump-plus --skip-set-factsheet --skip-jitta` | ข้ามขั้น |
| `--factsheets-only` | เฉพาะ factsheet |
| `--rebuild-md [--ocr]` | ทำ Markdown ใหม่จากไฟล์ที่มี ไม่ใช้เน็ต |
| `--no-lake` / `--lake-dry-run` | ไม่เข้าคลัง / ดูชื่อที่จะเข้าคลัง |
| `--keep-staging` | ไม่ลบที่พักไฟล์หลังคัดลอก |
| `--nlm off\|ask\|auto` | NotebookLM หลังเข้าคลัง |
| `--overwrite` | ดึง factsheet และ transcript ใหม่แม้มีแล้ว |

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- **คลังไม่ซ้ำแน่นอน**: ขั้นเข้าคลังคัดลอกเฉพาะไฟล์สถานะ NEW (ยังไม่อยู่ในคลัง) ตรวจ sha256 หลังคัดลอก ไม่เขียนทับและไม่ลบ
  ไฟล์ที่มีแล้ว ถ้าชื่อชนแต่เนื้อหาต่าง ไฟล์ใหม่ได้ `_v2`
- **แต่การดาวน์โหลดลงที่พักไฟล์ส่วนใหญ่ดึงซ้ำ**: FS, MD&A, FS2/FS3, Oppday slides, JUMP+ ดาวน์โหลดใหม่ทุกรอบ
  (เปลืองเวลาเน็ต แต่ไม่ทำให้คลังเสีย) ข้ามเฉพาะ: factsheet ที่มีแล้ว, transcript ที่มีแล้ว, One Report ที่ไบต์ตรงกัน
- **วิธีลดการดึงซ้ำ**: ใช้ `--period` (หรือ fetch_update / fetch_sync) แทน Full history · ใช้ **Click to Skip** /
  `--skip-*` กับขั้นที่ไม่ต้องการ
- รันได้ทีละรอบ (`data\fetch_set\run.lock`) รอบที่สองจะได้ `[busy]`

## ข้อควรรู้

- `--quick` ไม่ดึง MD&A และ One Report ถ้าต้องการ ให้ใช้ Quarter mode, fetch_update หรือ fetch_sync
- SEC iDisc บางครั้งปฏิเสธ HTTP ธรรมดา สคริปต์จะเปลี่ยนไปใช้เบราว์เซอร์จริง ไม่มีการหลบบอตหรือแก้ CAPTCHA
- ชุดใหญ่ใช้เวลานาน (เบราว์เซอร์ + PDF หลายสิบไฟล์ต่อหุ้น)
- ต้องมี `playwright`, `requests`, `pymupdf`, `yt-dlp` (transcript), LibreOffice (ไฟล์ `.doc/.xls` เก่า, ไม่บังคับ),
  Tesseract (`--ocr`, ไม่บังคับ)
