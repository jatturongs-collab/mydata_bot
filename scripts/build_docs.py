r"""build_docs.py - turn the manuals in doc\ into HTML pages + doc\index.html (open index.html in a browser).

    python -X utf8 scripts\build_docs.py

Each doc\<name>.md becomes doc\html\<name>.html (converted here, no internet or extra package needed: headings,
tables, lists, code blocks, bold, code, links). Links between manuals (x.md) point to the matching .html.
Re-run after editing a manual. The dashboard's Manual page reads the same .md files (DOCS below).
"""
import html
import re
import sys
from datetime import datetime
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "doc"
OUT = DOC / "html"

# (file, title, one line) in menu order; also used by the dashboard Manual page
DOCS = [
    ("Fetch.md", "Fetch — สรุป", "ภาพรวม คำศัพท์ card / index / pack / build กรณีที่ใช้บ่อย และเมื่อไรต้องอัปโหลด NotebookLM"),
    ("fetch_set_MANUAL.md", "fetch_set", "งบ MD&A One Report Oppday JUMP+ factsheet จาก SET / ก.ล.ต."),
    ("fetch_update_MANUAL.md", "fetch_update", "ไตรมาสใหม่ หลายหุ้นพร้อมกัน เลือกส่วนด้วย case"),
    ("fetch_sync_MANUAL.md", "fetch_sync", "ตรวจว่าขาดอะไร แล้วดึงเฉพาะที่ขาด"),
    ("daily_run_MANUAL.md", "daily_run + News status", "ดึงอัตโนมัติ 09:00 / 18:00 และหน้าดูของใหม่รายหุ้น"),
    ("fetch_thaivi_MANUAL.md", "fetch_thaivi", "กระทู้ ThaiVI ร้อยคนร้อยหุ้น"),
    ("fetch_broker_MANUAL.md", "fetch_broker", "บทวิเคราะห์โบรกเกอร์ อีเมล Settrade พอร์ทัล อุตสาหกรรม"),
    ("Tisco_broker_fetch.md", "fetch_broker → Tisco", "บทวิเคราะห์ บล.ทิสโก้ (ต้องล็อกอิน)"),
    ("new_stock_MANUAL.md", "new stock", "หุ้นใหม่ครบทุกอย่างในครั้งเดียว"),
    ("tools_migration_MANUAL.md", "Tools → Migration Raw", "ย้ายไฟล์เก่าจาก Thstock"),
    ("tools_fetch_ir_web_MANUAL.md", "Tools → Fetch_IR_web", "เอกสารจากหน้า IR ของบริษัท"),
    ("tools_fetch_web_MANUAL.md", "Tools → Fetch_Web", "รายงานจากหน้าเว็บรวมบทความ"),
    ("ocr_lake_MANUAL.md", "Tools → OCR", "ทำ .txt ให้ PDF / รูปที่ยังไม่มี"),
    ("readiness_MANUAL.md", "Readiness", "ไฟสถานะ NotebookLM update new stock (CLI)"),
    ("dashboard_troubleshoot_MANUAL.md", "Dashboard — เปิดไม่ขึ้น", "ตรวจ task MyDataDashboard port 8888 อ่าน error แล้วเริ่มใหม่"),
]

CSS = """
:root { --bg:#ffffff; --fg:#1f2328; --muted:#59636e; --line:#d1d9e0; --code:#f6f8fa; --link:#0969da; --accent:#cf222e; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg:#0d1117; --fg:#e6edf3; --muted:#9198a1; --line:#3d444d; --code:#151b23; --link:#4493f8; --accent:#ff7b72; } }
:root[data-theme="dark"] { --bg:#0d1117; --fg:#e6edf3; --muted:#9198a1; --line:#3d444d; --code:#151b23; --link:#4493f8; --accent:#ff7b72; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); line-height:1.6;
  font-family: "Sarabun", "Leelawadee UI", "Segoe UI", system-ui, sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 24px 16px 64px; }
a { color: var(--link); }
nav.top { font-size: .9rem; color: var(--muted); margin-bottom: 12px; }
h1 { font-size: 1.7rem; border-bottom: 2px solid var(--accent); padding-bottom: .3rem; }
h2 { font-size: 1.25rem; margin-top: 2rem; border-bottom: 1px solid var(--line); padding-bottom: .2rem; }
table { border-collapse: collapse; display: block; overflow-x: auto; max-width: 100%; margin: .8rem 0; }
th, td { border: 1px solid var(--line); padding: 6px 10px; vertical-align: top; text-align: left; }
th { background: var(--code); }
code, pre { background: var(--code); border-radius: 6px; font-family: Consolas, "Cascadia Mono", monospace; font-size: .88em; }
code { padding: .1em .35em; }
pre { padding: 12px; overflow-x: auto; }
pre code { padding: 0; background: none; }
ul.docs { list-style: none; padding: 0; }
ul.docs li { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin: 10px 0; }
ul.docs a { font-weight: 600; font-size: 1.05rem; text-decoration: none; }
ul.docs span { display: block; color: var(--muted); font-size: .92rem; }
footer { color: var(--muted); font-size: .85rem; margin-top: 2rem; }
"""


def link_md_to_html(md):
    return re.sub(r"\]\(([A-Za-z0-9_\-]+)\.md\)", r"](\1.html)", md)


def page(title, body, back=True):
    nav = '<nav class="top"><a href="../index.html">← Manual index</a></nav>' if back else ""
    return f"""<!doctype html>
<html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><main>{nav}{body}</main></body></html>
"""


def inline(text):
    """`code`, **bold**, [text](url) on one line of Markdown -> HTML (everything else escaped)."""
    out, pos = [], 0
    for m in re.finditer(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)", text):
        out.append(html.escape(text[pos:m.start()]))
        if m.group(1) is not None:
            out.append(f"<code>{html.escape(m.group(1))}</code>")
        elif m.group(2) is not None:
            out.append(f"<b>{inline(m.group(2))}</b>")
        else:
            out.append(f'<a href="{html.escape(m.group(4))}">{inline(m.group(3))}</a>')
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _cells(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def md_to_html(md):
    """The Markdown the manuals use: # headings, | tables |, - / 1. lists (two levels), ``` code, paragraphs."""
    lines, out, i = md.splitlines(), [], 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j])) + "</code></pre>")
            i = j + 1
        elif m := re.match(r"^(#{1,4})\s+(.*)", line):
            n = len(m.group(1))
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
            i += 1
        elif line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            head = "".join(f"<th>{inline(c)}</th>" for c in _cells(line))
            rows, i = [], i + 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in _cells(lines[i])) + "</tr>")
                i += 1
            out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>")
        elif re.match(r"^\s*([-*]|\d+\.)\s+", line):
            items, i = [], i
            while i < len(lines) and (re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]) or
                                      (lines[i].startswith("  ") and lines[i].strip() and items)):
                m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", lines[i])
                if m:
                    items.append([len(m.group(1)) >= 2, m.group(2)[0].isdigit(), m.group(3)])
                else:
                    items[-1][2] += " " + lines[i].strip()        # wrapped continuation line
                i += 1
            html_items, sub, ordered = [], [], items[0][1]
            for nested, _num, text in items:
                if nested:
                    sub.append(f"<li>{inline(text)}</li>")
                    continue
                if sub and html_items:
                    html_items[-1] = html_items[-1][:-5] + "<ul>" + "".join(sub) + "</ul></li>"
                    sub = []
                html_items.append(f"<li>{inline(text)}</li>")
            if sub and html_items:
                html_items[-1] = html_items[-1][:-5] + "<ul>" + "".join(sub) + "</ul></li>"
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>{''.join(html_items)}</{tag}>")
        elif line.strip():
            para = [line.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#|```|\s*\||\s*([-*]|\d+\.)\s)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append("<p>" + "<br>".join(inline(p) for p in para) + "</p>")
        else:
            i += 1
    return "\n".join(out)


def doc_page(name, title):
    md = link_md_to_html((DOC / name).read_text(encoding="utf-8"))
    return page(title, f"<article>{md_to_html(md)}</article>")


def index_page(rows):
    items = "\n".join(f'<li><a href="html/{Path(f).stem}.html">{html.escape(t)}</a><span>{html.escape(d)}</span></li>'
                      for f, t, d in rows)
    body = f"""<h1>mydata_bot — Manual</h1>
<p>คู่มือการดึงข้อมูลเข้าคลัง <code>D:\\data_lake</code> เริ่มจาก <b>Fetch — สรุป</b></p>
<ul class="docs">{items}</ul>
<footer>สร้างโดย scripts\\build_docs.py · {datetime.now():%Y-%m-%d %H:%M}</footer>"""
    return page("mydata_bot Manual", body, back=False)


def main():
    OUT.mkdir(exist_ok=True)
    rows = [(f, t, d) for f, t, d in DOCS if (DOC / f).is_file()]
    missing = [f for f, _t, _d in DOCS if not (DOC / f).is_file()]
    for f, t, _d in rows:
        (OUT / f"{Path(f).stem}.html").write_text(doc_page(f, t), encoding="utf-8")
    (DOC / "index.html").write_text(index_page(rows), encoding="utf-8")
    print(f"built {len(rows)} page(s) + doc\\index.html" + (f" · missing: {', '.join(missing)}" if missing else ""))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
