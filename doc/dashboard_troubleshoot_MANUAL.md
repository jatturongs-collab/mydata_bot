# Dashboard — เปิดไม่ขึ้น ตรวจอย่างไร

dashboard (Streamlit) เปิดที่ http://127.0.0.1:8888 เริ่มเองตอน logon ผ่าน Task Scheduler ชื่อ **MyDataDashboard**
ใช้ `pythonw` (ไม่มีหน้าต่าง) จึง **มองไม่เห็น error** ถ้าเปิดไม่ขึ้นให้ไล่ตามขั้นข้างล่าง (PowerShell)

## 1. มีอะไรฟัง port 8888 อยู่ไหม

```powershell
Get-NetTCPConnection -LocalPort 8888 -State Listen -ErrorAction SilentlyContinue
```

ว่าง = dashboard ไม่ได้รัน → ไปขั้น 2 · มีแถว = server รันอยู่ ปัญหาอยู่ที่หน้าเว็บ → ไปขั้น 5

## 2. task รันล่าสุดเมื่อไร จบด้วยรหัสอะไร

```powershell
Get-ScheduledTaskInfo -TaskName MyDataDashboard | Select LastRunTime,LastTaskResult
```

| LastTaskResult | ความหมาย |
|---|---|
| `267009` | กำลังรันอยู่ |
| `0` | จบปกติ (Streamlit ไม่ควรจบเอง — มีคนสั่งปิด) |
| `1073807364` (0x40010004) | Windows ปิดจากภายนอก (sign out / shutdown / sleep / kill) **ไม่ใช่ app พัง** และ task จะไม่ restart เองจนกว่าจะ logon ใหม่ |
| `1` หรือเลขอื่น | python จบด้วย error → ไปขั้น 4 ดู error |

## 3. สั่งเริ่มใหม่

```powershell
Start-ScheduledTask -TaskName MyDataDashboard
```

รอ 10–15 วินาที แล้วเช็กว่าตอบไหม (`ok` = ใช้ได้):

```powershell
(Invoke-WebRequest http://127.0.0.1:8888/_stcore/health -UseBasicParsing).Content
```

## 4. ยังไม่ขึ้น — รันแบบเห็นหน้าต่าง

ใช้ `python` แทน `pythonw` เพื่อให้ error พิมพ์ออกมา (ปิดด้วย Ctrl+C):

```powershell
cd D:\.AI\mydata_bot\dashboard; python -X utf8 -m streamlit run streamlit_app.py --server.port=8888 --server.address=127.0.0.1
```

| อาการ | สาเหตุที่พบบ่อย | แก้ |
|---|---|---|
| `Port 8888 is already in use` | มีตัวเก่าค้าง | ดู PID ด้วยขั้น 1 (`OwningProcess`) แล้ว `Stop-Process -Id <PID>` |
| `No module named streamlit` / module อื่น | python คนละตัวกับที่ task ใช้ | `(Get-Command pythonw.exe).Source` เทียบกับ `python -c "import sys; print(sys.executable)"` แล้ว `pip install` ให้ตัวที่ถูก |
| `ImportError` / `SyntaxError` ในไฟล์ dashboard | โค้ดเพิ่งแก้แล้วพัง | ดูชื่อไฟล์ + บรรทัดใน traceback |
| error เกี่ยวกับ `page_portfolio.py` | หน้า Portfolio มาจาก `D:\.AI\my_project\portfolio-manager\dashboard\` | แก้ที่ portfolio-manager ไม่ใช่ที่นี่ |

## 5. server รันแต่หน้าเว็บมีกล่องแดง

ปัญหาอยู่ในโค้ดของหน้านั้น (server ไม่ล่ม หน้าอื่นยังใช้ได้) traceback เต็มดูในหน้าต่างจากขั้น 4

## ตั้ง task ใหม่ (ถ้า task หาย)

```powershell
powershell -ExecutionPolicy Bypass -File D:\.AI\mydata_bot\dashboard\register_autostart.ps1
```

ลบ task: `Unregister-ScheduledTask -TaskName MyDataDashboard -Confirm:$false`

หมายเหตุ: Claude preview ใช้ port **8531** (`.claude\launch.json`) แยกจากตัวจริง 8888 รันพร้อมกันได้
