My suggestion is one front-page guide, doc\MANUAL.md, of about 150–200 lines:

1# เขียน manual เป็น general 
Fetch ทำหน้าทีการดึงข้อมลูใส่ 
D:/data_lake
script อาศัยอยู่ใน 
D:\.AI\mydata_bot\

ถูกสร้างมาเป็น dashboard UI.

data ที่ดึงมีอะไรบาง ?
Where files go and what goes to NotebookLM: the table above.

for example: VIH

/mnt/d/data_lake/TH/VIH/
├── _nlm_staged
├── filings  < what file inside eg, FS/FS2/ MD&A ?? >
├── references
│   ├── guru
│   │   └── pop
│   └── oppday_text
└── transcripts


2# เขียนอธิบาย Fetch



2.A1# เขียนอธิบาย Fetch_set/Fetch_set
2.A2# เขียนอธิบาย Fetch_set/Fetch_update
2.B1# เขียนอธิบาย Fetch_thaivi/Fetch_thaivi
2.B2# เขียนอธิบาย Fetch_thaivi/ < reserved for future>
2.C1# เขียนอธิบาย Fetch_broker/Fetch_broker
2.C2# เขียนอธิบาย Fetch_broker/Tisco/ <Tisco Broker require MFA login>
2.D1# เขียนอธิบาย new_stock
2.D2# เขียนอธิบาย new_stock2/ < reserved for HK/VN/US stock>
2.C1# เขียนอธิบาย Tools/Migration
2.C2# เขียนอธิบาย Tools/Fetch_IR_web/Fetch_IR_web
2.C3# เขียนอธิบาย Tools/Fetch_IR_web/Fetch_Web
2.C4# เขียนอธิบาย Tools/Fetch_IR_web/Fetch_OCR

For example:

2.C1# เขียนอธิบาย Fetch_broker/Fetch_broker
fetch_broker: research emails (Outlook, Gmail), Settrade consensus + broker portals, sector papers, reading cards, and broker_research.md. Runs weekdays 12:30 by itself (task "MyData fetch_broker")
ตัวอย่าง
D:\data_lake\TH\BH\references

/mnt/d/data_lake/TH/VIH/references/
├── 2026-01-30_BROKER_LHS_LHS_VIH_332284.card.md
├── 2026-01-30_BROKER_LHS_LHS_VIH_332284.pdf
├── 2026-01-30_BROKER_LHS_LHS_VIH_332284.txt
├── 2026-03-02_BROKER_LHS_LHS_VIH_336441.card.md
├── 2026-03-02_BROKER_LHS_LHS_VIH_336441.pdf
├── 2026-03-02_BROKER_LHS_LHS_VIH_336441.txt

2.C2# เขียนอธิบาย Fetch_broker/Tisco/ <Tisco Broker require MFA login>

# คู่มือ: Tisco broker fetch — บทวิเคราะห์หุ้นรายตัวของ บล.ทิสโก้

เริ่มใช้ 21 พ.ย. 2569 · โค้ด `scripts\tisco_db.py` (บันทึกการโหลด, ตัวรับไฟล์) + `scripts\fetch_broker.py --step tisco` (แจกเข้าคลัง) + แท็บ **Tisco** ในแดชบอร์ด

## ทำอะไร

ดาวน์โหลดบทวิเคราะห์หุ้นรายตัว (Company Report) ของ บล.ทิสโก้ เป็น PDF แล้วแจกเข้าโฟลเดอร์ของหุ้นในรายชื่อที่เลือก PDF ที่เหลือย้ายไปเก็บที่ G: เพื่อไม่ให้กินพื้นที่เครื่อง

```
เบราว์เซอร์ที่ล็อกอิน Tisco ──► tisco_db.py serve (ตัวรับไฟล์บนเครื่อง 127.0.0.1)
                               ├─► D:\data_lake\etc\tisco_broker\         กล่องรับ (inbox) ชั่วคราว
                               └─► data\tisco.db                           บันทึกทุกฉบับที่โหลดแล้ว
fetch_broker.py --step tisco ──► D:\data_lake\TH\<TICKER>\references\      หุ้นในรายชื่อที่เลือก (ค่าเริ่มต้น holdlist)
                               └─► G:\My Drive\data_lake\etc\tisco_broker\ คลังสำรอง (a
```




สร้าง manual  write into D:\.AI\mydata_bot\doc 
ตามแต่ล่ะ Function as following,

Fetch_set_Fetch_set < Existing fetch_set_MANUAL.md ,you can revise >
Fetch_set_Fetch_update
Fetch_thaivi_Fetch_thaivi
Fetch_broker_Fetch_broker
Fetch_broker_Tisco
new_stock
Tools_Migration
Tools_Fetch_IR_web
Tools_Fetch_Web
Tools_Fetch_OCR


Manual แต่ล่ะอัน
อธิบายสั้นว่ามีหัวข้ออะไรบาง:

คู่มือ:
ทำอะไร:
เอาข้อมลูจากไหน: 
ไฟล์ที่ได้: 
ทำเสร็จแล้วดูได้อย่างไร:
วิธีรัน:
how to prevent duplication load:


ตัวอย่าง :
D:\.AI\mydata_bot\doc\fetch_thaivi_MANUAL.md


หลังจากได้สร้าง manual จนครบก็ทำ manual สรุป Fetch.md 
Card, index, pack and build: short definitions.
ยกตัวอย่างที่ใช่ประจำบ่อย frequency case
-new stock (recommend "new_stock" or option fetch_set )
-new FS /MD&A (recommend "fetch_update" or option fetch_set  ) 
-new oppday  (recommend "fetch_update" or option fetch_set  )
-case ที่ต้องทำการ upload เข้า NLM มีอะไรบาง


แล้วทำ index.html link file ที่สามารถเปิดได้แต่ล่ะอัน 

แล้วเอาไปวางใน dashboard ซ้ายมือล่างสุด name "manual" or "Doc." ดี 


Pending:

Readiness lights: what each one means and how to fix it.
I still not sure about left Menu like "Status",Readiness,Broker Paper


pending
1#
schedule of fetch Broker,thaivi,Set_news ,Let start from holdstock.txt
วิธีตั้งเวลาเปิดเครื่องอัตโนมัติบนบอร์ด MSI (MS-7D48)
สลับไปโหมด Advanced: ไปยังเมนู Power Management:คลิกที่เมนู SETTINGS (ฝั่งซ้าย) เลือก Advanced
ตั้งค่าเวลาเปิดเครื่อง:มองหาหัวข้อ Resume By RTC Alarm (ค่าเดิมมักเป็น Disabled) ให้กด Enter แล้วเปลี่ยนเป็น [Enabled]
หลังจากเลือก Enabled จะมีตัวเลือกเวลาโผล่ขึ้นมา:RTC Alarm Date: ให้เลือกเป็น [Every Day] (ทุกวัน)
RTC Alarm Hour / Minute / Second: ใส่เวลาที่ต้องการให้เครื่องเปิดอัตโนมัติ (เป็นระบบเวลา 24 ชั่วโมง เช่น ต้องการเปิด 08:30 น. ให้ใส่ Hour = 08, Minute = 30, Second = 00)
เลือก Wake Up Event Setup

I plan to have schedule from WSL .


jattu@PLEX-Server-001:/mnt/c/WINDOWS/system32$ crontab -l

Fetch_set_news : Need to setup news dashboard
Fetch_thaivi_Fetch_thaivi
Fetch_broker_Fetch_broker
#Fetch_broker_Tisco
#new_stock
#Tools_Migration
Tools_Fetch_IR_web
Tools_Fetch_Web
Tools_Fetch_OCR





2# 
replicate dake_lake in G:\My Drive\data_lake from

3# migrate date of data from

G:\My Drive\00_AI_Project\Thstock
to 
G:\My Drive\data_lake\TH

4#

5#


change G:\My Drive\data-lak to G:\My Drive\data_lak
=============================================================


ยกตัวอย่างที่ใช่ประจำบ่อย frequency case
-new stock (recommend "new_stock" or option fetch_set )
-new FS /MD&A (recommend "fetch_update" or option fetch_set  ) 
-new oppday  (recommend "fetch_update" or option fetch_set  )
-case ที่ต้องทำการ upload เข้า NLM มีอะไรบาง

Card, index, pack and build: short definitions.

Readiness lights: what each one means and how to fix it.

Links to the detailed per-tool manuals.
แต่ล่ะ tools ไว้ทำอะไร

อธิบายคราว

fetch_set:fetch_set/fetch_update
fetch_Thaivi:
fetch_broker:fetch_broker/Tisco <Tisco need MFA login>
new_stock: new_stack fetch everything/ Initial stock/ batch fetech with file listed stock/
Tools:/ migration from G:\My Drive\00_AI_Project\Thstock/Fetch_IR_Web/Fetch_Web/OCR


I still not sure about left Menu like "Status",Readiness,Broker Paper
 
Readiness: 74 lines.
OCR: 52 lines.
update_stock: 36 lines.


Pending เดียวจะสร้าง schedule and calendar แต่จะให้ WSL เป็นตัวดึงเปิด 
PC set ด้วย BIOS 08:00 AM and start WLS.



“I have X, what do I click?” The scenario list from your first message (new stock, new quarter, Oppday, JUMP+, broker, guru, IR, CV, Myself, pictures), one line each.
Where files go and what goes to NotebookLM: the table above.
Card, index, pack and build: short definitions.
Readiness lights: what each one means and how to fix it.
Links to the detailed per-tool manuals.





D:\.AI\mydata_bot\doc


fetch_broker : add fetch_broker function in Mydata_bot and Mydata_bot dashboard

Read `/mnt/c/ai/AGENTS.md` and `/mnt/c/ai/script/fetch_paper/BLUEPRINT.md` first.

We are improving the broker research pipeline in `/mnt/c/ai/script/fetch_paper/` and `/mnt/c/ai/script/fetch_email/`.
All 5 pipeline steps (`email` -> `sector` -> `consensus` -> `pack` -> `export`) and the SQLite database (`~/stock_data/broker_research.db`) are already in place and tested via `pytest` in `/mnt/c/ai/script/fetch_paper/tests/`.

### Task: Upgrade Step 4 (`paper_pack.py`) & Step 5 (`broker_export.py`) Card Formatting

1. **Inspect Page-1 Text Structure Across Brokers (`paper_pack.py`):**
   - In Yuanta PDFs (e.g. `/mnt/c/ai/Thstock/BH/paper/YUANTA_BH_20260730_7_260730075148_kpm7J.pdf`), PyMuPDF (`doc[0].get_text()`) outputs the DW disclaimer + shareholder sidebar first (lines 1–32), then the right-column body paragraphs (lines 33–80), and then the left-column Executive Summary box (`Thailand: ...`, `Company update`, `BUY (Maintain)`, `TP upside`, `Close`, `Price (THB)`, `12M Target (THB)`, `Previous Target (THB)`, `What’s new?` bullets `►`, and `Our view` bullets `►`) at lines 83–112.
   - Because `card_text()` previously kept the DW disclaimer and cut off at `CARD_CHARS = 3200`, it truncated Page 1 before reaching `What’s new?` and `Our view`.

2. **Update `paper_pack.py` (`card_text` and `RE_DROP`) so `<name>.card.md` produces a clean, structured card containing:**
   - **Top Metadata / Valuation Header** (when present on Page 1):
     - Sector, Date, Report Type (`Company update`, etc.)
     - Rating (`BUY (Maintain)`, etc.), `TP upside (downside)`, `Close`, `Price (THB)`, `12M Target (THB)`, `Previous Target (THB)` (or `Fair price` / `Target Price` for PI, KS, ASPS, FSSIA, BLS).
   - **Executive Summary Bullets Placed First:**
     - Extract and place `What’s new?` and `Our view` (Yuanta), `Investment Topics` and `Valuation and Recommendation` (KS), `Flash Points` / `Impact Insight` / `Execution` (ASPS), or top highlight bullets (FSSIA / BLS / PI) at the top of the card, joining wrapped bullet lines cleanly into full bullet points.
   - **Detailed Page-1 Body Paragraphs Below:**
     - Include the cleaned Page-1 body paragraphs below the executive summary bullets (increase `CARD_CHARS` to `4500` if needed so both the executive summary box and the Page-1 body paragraphs fit without truncation).
   - **Strict Noise Stripping (`RE_DROP` & Table Filter):**
     - Strip Thai/English legal & DW disclaimers (`ใบสำคัญแสดงสิทธิ์อนุพันธ์`, `Derivative Warrants`, `Market Maker`, `Structure note`, `หนังสือชี้ชวน`), analyst contact/registration blocks (`Research Analyst:`, `เลขทะเบียนนักวิเคราะห์`, `จัดทำโดย`, `ที่มา : สายงานวิจัย`), shareholder/sidebar labels (`Bloomberg code`, `Market cap (THBmn)`, `Corporate Gov.Rating`, `6M avg. daily turnover`, `Outstanding shares`, `Free float`, `Major shareholders`, `Thai NVDR`, `KEY STOCK DATA`, `Financial outlook (THBmn)`, `Year to Dec`), and trailing financial table rows.

3. **Keep `broker_export.py` Anti-Bias Scrubbing Intact:**
   - Ensure `Thstock/<TICKER>/paper/broker_research.md` generated by `broker_export.py` continues to strip all target prices, ratings (`BUY`/`HOLD`/`SELL`/`ซื้อ`/`ถือ`/`ขาย`), and upside percentages (`strip_views` and `clean_title`), while keeping the `What’s new?` operational bullets and body extracts.
   - Keep target prices and ratings in `_pack/<name>.card.md` and `data/broker/broker_digest.md`.

4. **Verification:**
   - Back up `paper_pack.py` and `broker_export.py` to `/mnt/c/ai/backup/script/fetch_paper/` before editing.
   - Run `/home/jattu/portfolio-venv/bin/python -m pytest -p no:cacheprovider tests -q` in `/mnt/c/ai/script/fetch_paper` and ensure all tests pass (plus add a unit test verifying Yuanta's `What’s new?` + `Our view` + body extraction).
   - Re-pack and export `BH` (`python3 fetch_paper.py --step pack export --ticker BH` with `--force` or updated `META_VERSION` so existing cards rebuild) and show the resulting `Thstock/BH/paper/_pack/YUANTA_BH_20260730_7_260730075148_kpm7J.card.md` and `Thstock/BH/paper/broker_research.md`.
   
   
   
-I would like to migrate G:\My Drive\00_AI_Project\.agents\skills\fetch_thaivi\skill into   D:\.AI\mydata_bot
-fetech_thaivi, the existing script is in this folder that have been use folder= /mnt/d/ai/script/fetch_thaivi/fetch_thaivi.py

detail in skill in here.

G:\My Drive\00_AI_Project\.agents\skills\fetch_thaivi


example of file.

G:\My Drive\00_AI_Project\Thstock\BH\fetch_thaivi



-fetch_broker the existing script is in this folder that have been use folder=  /mnt/d/ai/script/fetch_paper/fetch_paper.py

-I plan to have both fetech run daily 08:00 AM and 08:00 PM for holdstock.txt

-There are existing raw data in this folder that you can migrate first and then do the fetch and append.

G:\My Drive\00_AI_Project\Thstock\BH\paper

G:\My Drive\00_AI_Project\Thstock\BH\fetch_thaivi

-option I'm not sure if it useful or waste of resource. can you help decide pros and cons 
in case I would like to collect or record those fetech_thaivi and  fetch_broker.

In fetech_thaivi there are filter and critirial .
in fetch_broker perhaps the 1-2 page is the information that useful. 










Broker papers
Thaivi

jattu@PLEX-Server-001:/mnt/d/ai/script/fetch_thaivi$ ls -l
total 1008
drwxrwxrwx 1 jattu jattu   4096 Oct 18 22:05 Readme

fetch_thaivi.py


Dashboard missing 
Not built yet
Filings (statements, MD&A, One-Report)
Oppday transcripts
Broker papers
Thaivi

NotebookLM sync

Fetch from other Web.

list TH stock
fetch-all-1-click


thaivi=A458838


in fetch_set TAB , I would like to add fetch_set with option for example , overwrite :Overwrite existing files  ,--period PERIOD eg, 2569
you can have look in fetch_thaivi_MANUAL.md and offer me the idea .


Here is idea of new requirement.
Let discuss

-auto or select  of  NotebookLM อัปเดตอัตโนมัติ — ถ้ามีไฟล์ใหม่เข้า lake ให้รัน:
-new stock , run fetch_set/fetch_thaivi/fetch_broker
-check the raw data, index have been update after manual fetch_xxx  is readiness 



========================================================================
The "Fetch" in dashbaord are mainly purpose to collect information with UI interface and check the status of information include of data readiness,consistancy for skill and agents to
access and use with less effort . We would like to be cleancing data and as much much raw data to AI to analyst .


Dashboard ,"Fetch",  TAB "Tools"
สร้าง new TAB call "Fecth_IR_web" function สำหรับ ดึงข้อมูลจาก web site .

ตัวอย่าง หุ้น TASCO ผมใช่ AGY ดึง PDF file จาก https://www.tipcoasphalt.com/presentations-and-webcast/ (ทั้งหน้าภาษาไทยและอังกฤษ)


here is additional information
ดึงตารางเอกสารจากหน้าเว็บ https://www.tipcoasphalt.com/presentations-and-webcast/ (ทั้งหน้าภาษาไทยและอังกฤษ) แปลงวันที่จาก DD/MM/2569 เป็น 2026-MM-DD_<ชื่อไฟล์>.pdf และดาวน์โหลดแบบขนาน (8 Threads) ลงใน D:\Thstock\TASCO\presentations_and_webcast\:

-question1# can it handle with python script ? because sometime I not sure the title and information. 
-question2# where should we put those information into filings/references/transcripts/


python3 -c '
import os, re, json, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

out_dir = "/mnt/d/Thstock/TASCO/presentations_and_webcast"
os.makedirs(out_dir, exist_ok=True)

def fetch_html(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")

html_th = fetch_html("https://www.tipcoasphalt.com/presentations-and-webcast/")
html_en = fetch_html("https://www.tipcoasphalt.com/investor-relations/publications/presentations-and-webcast/?lang=en")

def parse_table(html):
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    items = []
    for r in rows:
        cols = re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
        if len(cols) >= 2:
            date_raw = re.sub(r"<[^>]+>", "", cols[0]).strip()
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", cols[1]).strip())
            cat = re.sub(r"<[^>]+>", "", cols[2]).strip() if len(cols) >= 3 else ""
            hrefs = re.findall(r"href=[\"\x27]([^\"\x27]+)[\"\x27]", r)
            pdfs = [h.strip() for h in hrefs if ".pdf" in h.lower()]
            vids = [h.strip() for h in hrefs if ".pdf" not in h.lower()]
            items.append({"date_raw": date_raw, "title": title, "cat": cat, "pdfs": pdfs, "vids": vids})
    return items

def to_iso_date(d_str):
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", d_str)
    if m:
        day, mon, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if yr > 2400: yr -= 543
        return f"{yr:04d}-{mon:02d}-{day:02d}"
    return "0000-00-00"

seen_urls = {}
for it in parse_table(html_th) + parse_table(html_en):
    iso = to_iso_date(it["date_raw"])
    for p in it["pdfs"]:
        if p not in seen_urls:
            base = os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(p).path))
            base = re.sub(r"[^\w\.\-\(\) ]+", "_", base)
            fname = f"{iso}_{base}" if iso != "0000-00-00" else base
            seen_urls[p] = {"url": p, "iso_date": iso, "date_raw": it["date_raw"], "title": it["title"], "category": it["cat"], "filename": fname, "videos": it["vids"]}

def download_one(meta):
    dest = os.path.join(out_dir, meta["filename"])
    if os.path.exists(dest) and os.path.getsize(dest) > 1000:
        return meta["filename"], "cached", os.path.getsize(dest)
    parsed = urllib.parse.urlsplit(meta["url"])
    safe_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/:@"), parsed.query, parsed.fragment))
    req = urllib.request.Request(safe_url, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=30).read()
    with open(dest, "wb") as f: f.write(data)
    return meta["filename"], "ok", len(data)

results = []
with ThreadPoolExecutor(max_workers=8) as ex:
    futs = {ex.submit(download_one, m): m for m in seen_urls.values()}
    for fut in as_completed(futs):
        m = futs[fut]
        fn, status, sz = fut.result()
        m["status"], m["size_bytes"] = status, sz
        results.append(m)

results.sort(key=lambda x: (x["iso_date"], x["filename"]), reverse=True)
with open(os.path.join(out_dir, "index.json"), "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
'




===============================================
prompt to ask AI to create js-th-hospital skill for Thai hospital analysis 

I have existing thai-hospital-deepdive  in this folder and I would like migrate into D:\.AI\my_project\my_th_hospital.
or I would like to create the new skill name is "js_th_hospital".
By doing that I use the existing thai-hospital-deepdive and in order to save and optimize the token.
I would like you to think if we can adopt some techinic from exist skill /stock-deepdive:stock-deepdive , /stock-deepdive-lite:deepdive /stock-deepdive-loop.
for example qurry to notebookLM and collect those information.
you can use the question and comment from K.Pop and Eaw.
and you can use thesis
 
G:\My Drive\00_AI_Project\.agents\skills\thai-hospital-deepdive\skill.md
C:\ai\.agents\skills\thai-hospital-deepdive\skill.md
both are same drive and same file.
It's mapping drive.
C:\ai=G:\My Drive\00_AI_Project


Here is report thave been generate it worht to have look and I preper like this format.
G:\My Drive\00_AI_Project\Thstock\RJH\report\deepdive2

source that I have collect from company visit . I wonder where should we put into ,eg reference/cv
G:\My Drive\00_AI_Project\Thstock\RJH\etc\CV-RJH-10-Oct-2026

here is Guru who have analysis K.Eaw comment ,should I put in guru1
G:\My Drive\00_AI_Project\Thstock\RJH\etc\Eaw

othere information from K.Pop may be guru2
G:\My Drive\00_AI_Project\Thstock\RJH\0_readme

and I have learn from deepdive






===================================


L1 — ไม่เชื่อ callout บนสไลด์ | status: new
มี comment เสริม oppday slide only hospital stock .
we can trust the ผู้บริหาร 99% ไม่มีเจตราเสนอข้อมลูอันเป็นเท็จ เป็นเพียง typing error วางผิดต่ำแหน่ง
แต่เราตรวจสอบ ไม่จำเป้นต้องตรวจแล้วตรวจอีกเสีย token
for exameple:
Social Security Revenue = 630.01  (THB Million )
Non-SW Revenue =381.09 (THB Million )

Social Security Revenue มากกว่า Non-SW Revenue
สัดส่วนนี่ ขัดแย้ง NonSw : SW = 62:37 
ใน slide หน้าเดียวกันแสดงข้อมลูขัดแย้ง
คนที่เห็นถ้าเข้าใจ ก็รู้เลย แสดงว่าไม่มีเจตนา คุณพอเข้าใจ logic หรือไม่

ทำไมผมต้องมาคุยกับคุณ สำหรับ L1 เพราะเรื่องนี่ล่ะ ผมก้ไม่รู้ว่า memory.md ที่เขียน มันช่วยได้ไหมสำหรับหุ้น hospital ตัวต่อไป หรือตัวเดิม RJH แต่ว่าเป้น 4/2569 หรือ งบถัดๆๆไป 


L4 — หาเอกสารตามงวด ไม่ใช่ตามชื่อไฟล์ | status: new
Rule: ก่อนเริ่มงวดใด ค้นทั้งโฟลเดอร์หุ้นด้วย *<PERIOD>* (เช่น *Q3-2569*) ไม่ค้นด้วยท้ายชื่อเฉพาะ เช่น *slides*
ผมไม่รุ้ว่าคุณไม่ได้ข้อมลูชุดนี ทั้งทีมีอยู่แล้ว ผมก้ระวังในการ fetch ข้อมลูมาให้
ประเด็นคือผมก็ไม่รู้ว่าคุณได้ข้อมลูอะไร ใช่ข้อมลูอะไร ข้ามข้อมลูอะไร 
แล้วเราจะ check ได้จากไหน ครั่งนีแค่แก้ปัญหาที่เคยเจอ ต่อไปไม่รู้จะไปเจอปัญหาอะไรอีก 

mydata_bot เป็น project สำหรับ fetch ข้อมลูคุณมีอะไรจะบอกเค้าไหม 
ไมว่าจะเป้นเรื่องตั้งชื่อ file index pack  มีอะไรทีต้องปรับปรุง



./report 
file RJH_Deepdive_2569_v4.xlsx
TAB โครงสร้างรายได้รายไตรมาส (Quarterly Revenue Mix)

Q3/2569
ตัวเลขเป็น Blank ตัวเลขไม่ update ใน TAB
ผู้ป่วยนอกทั่วไป (OPD - Non-Capitation)
ผู้ป่วยในทั่วไป (IPD - Non-Capitation)

เกิดจากอะไร ? 


RJH_Deepdive_2569_v5.xlsx

Q3/2569
ตัวเลขเป็น Blank ตัวเลขไม่ update ใน TAB
ผู้ป่วยนอกทั่วไป (OPD - Non-Capitation)
ผู้ป่วยในทั่วไป (IPD - Non-Capitation)

เกิดจากอะไร ? 


./report 
file RJH_Deepdive_2569_v5.xlsx
TAB
ค่าใช้จ่ายตามลักษณะ (Expenses by Nature) — หมายเหตุประกอบงบการเงินประจำปี

ตัวเลขเป็น Blank ตัวเลขไม่ update ใน TAB



===================


/js_th_hospital VIH — full run ไตรมาสล่าสุด

S0: ทำ source_ledger ก่อน แล้วให้ผมดูรายการก่อนเริ่มเขียน
guru คุณ Pop: ใช้ intake_extras.py guru (dry run ก่อน) จาก Thstock\VIH\0_readme\VIH__POP_comment*.txt และ Pop_excel\ ส่วนตารางงบที่คุณ Pop ทำเอง (xlsx, financials) ให้ถามผมก่อนว่าจะนับเป็นความเห็นหรือไม่
thesis: ใช้ Thstock\VIH\VIH_thesis.md เป็นฐาน แล้วร่าง references\thesis.md ใน lake ให้ผมอนุมัติ
render ด้วย --version = เลขล่าสุดใน Thstock\VIH\report\VIH_DeepDive_Report_2569-v39.md




ถ้า preflight หรือ hook พังเอง จะให้บล็อกไว้ก่อนหรือปล่อยผ่าน
>> block ก่อน ถ้าผมลองแล้วเข้าใจ ผมอาจแก้ไขให้ผ่าน
ใครปลดการบล็อกได้
>> user
จุดตรวจชุดแรกเอากี่ข้อ
>> ผมไม่รู้ว่าคุณถามถึงอะไร 
จะโหลด memory.md อัตโนมัติทุก session หรือไม่ ไฟล์ตอนนี้ 8.5 KB คิดเป็นราว 2–3 พัน token ต่อ session
>> สรุปให้หน่อยได้ไหมว่า ผมควรเปิด sesssion เพื่อ save token หรือว่าคุยต่อ อันไหนจะเปลื้ยงกว่ากัน 


Requirement as following, 3 ข้อ

1#

file:///D:/.AI/my_project/my_th_hospital/reports/RJH/RJH_DeepDive_Report_2569-v17.html
2.1 เหตุการณ์สำคัญรายปี — ตัวเลขข้างเหตุการณ์ที่อธิบายมัน
ต่อจาก ปี 2568

ให้สรุปเป็นราย ไตรมาส
Q1/2569
Q2/2569
Q3/2569
Q4/2569


2# เอกสาร  
D:\data_lake\TH\RJH\transcripts\2026-11-15_Oppday_Q3-2569_slides.pdf 
D:\data_lake\TH\RJH\transcripts\2026-11-16_Oppday_Q3-2569.md
D:\data_lake\TH\RJH\references\oppday_text\2026-11-16_11988.txt

คุณสร้าง report ตาม 
page5#page6#
Hospital Revenue
page7#
OPD -Non SW Patients
page8#
OPD Utilization Rate All Sectors

page9#
IPD Non SW Patients

page10#
IPD Utilization Rate All Sectors
พร้อมคำอธิบาย

3# เอกสาร 
report ผู้ประกันตน ทุกอันทำให้ละเอียดที่สุดเท่าทีจะทำได้ ลองนำเสนอ idea 

ผมอนุญาติให้คุณถามเพิ่มได้ 










9M/2569	+24.4%	+111.0%	31.1%	⚑ รายการพิเศษ 2026Q2: ค่าใช้จ่ายปรับปรุงรายได้ประกันสังคมที่บันทึกสูงเกินใน Q1 ~0.9 ลบ. ก่อนภาษี (MD&A Q2/2569 หน้า 2; Oppday L217-221) (หลังภาษี -0.72 ลบ.)




=============================================

เพิ่ม tab name "fetch_update"  ใต้ fetch_set TAB.
ทำเหมือน "Migration Raw" ใต้ TAB Tools

Stocks : single/Multiple
Ticker : VIH
Mode: เลือก Quarter, Year 2569, Quarter Q3 (หรือ Latest ซึ่งช่วงนั้นก็คือ Q3-2569)
Update_Case: see below

Case	"FS/MD&A"	"Oppday/Oppday Transcription" 	"Annual_report/One_Report"
1		x		
2		x				x	
3		x				x								x
4						x	
5						x								x
6														x
7    make it free choice			
x mean select

example click "1" mean fetch_set only 		"FS/MD&A"	
example click "2" mean fetch_set 		"FS/MD&A"	and  "Oppday/Oppday Transcription"
example click "6" mean fetch_set only "Annual_report/One_Report"


After fetch finish: NotebookLM:
Auto<Default> = ดึงเสร็จแล้ว pack แบบ delta และอัปขึ้น notebook ให้เลย
Ask  = ดึงเสร็จแล้วการ์ด readiness ด้านล่างจะขึ้น 🔵 nlm_pack (รออัปเดต NLM ไม่ใช่ error) ให้คุณกด Update NotebookLM เอง

after select above 
กด Start fetch_update

มี logfile มี status บอก success or not success and error detail.







references\2026-11-18_BROKER_LHS_VIH_18112026.pdf
ignor,



ถ้าอนุมัติ ผมจะทำตามลำดับนี้:

เขียน L12 ลง memory.md
แก้สคริปต์และ test แล้ว commit
ปรับสถานะ L12 เป็น promoted
เติม external ใน narrative VIH (โพสต์ Pop และ LHS 16 พ.ย.) แล้วรัน check ให้ CLEAN และ render v4
รัน RJH ด้วยด่านเดียวกัน ถ้ามีโบรกเกอร์ RJH ที่ออกหลังสิ้นงวด



============================================
let summarize the scenario,
1# I have new stock and I would like to fetch into data-lake , how to do click New Stock and input the name of ticker ?
2.A# I have FS/MD&A of Q3/2569 no oppday  how to do click New Stock and input the name of ticker ?
2.B# How do I do with nlm update ?
3.A# after No2# for 30 days ,I got oppday of Q3/2569, What I should update ?
3.B# I have jump plus ,What I should update ?
4.A# I have broker  PDF/JPG file ,how do I update ?
4.B# I have comment  file ,how do I update ?
4.C# I have guru comment ,how do I update ?
4.D# I have news ,how do I update ?
4.E# I have web_cast/IR inteview ,how do I update ?
4.F# I have CV inteview ,how do I update ?
4.G# I have playbook ,how do I update ?
5# No3# and No4# , do I need to build or pack ? what is different ?




regarding to Readiness,
should add option check for additional , guru,webcast,cv,playbook ?
how does it check ?
I mean all file should have *txt or *md file, the naming, the card, pack or index or build.
nlm are load correct according to current time.
FS , oppday might missing
annual report might be available .


====================================


change  cv company visit to reference not filling dont upload to nlm.


3.A Oppday arrives 30 days later. Run Quick update
>>how about this Quarterly update ·,can we better use fetch_update ,any comment ?

3.B JUMP+
>>should we improve this because without txt/md file it make skill/agents to word hard or they will skip.

4.A Broker PDF or JPG.
>> need to discuss later push

4.B Comment file.
>> let said I can IR of ticker and I receive the untilization rate or number of IPD.

4.C Guru comment.
>> how about we create function to add for guru1 or guru1 
what is Add material work ?


4.B Comment file. If someone else wrote it, use Add material → SOCIAL or PAPER. If it is your own comment, it belongs in mystock_os\papers\<T>\_analysis\, which is not this bot’s folder.

>> add "Myself" in "Type"
Keep Myself as Top of list,

can you accept the paste picture from snipping clipboard?
or upload a file,
Can you accept jpg and picture file ?


4.F CV (company visit) interview. The type exists (transcripts\cv\
>> can I upload file transcript of cv in Add material ,
add "cv" in "Type" 

add "thaivi_deepdive" in "Type"
I plan to add Thaivi_deepdive transcript into 

AGM/Webcast/IR should add into transcription  and package.


in Fetch_set
Advanced: skip steps, history depth

"Skip steps" change word to "Click to skip"

put small note 

"Click to skip"  : For


Flash or highlight word "Skip"





===============================================
create Alert tab similar with "News status" icon with 2 bell.
monitor
TLWORLDBOND-UH-X NAV price 
current NAV =10.1281 on 19-NOV-2026
give me input threadhold.
Default is 10.0543
when it equal or less than threadhold.
change the bell collor and send the sound for every 10 min. for 6 hours if there not acknowledgement click.


you can get TLWORLDBOND-UH-X NAV price 
From url
https://www.finnomena.com/fund/TLWORLDBOND-UH-X

monitor USD to THB too.
USD to THB 
give me input threadhold.
Default is 33.73
when it equal or less than threadhold.
change the bell collor and send the sound for every 10 min. for 6 hours if there not acknowledgement click.

url=https://www.tradingview.com/symbols/USDTHB/?timeframe=1M . 


monitor
