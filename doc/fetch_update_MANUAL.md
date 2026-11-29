# คู่มือ: fetch_update.py — อัปเดตรายไตรมาสของหุ้นที่มีอยู่แล้ว (หลายตัวพร้อมกัน)

แดชบอร์ด: หน้า **Fetch → แท็บ fetch_set → แท็บย่อย fetch_update** · โค้ด `scripts\fetch_update.py`

## ทำอะไร

เมื่องบไตรมาสใหม่ออก ใช้ดึง **เฉพาะงวดนั้น** ให้หุ้นที่อยู่ในคลังแล้ว โดยเลือกส่วนที่ต้องการด้วย **Update case** ข้างในเรียก
`fetch_set --period` ทีละหุ้น แล้วบอกผลต่อหุ้นว่าได้ไฟล์ใหม่หรือ SET ยังไม่ประกาศ

| case | FS / MD&A | Oppday + transcript | One Report |
| :--- | :---: | :---: | :---: |
| 1 (ค่าเริ่มต้น) | ✓ | | |
| 2 | ✓ | ✓ | |
| 3 | ✓ | ✓ | ✓ |
| 4 | | ✓ | |
| 5 | | ✓ | ✓ |
| 6 | | | ✓ |
| 7 | เลือกเอง `--parts fs,oppday,report` | | |

`fs` = งบ ก.ล.ต. + FS2 (+ FS3 ถ้า Q4) + MD&A · SET factsheet, Jitta และ JUMP+ ข้ามเสมอ

หุ้นเดียวที่อยากรู้ก่อนว่าขาดอะไร ใช้ **fetch_sync** (แท็บข้างกัน) จะสะดวกกว่า

## เอาข้อมูลจากไหน

เหมือน fetch_set: ก.ล.ต. iDisc (งบ), ข่าว SET (MD&A, FS2, FS3), SET (One Report, Oppday slides), YouTube (Oppday transcript)

## ไฟล์ที่ได้

- **คลังข้อมูล**: ไฟล์ใหม่ใน `D:\data_lake\TH\<T>\filings\` และ `transcripts\` (ชื่อมาตรฐานเดียวกับ fetch_set) พร้อม `.txt` คู่
- **log**: `logs\fetch_update_runs\fetch_update_<เวลา>.log`
- **สรุปรอบ**: `logs\fetch_update_runs\summary_<เวลา>.csv` หนึ่งแถวต่อหุ้น: สถานะ, ไฟล์ใหม่แยกตามชนิด, ข้อความ error เต็ม, สถานะ NotebookLM
- **บันทึกการทำงาน**: `logs\activity_audit.jsonl` หนึ่งบรรทัดต่อหุ้น (`fetch_update`) และหนึ่งบรรทัดต่อรอบ (`fetch_update_run`)

## ทำเสร็จแล้วดูได้อย่างไร

สถานะต่อหุ้นในตารางสรุปบนแดชบอร์ด (และในไฟล์ summary):

| สถานะ | ความหมาย |
| :--- | :--- |
| **SUCCESS** | ได้ไฟล์ใหม่ ไม่มี error |
| **NO_NEW** | SET ยังไม่ประกาศ ไม่มีอะไรใหม่ (ลองใหม่ภายหลัง) |
| **PARTIAL** | บางขั้นพิมพ์ error (`❌`, `ล้มเหลว`, คำเตือน NotebookLM) |
| **FAILED** | fetch_set ล้มหรือมีรอบอื่นทำงานอยู่ |
| **REFUSED** | อยู่ใน blacklist หรือยังไม่มีโฟลเดอร์ในคลัง → ใช้ new stock |

จากนั้นมี **การ์ด Readiness** ให้ดูไฟของแต่ละหุ้นและปุ่ม Update NotebookLM

## วิธีรัน

**บนแดชบอร์ด**: เลือกหุ้น (หลายตัวได้) → งวด (**Latest** หรือปี + ไตรมาส) → **Update case** → NotebookLM **Auto** / Ask →
Start · **Stop after current stock** หยุดหลังหุ้นตัวปัจจุบัน

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\fetch_update.py VIH,BCH --period latest --case 2 --nlm auto
python -X utf8 scripts\fetch_update.py VIH --period 2569Q3 --case 7 --parts fs,report --nlm ask
python -X utf8 scripts\fetch_update.py --stop
```

- NotebookLM **Auto** (ค่าเริ่มต้น) = ไฟล์ใหม่ถูกแพ็กเป็นแหล่งเพิ่ม (delta) แล้วอัปโหลดเลย · **Ask** = การ์ด Readiness ขึ้น 🟡
  แล้วกด Update NotebookLM เอง

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- ดึง **เฉพาะงวดที่เลือก** และเฉพาะส่วนตาม case จึงไม่ดึงประวัติทั้งหมดซ้ำ
- ขั้นเข้าคลังของ fetch_set คัดลอกเฉพาะไฟล์ที่ยังไม่มี (ตรวจ sha256) ไม่เขียนทับ ถ้ายังไม่ประกาศ ได้สถานะ NO_NEW ไม่มีไฟล์ซ้ำ
- NotebookLM delta แพ็กเฉพาะไฟล์ที่ยังไม่อยู่ใน `_nlm_staged\manifest.json` ไม่อัปโหลดแหล่งเดิมซ้ำ
- รันได้ทีละรอบ (`data\fetch_update\run.lock`) และไม่เริ่มขณะที่ fetch_set ทำงาน

## ข้อควรรู้

- กำหนดส่งงบ: ไตรมาส 1–3 ภายใน 45 วันหลังสิ้นไตรมาส, ไตรมาส 4 / งบปี ภายใน 60 วัน ถ้ากดก่อนครบกำหนด มักได้ NO_NEW
- บริษัทที่ไม่ได้ทำ Oppday ส่วน Oppday จะว่างเสมอ เป็นเรื่องปกติ
