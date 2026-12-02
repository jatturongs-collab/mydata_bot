# Fetch — สรุปการดึงข้อมูลเข้าคลัง (mydata_bot)

คลังข้อมูลอยู่ที่ `D:\data_lake\TH\<TICKER>\` แบ่งสามโฟลเดอร์:

| โฟลเดอร์ | เก็บอะไร | เข้า NotebookLM |
| :--- | :--- | :---: |
| `filings\` | FS, MD&A, One Report (เอกสารที่บริษัทยื่นทางการ) | ✓ |
| `transcripts\` | Oppday, JUMP+, IR, AGM, webcast ที่ผู้บริหารพูด (คำพูดของบริษัท) | ✓ |
| `references\` | โบรกเกอร์, ThaiVI, ข่าว, guru, CV, Myself, factsheet (ความเห็น) | ✗ |

## คู่มือแต่ละฟังก์ชัน (หน้า Fetch ในแดชบอร์ด)

| แท็บ | คู่มือ | ใช้ทำอะไร |
| :--- | :--- | :--- |
| fetch_set → fetch_set | [fetch_set_MANUAL.md](fetch_set_MANUAL.md) | ดึงงบ / MD&A / One Report / Oppday / JUMP+ / factsheet ตามโหมด |
| fetch_set → fetch_update | [fetch_update_MANUAL.md](fetch_update_MANUAL.md) | ไตรมาสใหม่ หลายหุ้นพร้อมกัน เลือกส่วนด้วย case |
| fetch_set → fetch_sync | [fetch_sync_MANUAL.md](fetch_sync_MANUAL.md) | ตรวจก่อนว่าขาดอะไร แล้วดึงเฉพาะที่ขาด (แทน Quick update) |
| fetch_thaivi | [fetch_thaivi_MANUAL.md](fetch_thaivi_MANUAL.md) | กระทู้ ThaiVI ร้อยคนร้อยหุ้น |
| fetch_broker → fetch_broker | [fetch_broker_MANUAL.md](fetch_broker_MANUAL.md) | บทวิเคราะห์โบรกเกอร์ อีเมล Settrade พอร์ทัล อุตสาหกรรม |
| fetch_broker → Tisco | [Tisco_broker_fetch.md](Tisco_broker_fetch.md) | บทวิเคราะห์ บล.ทิสโก้ (ต้องล็อกอิน) |
| new stock | [new_stock_MANUAL.md](new_stock_MANUAL.md) | หุ้นใหม่ ครบทุกอย่างในครั้งเดียว |
| Tools → Migration Raw | [tools_migration_MANUAL.md](tools_migration_MANUAL.md) | ย้ายไฟล์เก่าจาก Thstock |
| Tools → Fetch_IR_web | [tools_fetch_ir_web_MANUAL.md](tools_fetch_ir_web_MANUAL.md) | เอกสารจากหน้า IR ของบริษัท |
| Tools → Fetch_Web | [tools_fetch_web_MANUAL.md](tools_fetch_web_MANUAL.md) | รายงานจากหน้าเว็บรวมบทความ |
| Tools → OCR | [ocr_lake_MANUAL.md](ocr_lake_MANUAL.md) | ทำ `.txt` ให้ PDF / รูปที่ยังไม่มี |

อื่น ๆ: [readiness_MANUAL.md](readiness_MANUAL.md) (ไฟสถานะ, NotebookLM update) ·
หน้า **Add material** รับของที่ได้มาเอง (Myself, CV, guru, IR, รูปจาก Snipping Tool)

## คำศัพท์: card, index, pack, build

| คำ | คืออะไร | ใครทำ / อยู่ที่ไหน |
| :--- | :--- | :--- |
| **card** | ไฟล์สรุปสั้น `*.card.md` ข้างเอกสารหนึ่งไฟล์ ให้ agent อ่านแทน PDF ทั้งฉบับ | Add material (ข้อมูลพื้นฐาน + "why it matters"), broker_card (เรตติ้ง ราคาเป้า สรุปหน้าแรก) |
| **index** | สารบัญของทุกไฟล์ในคลัง: ชนิด งวด มี `.txt` ไหม ซ้ำไหม | `D:\data_lake\INDEX.csv` (ทั้งคลัง) + `<T>\MANIFEST.md` (คนอ่าน) + `manifest.json` (โปรแกรมอ่าน) |
| **build** | สร้าง index ใหม่จากไฟล์บนดิสก์ (`rebuild_index`) ไม่ใช่ขั้นแยก ทำอัตโนมัติหลังทุกการดึง / เพิ่มไฟล์ | ปุ่ม **Rebuild index** บนการ์ด Readiness ถ้าต้องการเอง |
| **pack** | รวม `filings\` + `transcripts\` เป็นไฟล์ข้อความขนาดพอดี NotebookLM มี `[SOURCE: ไฟล์ \| Page N]` ให้อ้างหน้าได้ ครั้งต่อไปเพิ่มเฉพาะงวดใหม่ (delta) | `nlm_packer` → `<T>\_nlm_staged\` |
| **sync** | อัปโหลดไฟล์ที่ pack แล้วขึ้น NotebookLM และตรวจว่าเข้าแล้ว (pack + sync = `nlm_update`) | ปุ่ม **Update NotebookLM** |

ลำดับที่ agent อ่านหุ้นหนึ่งตัว (ถูกไปแพง): `MANIFEST.md` → `*.card.md` → `.txt` → PDF ต้นฉบับ

## กรณีที่ใช้บ่อย

| สถานการณ์ | แนะนำ | ทางเลือก |
| :--- | :--- | :--- |
| **หุ้นใหม่** (คลังยังไม่มี หรือมีแต่ยังไม่มีงบ) | **new stock** — ครบทุกอย่าง + เพิ่มเข้า watchlist / holdlist | fetch_set โหมด **Full history** (เฉพาะงบ / Oppday ไม่รวม ThaiVI / โบรกเกอร์) |
| **FS / MD&A ไตรมาสใหม่** (หลายหุ้น ช่วงประกาศงบ) | **fetch_update** case 1 (หรือ 3 ถ้าช่วง One Report ออก) งวด Latest | fetch_set โหมด **Quarter** |
| **FS / MD&A หุ้นเดียว** อยากรู้ก่อนว่าขาดอะไร | **fetch_sync** — ไฟแดงบอกว่าขาด ติ๊กดึงเฉพาะที่ขาด | fetch_update หุ้นเดียว |
| **Oppday ใหม่** (ประกาศหลังงบ ~2–4 สัปดาห์) | **fetch_update** case 4 (Oppday อย่างเดียว) | fetch_set Quarter + Also fetch **Transcripts** |
| **JUMP+** | fetch_set Quarter + Also fetch **JUMP+** | fetch_set Full history |
| **ThaiVI / โบรกเกอร์ ประจำสัปดาห์** | fetch_thaivi (Holdlist) · fetch_broker (consensus pack export) | fetch_sync ติ๊ก ThaiVI / Broker |
| **ของที่ได้มาเอง** (IR ตอบคำถาม, guru, CV, รูป) | หน้า **Add material** | — |

กำหนดส่งงบ: ไตรมาส 1–3 ภายใน 45 วันหลังสิ้นไตรมาส · ไตรมาส 4 / งบปี 60 วัน · One Report ภายใน 90 วันหลังสิ้นปี (ราว 31 มี.ค.)
กดก่อนครบกำหนดมักได้ NO_NEW

## เมื่อไรต้องอัปโหลดเข้า NotebookLM

NotebookLM รับเฉพาะ **filings + transcripts** (references ไม่เข้า) ต้อง Update NotebookLM เมื่อมีไฟล์ใหม่ในสองโฟลเดอร์นี้:

1. **หุ้นใหม่ครั้งแรก** — pack ทั้งหมดเป็นชุดแรก (new stock ตั้ง NotebookLM = Auto ได้)
2. **งบ / MD&A ไตรมาสใหม่** — เพิ่มแหล่ง `<T>_FS_<งวด>.txt`, `<T>_MDA_<งวด>.txt`
3. **Oppday ใหม่** (slides / transcript) — `<T>_Oppday_<งวด>.txt`
4. **One Report ปีใหม่**
5. **JUMP+, AGM, webcast ที่ผู้บริหารพูด** (Add material → Video + Company management is speaking)
6. **IR** — ครั้งแรกรวมทุกไฟล์เป็นแหล่งเดียว `<T>_IR_<ปี>-<ปี>.txt` (ไม่เกิน 500K คำ) ครั้งต่อไป `<T>_IR_update_<วันที่>.txt`

**ไม่ต้อง** อัปโหลด: บทวิเคราะห์โบรกเกอร์, ThaiVI, ข่าว, guru, CV, Myself, factsheet

วิธีรู้ว่าต้องอัปโหลด: ไฟ `nlm_pack` / `nlm_book` เป็น 🔵 (รอคุณกดอัปเดต ไม่ใช่ error) บนการ์ด Readiness หรือแถว NotebookLM ในแท็บ fetch_sync
วิธีอัปโหลด: ปุ่ม **Update NotebookLM** · หรือเลือก NotebookLM = **Auto / Upload** ตอนดึง ·
หรือ `python -X utf8 scripts\nlm_update.py <T> --apply`

ข้อจำกัด: สมุดหนึ่งเล่มรับได้ **50 แหล่ง** · แหล่งละไม่เกิน **500K คำ** · ระบบไม่ลบแหล่งเดิมเอง ถ้าเต็มจะหยุดถามเจ้าของ
(เปลี่ยนชื่อสมุดเก่า แล้วให้สร้างเล่มใหม่ — แบบที่ทำกับ TASCO)

## กติกากลาง

- คลังเป็นแบบ **เพิ่มอย่างเดียว**: ไม่เขียนทับ ไม่ลบ ชื่อชนแต่เนื้อหาต่างได้ `_v2`
- ชื่อไฟล์ทุกไฟล์มาจาก `make_name()` ใน `scripts\naming.py`: `YYYY-MM-DD_<TYPE>_<PERIOD>[_subtype][_vN].<ext>`
- ทุกการทำงานบันทึกหนึ่งบรรทัดใน `logs\activity_audit.jsonl`
- ดึงอย่างสุภาพ: เว้นระยะ User-Agent จริง ไม่หลบบอต ถ้าเว็บปฏิเสธหรือขอ CAPTCHA สคริปต์จะหยุด
