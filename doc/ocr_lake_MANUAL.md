# คู่มือ: Tools → OCR (ocr_lake.py) — ทำไฟล์ข้อความ .txt ให้ PDF และรูปภาพในคลัง

แดชบอร์ด: หน้า **Fetch → แท็บ Tools → OCR** · โค้ด `scripts\ocr_lake.py`

## ทำอะไร

หาไฟล์ PDF และรูปภาพในคลังที่ยังไม่มี `.txt` คู่ แล้วสร้างให้ เพื่อให้อ่าน ค้น และอ้างอิงได้ (agent และ NotebookLM อ่าน `.txt`
ถ้าไม่มี มักถูกข้าม)

| ชนิด (kind) | ไฟล์ | วิธีทำข้อความ |
| :--- | :--- | :--- |
| `pdf-text` | PDF ที่มีชั้นข้อความ | คัดข้อความจาก PDF ตรง ๆ (ไม่ต้อง OCR) |
| `pdf-scan` | PDF ภาพสแกน (ข้อความรวมไม่ถึง 100 ตัวอักษร) | OCR ทุกหน้า 300 dpi สูงสุด 40 หน้า |
| `image` | `.jpg .jpeg .png .webp .tif .tiff .bmp` | OCR |

OCR ใช้ Tesseract ภาษาไทย + อังกฤษ (`tha+eng`)

## เอาข้อมูลจากไหน

ไฟล์ในคลังเอง: `D:\data_lake\TH\<T>\{filings,transcripts,references}\` (รวมโฟลเดอร์ย่อย เช่น `references\guru\pop\`)
และ `D:\data_lake\etc\sectors\` · ข้ามโฟลเดอร์ที่ขึ้นต้นด้วย `_` (เช่น `_nlm_staged`) · ไม่ใช้เน็ต

## ไฟล์ที่ได้

- `<ชื่อเดิม>.txt` ข้างไฟล์ต้นฉบับ **สร้างใหม่อย่างเดียว** มีเครื่องหมาย `<!-- page N -->` บรรทัดแรกบอกที่มาของข้อความ
  (ข้อความจาก OCR จะเตือนให้ตรวจตัวเลขกับต้นฉบับ)
- บทวิเคราะห์โบรกเกอร์ที่ฐานข้อมูลบันทึกว่า `scan`: ได้ `.card.md`, แถวในฐานข้อมูลอัปเดต (status `ok`, `text_from = ocr`)
  และ `references\broker_research.md` สร้างใหม่
- `INDEX.csv` / `MANIFEST.md` ของหุ้นที่แตะ ถูกสร้างใหม่ · หนึ่งบรรทัดใน `logs\activity_audit.jsonl` ต่อรอบ Apply

## ทำเสร็จแล้วดูได้อย่างไร

- แท็บบอกว่าเจอ Tesseract หรือไม่ จำนวนไฟล์ที่วางแผน ทำแล้ว ล้ม และ log
- ใน `MANIFEST.md` / `INDEX.csv` คอลัมน์ `txt`: `yes` = มีข้อความแล้ว, `scan` = ยังไม่มี (ต้อง OCR), `no`

## วิธีรัน

**บนแดชบอร์ด**: **Stocks** Single / Multiple / Whole lake → ชนิดไฟล์ → **Mode** Dry run → Start dry run → ดูรายการ → **Apply** → Start apply

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\ocr_lake.py                       # dry run ทั้งคลัง ไม่เขียนอะไร
python -X utf8 scripts\ocr_lake.py RJH,VIH --apply       # สร้าง .txt ที่ขาดให้หุ้นเหล่านี้
python -X utf8 scripts\ocr_lake.py --apply --kinds pdf-text
```

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- เลือกเฉพาะไฟล์ที่ **ยังไม่มี** `.txt` คู่ ไฟล์ที่มีแล้วไม่ถูกแตะ
- เขียนแบบสร้างใหม่อย่างเดียว (`.txt` ที่มีอยู่ไม่ถูกเขียนทับ ต้นฉบับไม่ถูกแก้)
- OCR ไม่เจอข้อความ → ไม่เขียนไฟล์ ขึ้น "no text found"

## ข้อควรรู้

- ตั้งแต่ 20 พ.ย. 2569 ไฟล์ PDF / รูปที่เข้ามาใหม่ผ่าน fetch_set และ Add material ได้ `.txt` ทันทีอยู่แล้ว เครื่องมือนี้ใช้เก็บตกไฟล์เก่า
- OCR อ่านได้แค่ **ตัวอักษร** ในภาพ กราฟได้แค่ป้ายและตัวเลข ตารางอาจสลับคอลัมน์ ภาษาไทยผิดได้ ตรวจตัวเลขกับต้นฉบับก่อนใช้
- ต้องติดตั้ง Tesseract สำหรับ Windows **พร้อมภาษาไทย** (`tha`) เอง ถ้าไม่มี รันได้แค่ `pdf-text`
