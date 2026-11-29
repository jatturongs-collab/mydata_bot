# คู่มือ: Tools → Fetch_Web (fetch_web.py) — เก็บรายงานจากหน้าเว็บรวมบทความ

แดชบอร์ด: หน้า **Fetch → แท็บ Tools → Fetch_Web** · โค้ด `scripts\fetch_web.py`

## ทำอะไร

เปิดหน้าเว็บที่รวมรายงาน (เช่นหน้า "insights" / research) ตามลิงก์ไปทีละรายงาน แล้วบันทึกแต่ละรายงานเป็นสามแบบ
ในโฟลเดอร์ที่เลือก: `.html` (หน้าเว็บ), `.pdf` (พิมพ์จากเบราว์เซอร์), `.md` (ข้อความ + ตาราง)

## เอาข้อมูลจากไหน

- URL หน้ารวมรายงานที่เจ้าของใส่ เช่น `https://abcdfundth.com/insights` (URL ที่ใช้แล้วเก็บใน `data\fetch_web\sites.json` กด **Use** เพื่อใช้ซ้ำ)
- ลิงก์ที่นับเป็นรายงาน: เว็บเดียวกัน ไม่ใช่ไฟล์ภาพ / css และ (ถ้าไม่กำหนด Only links containing) path ลึกอย่างน้อย 3 ชั้น
  เช่น `/reports/2026/11/<ชื่อ>/` หน้าเมนูอย่าง `/about.html` จะไม่ถูกเลือก

## ไฟล์ที่ได้

- ในโฟลเดอร์ปลายทาง (ต้องอยู่ใน `D:\data_lake\` เช่น `D:\data_lake\HK\China_school`):
  `YYYY-MM-DD_WEB_<ชื่อ>.html`, `.pdf`, `.md` (วันที่จาก article:published_time, `<time>` หรือ `/YYYY/MM/` ใน URL)
- `<ปลายทาง>\_fetch_web_index.csv`: หนึ่งแถวต่อรายงาน (วันที่ ชื่อ URL ไฟล์ sha256 สถานะ)
- `data\fetch_web\index.jsonl`: ดัชนีรวมทุกโฟลเดอร์

## ทำเสร็จแล้วดูได้อย่างไร

- แท็บแสดงความคืบหน้าและ log · เปิด `_fetch_web_index.csv` ในโฟลเดอร์ปลายทาง
- เปิดไฟล์ `.md` อ่านเร็ว หรือ `.pdf` ดูแบบหน้ากระดาษ

## วิธีรัน

**บนแดชบอร์ด**: ใส่ **IR page URL** → **Save to folder** (กด **Browse…** เลือกโฟลเดอร์ได้) → (ถ้าต้องการ) Only links containing
เช่น `/reports/`, Show browser → **Find links** (ดูรายการลิงก์ ไม่ดาวน์โหลด) → **Start download**

**บนบรรทัดคำสั่ง**

```
python -X utf8 scripts\fetch_web.py --url https://abcdfundth.com/insights --dest D:\data_lake\HK\China_school
python -X utf8 scripts\fetch_web.py --url ... --dest ... --list-only        # ดูลิงก์อย่างเดียว
python -X utf8 scripts\fetch_web.py --url ... --dest ... --match /reports/  # เฉพาะลิงก์ที่มี /reports/
```

## วิธีป้องกันการโหลดซ้ำ (how to prevent duplication load)

- URL ที่อยู่ในดัชนีของโฟลเดอร์นั้นแล้ว (และไฟล์ยังอยู่) → ข้าม
- หน้าที่ข้อความตรงกับที่บันทึกไว้แล้วทุกไบต์ (sha256 ของข้อความ) → ข้าม แม้ URL ต่าง
- ไม่เขียนทับไฟล์เดิม ชื่อชนได้ `_v2` · ปลายทางต้องอยู่ในคลังเท่านั้น
- ดึงสุภาพ: User-Agent จริง เว้นระยะระหว่างหน้า ทีละหน้า

## ข้อควรรู้

- ใช้กับเว็บรวมบทความที่ไม่ใช่หุ้นรายตัว (เช่น กองทุน / ธีมอุตสาหกรรม) เอกสาร IR ของบริษัทใช้ Fetch_IR_web
- ไฟล์ที่ได้เป็นความเห็นของผู้เขียน ไม่ถูกแพ็กเข้า NotebookLM อัตโนมัติ
