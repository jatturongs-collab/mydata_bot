# คู่มือ: Tools → Fetch_IR_web (fetch_ir_web.py) — เอกสารจากหน้า IR ของบริษัท

แดชบอร์ด: หน้า **Fetch → แท็บ Tools → Fetch_IR_web** · โค้ด `scripts\fetch_ir_web.py`

## ทำอะไร

อ่านตารางเอกสารบนหน้าเว็บนักลงทุนสัมพันธ์ (IR) ของบริษัท ทั้งหน้าไทยและอังกฤษ ดาวน์โหลด PDF ทุกไฟล์ลงที่พักไฟล์ เทียบไบต์กับคลัง
แล้วคัดลอกเฉพาะไฟล์ใหม่เข้าคลัง ทำสองขั้นเหมือน Migration: **Dry run** แล้ว **Apply**

## เอาข้อมูลจากไหน

- URL หน้า IR ที่เจ้าของใส่เอง (เช่น หน้า Presentations and webcast) หนึ่งหุ้นใส่ได้หลาย URL
- URL ที่บันทึกไว้อยู่ใน `data\ir_web\sites.json` (ปุ่ม Save URLs) เจ้าของเป็นคนดูแลรายการนี้
- อ่านทุกแถว `<tr>` ที่มีวันที่ + ลิงก์ PDF · หน้าที่ไม่มีตาราง ใช้ทุกลิงก์ PDF กับวันที่ใกล้ที่สุดก่อนหน้า
- วันที่ `16/11/2569` → `2026-11-16` · ถ้าไม่มีวันที่ ใช้โฟลเดอร์ `/uploads/YYYY/MM/` ของเว็บ (บันทึกว่า "date from url")

## ไฟล์ที่ได้

- **คลัง** `D:\data_lake\TH\<T>\transcripts\YYYY-MM-DD_IR_<ชื่อ>.pdf` + `.txt` คู่ (มีเลขหน้า)
  เอกสาร AGM (หนังสือเชิญ / รายงานการประชุม) เป็น `YYYY-MM-DD_AGM_<ชื่อ>.pdf` (โฟลเดอร์ transcripts ตั้งแต่ 20 พ.ย. 2569)
- **ที่พักไฟล์** `data\ir_web\<T>\cache\` (ไม่ใช่คลัง)
- **แผน** `data\ir_web\<T>\plan.csv`: สถานะต่อไฟล์ NEW / DUP_LAKE (มีในคลังแล้ว) / DUP_RUN (ซ้ำในรอบนี้) / NEEDS_DATE / FAILED
- **รายการเต็ม** `data\ir_web\<T>\index.csv`: วันที่ ชื่อไทย + อังกฤษ หมวด ลิงก์ webcast

## ทำเสร็จแล้วดูได้อย่างไร

- แท็บแสดงจำนวนตามสถานะและ log · เปิด `data\ir_web\<T>\plan.csv` ก่อน Apply
- หลัง Apply: `<T>\MANIFEST.md`, การ์ด Readiness
- เอกสาร IR ถูกแพ็กเข้า NotebookLM: ครั้งแรกรวมเป็นแหล่งเดียว `<T>_IR_<ปี>-<ปี>.txt` (ไม่เกิน 500K คำ) ครั้งต่อไปเพิ่ม `<T>_IR_update_<วันที่>.txt`

## วิธีรัน

**บนแดชบอร์ด**: พิมพ์ **Ticker** → ใส่ / เลือก URL (Save URLs) → **Mode** Dry run → Start dry run → อ่านผล → **Apply** →
เปิด **I reviewed the dry run** → Start apply

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\fetch_ir_web.py TASCO --url https://www.tipcoasphalt.com/presentations-and-webcast/ --url "https://...?lang=en"
python -X utf8 scripts\fetch_ir_web.py TASCO            # dry run ด้วย URL ที่บันทึกไว้
python -X utf8 scripts\fetch_ir_web.py TASCO --apply    # คัดลอกแถว NEW ของ dry run ล่าสุดเข้าคลัง
```

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- Dry run แฮชทุก PDF แล้วเทียบกับคลัง: ไบต์ตรงกัน = DUP_LAKE ไม่คัดลอก
- PDF เดียวกันบนหน้าไทยและอังกฤษ (หรือสองแถว) = **ไฟล์เดียว** ชื่อทุกภาษาเก็บใน index.csv
- Apply คัดลอกเฉพาะแถว NEW และลงทะเบียน sha ใน registry · ไม่เขียนทับ ไม่ลบ
- ดาวน์โหลดสุภาพ: User-Agent จริง เว้นระยะทุกคำขอ ไม่เกิน 8 เธรด

## ข้อควรรู้

- เอกสาร IR เป็นคำพูดของบริษัท (management claims) ตรวจตัวเลขกับงบเสมอ
- URL ต่อหุ้นเจ้าของเป็นคนเลือก อย่าเปลี่ยนเองโดยไม่ได้ถาม
