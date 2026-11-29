# คู่มือ: Tools → Migration Raw (migrate_thstock.py) — ย้ายข้อมูลเก่าจาก Thstock เข้าคลัง

แดชบอร์ด: หน้า **Fetch → แท็บ Tools → Migration Raw** · โค้ด `scripts\migrate_thstock.py`

## ทำอะไร

คัดลอกไฟล์ของหุ้นจากที่เก็บเก่า **Thstock** เข้าคลัง `D:\data_lake\TH\<T>\` ตั้งชื่อใหม่ตามมาตรฐาน แยกเข้า
filings / transcripts / references ทำสองขั้นเสมอ: **Dry run** (วางแผน ไม่แตะคลัง) แล้ว **Apply** (คัดลอกจริง)

## เอาข้อมูลจากไหน

- `G:\My Drive\00_AI_Project\Thstock\<T>\` (ค่า `thstock_dir` ใน `config\config.json`) ไฟล์ที่ fetch_set รุ่นเก่าเคยโหลดไว้
- `.md` เดิมของ fetch_set (ซ่อมภาษาไทยแล้ว มีเลขหน้า) ใช้เป็น `.txt` คู่ของ PDF
- `config\date_overrides.csv` ใช้กำหนดวันที่ / งวดเองให้ไฟล์ที่ชื่อบอกไม่ได้

## ไฟล์ที่ได้

- **คลัง** `D:\data_lake\TH\<T>\{filings,transcripts,references}\` ชื่อมาตรฐาน + `.txt` คู่
- **PDF storage**
  - **Copy** (ค่าเริ่มต้นบนแดชบอร์ด): คัดลอก PDF จริงทุกไฟล์
  - **Auto**: PDF หลักฐานสำคัญ (งบ, MD&A, One Report, Oppday slides, ไม่เกิน 40 MB) คัดลอก · PDF ใหญ่หรือความเห็น
    (ESG, โบรกเกอร์, factsheet) เป็นไฟล์ชี้ `<ชื่อ>.pdf.link.md` (ที่อยู่เดิม + ขนาด + sha256)
  - **Link**: เป็นไฟล์ชี้ทั้งหมด
- **แผน** `logs\plan_<T>.csv` (ทุกไฟล์: สถานะ ชื่อใหม่ โฟลเดอร์) · **สรุป** `logs\migrate_runs\summary_*.csv` หนึ่งแถวต่อหุ้น
- **ไฟล์ที่ตัดสินไม่ได้** (ไม่มีวันที่ / งวดที่แน่นอน) ไปที่ `D:\data_lake\etc\_migration\needs_decision_thstock.csv` ไม่คัดลอก
- **ที่มา** `D:\data_lake\etc\_migration\mapping*.csv` (ไฟล์เดิม → ไฟล์ใหม่)

## ทำเสร็จแล้วดูได้อย่างไร

- แท็บแสดงตารางสรุป (new = ไฟล์ที่จะคัดลอกใน dry run / ที่คัดลอกแล้วใน apply) และ log
- เปิด `logs\plan_<T>.csv` ดูทีละไฟล์ก่อน Apply
- หลัง Apply: `<T>\MANIFEST.md` และการ์ด Readiness / แท็บ fetch_sync

## วิธีรัน

**บนแดชบอร์ด**: **Stocks** Single / Multiple / Not migrated yet → **Mode** Dry run → Start dry run → อ่านผล →
เปลี่ยนเป็น **Apply** → เปิด **I reviewed the dry run** → Start apply (Apply ต้องมี dry run ก่อนเสมอ)

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\migrate_thstock.py CPAXT                    # dry run: เขียนแค่ logs\plan_CPAXT.csv
python -X utf8 scripts\migrate_thstock.py CPAXT --apply            # คัดลอก + ไฟล์ชี้ + index
python -X utf8 scripts\migrate_thstock.py TASCO,PHG --pdf copy --apply
```

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- ไฟล์ที่ไบต์ตรงกับไฟล์ในคลังแล้ว (sha256 ใน `data\registry.db`) ไม่คัดลอกซ้ำ
- คลังเป็นแบบคัดลอกอย่างเดียว ไม่เขียนทับ ไม่ลบ ชื่อชนแต่เนื้อหาต่างได้ `_v2`
- Dry run ก่อนเสมอ และ Apply ต้องยืนยันว่าอ่านแผนแล้ว
- แท็บแสดงรายการหุ้นที่ยังไม่เคย migrate (Not migrated yet) เพื่อไม่ทำซ้ำหุ้นที่ทำไปแล้ว

## ข้อควรรู้

- ใช้ครั้งเดียวต่อหุ้นตอนย้ายระบบ งานประจำวันใช้ fetch_set / fetch_update / fetch_sync แทน
- ไฟล์ใน `needs_decision_thstock.csv` ต้องตัดสินเอง (ใส่วันที่ / งวดใน `config\date_overrides.csv` แล้วรันใหม่)
