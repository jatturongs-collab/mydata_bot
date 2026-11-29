"""Ported from C:/ai/script/fetch_paper/tests (2026-11-16). card_text(): page 1 as header + summary-box bullets + body, in the order PyMuPDF gives a Yuanta page
(DW notice and sidebar first, the right-hand body next, the left-hand summary box last, then the forecast table)."""
import broker_card as P
import broker_export as X
import broker_db as brdb

YUANTA_P1 = """\
บริษัทหลักทรัพย์ หยวนต้า (ประเทศไทย) จ ากัด  อาจเป็นผู้ออกและเสนอขายใบส าคัญแสดงสิทธิ์อนุพันธ์ (Derivative Warrants) ที่อ้างอิงหลักทรัพย์ใน SET100
index และเป็นผู้ดูแลสภาพคล่อง (Market Maker) รวมถึงอาจเป็นผู้ออกและเสนอขายหุ้นกู้ที่มีอนุพันธ์แฝง (Structure note) บนหลักทรัพย์
บริษัทฯ อาจจัดท าบทวิเคราะห์ ดังนั้น นักลงทุนควรศึกษารายละเอียดในหนังสือชี้ชวนของใบส าคัญแสดงสิทธิอนุพันธ์
ดังกล่าว ก่อนการตัดสินใจลงทุน

Research Analyst:
          Thakol Banjongruck
          Tel.       662 009 8067
          E-Mail   Thakol.b@yuanta.co.th

Bloomberg code
BH TB
Market cap (THBmn)
145,478.89
Corporate Gov.Rating
5
Free float (%)
72.96
Major shareholders (%)

Thai NVDR Company Limited
10.63
BANGKOK INSURANCE PUBLIC COMPANY
LIMITED
9.96
Source: Company, Yuanta Research

Bumrungrad Hospital (BH)
คาด 2Q26 ก าไรโตเล็กน้อย YoY จากต่างชาติ
เราประเมินก าไรปกติ 2Q26 ของ BH ที่ 1,870 ล้านบาท (+4% QoQ, +1% YoY) โดยคาดรายได้
รักษาพยาบาลอยู่ที่ 6,155 ล้านบาท (-1% QoQ, +2% YoY) ก าไรฟื้นตัว QoQ จากผู้ป่วยตะวันออกกลาง
ที่กลับมาใช้บริการมากขึ้นหลังผ่านช่วงเทศกาลถือศีลอด รวมถึงต้นทุนบริการที่ลดลง 6% QoQ

Thailand: Health Care Services
30 July 2026
Company update
BUY (Maintain)
TP upside (downside) +14.8%
Close: 27 Jul 2026
Price (THB)
183.00
12M Target (THB)
210.00
Previous Target (THB)
210.00
What’s new?
► คาดก าไร 2Q26 ที่ 1,870 ล้านบาท (+4%QoQ,
+1%YoY) จากรายได้ต่างชาติที่ฟื้นตัวและต้นทุน
ลดลง หนุน อัตราก าไรปรับตัวดีขึ้น
► 2H26 คาดดีกว่า 1H26 ตามฤดูกาลและผู้ป่วย
ตะวันออกกลาง เมียนมา บังกลาเทศ
Our view
► เราคงค าแนะน า “ซื้อ” เราคาดผลประกอบการครึ่งปี
หลังฟื้นตัวจากผู้ป่วยต่างชาติ
► เราคงมูลค่าพื้นฐาน 210 บาท อิงวิธี DCF ภายใต้
WACC 8.1% และ Terminal growth 2%

Company profile: The Company operates a private hospital namely Bumrungrad International hospital.
Financial outlook (THBmn)
Year to Dec
2024A
Revenue
25,634
Core Profit
7,775
"""


def test_yuanta_card_header_summary_then_body():
    card = P.card_text([YUANTA_P1])
    # header
    for line in ("- Sector: Health Care Services", "- Date: 30 July 2026", "- Report type: Company update",
                 "- Rating: BUY (Maintain)", "- Target price: 210.00", "- Previous target: 210.00",
                 "- Close price: 183.00 (27 Jul 2026)", "- Upside: +14.8%"):
        assert line in card, line
    # summary bullets come before the body, wrapped lines joined into one bullet
    assert card.index("## Header") < card.index("## What’s new?") < card.index("## Our view") < card.index("## Page 1")
    assert "- คาดกำไร 2Q26 ที่ 1,870 ล้านบาท (+4%QoQ, +1%YoY) จากรายได้ต่างชาติที่ฟื้นตัวและต้นทุนลดลง หนุน อัตรากำไรปรับตัวดีขึ้น" in card
    assert "- 2H26 คาดดีกว่า 1H26 ตามฤดูกาลและผู้ป่วยตะวันออกกลาง เมียนมา บังกลาเทศ" in card
    assert "- เราคงมูลค่าพื้นฐาน 210 บาท อิงวิธี DCF ภายใต้ WACC 8.1% และ Terminal growth 2%" in card
    # body
    body = card.split("## Page 1", 1)[1]
    assert "เราประเมินกำไรปกติ 2Q26 ของ BH ที่ 1,870 ล้านบาท" in body and "รายได้รักษาพยาบาลอยู่ที่ 6,155" in body
    # noise: DW notice, analyst, sidebar, shareholders, table
    for bad in ("ใบสำคัญแสดงสิทธิ", "Derivative", "Market Maker", "Thakol", "Bloomberg", "145,478", "NVDR", "BANGKOK INSURANCE",
                "LIMITED", "Company profile", "Financial outlook", "Year to Dec", "Revenue", "Core Profit"):
        assert bad not in card, bad
    assert len(card) <= P.CARD_CHARS + 200


def test_plain_page_without_summary_box_has_no_headings():
    card = P.card_text(["Hospital earnings preview. " * 30])
    assert "##" not in card and card.startswith("Hospital earnings preview.")


def test_export_scrubs_card_header_but_keeps_whats_new(conn, tmp_path):
    card = P.card_text([YUANTA_P1])
    brdb.upsert_paper(conn, dict(file_hash="hy", text_sig="sy", file_name="YUANTA_BH_20260730_7.pdf",
        rel_path="Thstock/BH/paper/YUANTA_BH_20260730_7.pdf", folder_label="BH/paper", scope="ticker", tickers=["BH"],
        broker="YUANTA", publish_date="2026-07-30", date_source="name", report_type="company", title="YUANTA BH 20260730 7",
        lang="th", source_url=None, status="ok", text_from="pdf", n_pages=8, n_chars=9000, card_text=card), ["p1"])
    out = tmp_path / "broker_research.md"
    X.write_ticker_md(conn, "BH", out, "2026-08-01")
    md = out.read_text(encoding="utf-8").split("\n", 2)[2]
    assert "จากรายได้ต่างชาติที่ฟื้นตัวและต้นทุนลดลง" in md            # What's new bullet kept
    assert "เราประเมินกำไรปกติ 2Q26" in md                              # body kept
    assert "- Sector: Health Care Services" in md
    for bad in ("BUY", "210", "183.00", "14.8%", "Target", "Close price", "ซื้อ", "มูลค่าพื้นฐาน", "## Our view"):
        assert bad not in md, bad


LHS_P1 = """\
วันพฤหัสบดีที่ 12 พฤศจิกายน พ.ศ. 2569 
บริษัทหลักทรัพย์ แลนด์ แอนด์ เฮ้าส์ จำกัด (มหาชน) เลขที่ 1 อาคารคิวเฮ้าส์ ลุมพินี ชั้น 15 ถนนสาทรใต้ โทร. 02 055 5100
หน้า 1 จาก 6 
กำไร 3Q69 ใกล้เคียงคาด รายได้ผู้ป่วยไทยกลับมาโต 
▪ BH รายงานกำไรสุทธิ 3Q69 ที่ 2,065 ลบ. (+1.5% YoY, +9.3% QoQ) ใกล้เคียงตลาดคาด หนุนจากรายได้ผู้ป่วยไทยที่กลับมาเติบโต
▪ คาดกำไร 4Q69 ทรงตัว YoY แต่ลดลง QoQ หลังผ่านฤดูฝน และมีฐานผู้ป่วยไข้หวัดใหญ่สูงในปีก่อน โดยความต้องการตรวจสุขภาพปลายปีช่วยพยุงรายได้
▪ รายได้กิจการโรงพยาบาลอยู่ที่ 6,676 ลบ. (+2.8% YoY, +7.1% QoQ) หนุนจากรายได้ผู้ป่วยไทยที่กลับมาเติบโต 8.2% YoY หลังหดตัวติดต่อกัน 5 ไตรมาส
 RATING
TBUY 
TARGET  
212 
UPSIDE 
+7% 
TICKER 
BH 
 CLOSE  
198 
VALUATION 
DCF 
TOTAL SHARES 
795m  
SECTOR 
HEALTH 
THAILAND|COMPANY FOCUS 
BUMRUNGRAD HOSPITAL PCL. 
STOCK INFORMATION
Issued Shares (m)
795
"""


def test_lhs_label_column_becomes_header():
    card = P.card_text([LHS_P1])
    for line in ("- Sector: HEALTH", "- Rating: TBUY", "- Target price: 212", "- Close price: 198", "- Upside: +7%"):
        assert line in card, line
    assert "BH รายงานกำไรสุทธิ 3Q69 ที่ 2,065 ลบ." in card
    for bad in ("RATING", "TICKER", "VALUATION", "TOTAL SHARES", "COMPANY FOCUS", "PCL.", "STOCK INFORMATION",
                "Issued Shares", "เลขที่ 1", "หน้า 1 จาก"):
        assert bad not in card, bad
