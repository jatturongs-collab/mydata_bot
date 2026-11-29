import tempfile
from pathlib import Path

import streamlit as st

import dash_utils as du
from paste_image import paste_image

# code -> label, in list order (owner 2026-11-20: Myself first). GURU1 / GURU2 stay valid on the CLI only.
TYPES = {
    "MYSELF": "Myself (my own note)",
    "CV": "CV (company visit)",
    "THAIVI-deepdive": "ThaiVI deep dive",
    "GURU": "Guru",
    "IR": "IR (company answer, deck, numbers)",
    "AGM": "AGM",
    "PAPER": "Paper",
    "WEB": "Web page",
    "VIDEO": "Video / webcast",
    "INTERVIEW": "Interview",
    "SOCIAL": "Social post",
    "BROKER": "Broker",
    "NEWS": "News",
    "THAIVI": "ThaiVI post",
    "PR": "Press release",
}
# where each type lands and whether NotebookLM gets it (naming.ROUTE + nlm_packer.CATEGORY)
WHERE = {"MYSELF": "references\\myself", "CV": "references\\cv", "THAIVI-deepdive": "references\\thaivi_deepdive",
         "GURU": "references\\guru\\<name>", "IR": "transcripts", "AGM": "transcripts", "PR": "filings"}
PACKED = {"IR", "AGM"}
IMAGE_TYPES = ["jpg", "jpeg", "png", "webp"]


@st.cache_data(ttl=300)
def guru_names():
    lake = du.LAKE / "TH"
    return sorted({p.name for p in lake.glob("*/references/guru/*") if p.is_dir() and not p.name.startswith("_")})


st.title("Add material")
st.caption("Anything you receive about a stock: your own notes, company answers, visits, gurus, papers, videos, "
           "pictures. Each item gets a standard name, a card, and a .txt so agents can read it.")

tickers = st.multiselect("Stock(s)", du.tickers_in_lake(), placeholder="Choose one or more")
with st.container(horizontal=True, vertical_alignment="bottom"):
    kind = st.selectbox("Type", list(TYPES), format_func=TYPES.get, key="add_type")
    guru = None
    if kind == "GURU":
        guru = st.selectbox("Guru name", guru_names(), index=None, accept_new_options=True, key="add_guru",
                            placeholder="Pick or type a new name",
                            help="English letters, digits, - or _ (no spaces). A new name makes a new folder.")
    source = st.text_input("Source (broker, channel, person)", key="add_source")

management = False
if kind in ("VIDEO", "INTERVIEW"):
    management = st.checkbox("Company management is speaking (webcast / interview)", key="add_mgmt")
dest = "transcripts" if management else WHERE.get(kind, "references")
packed = kind in PACKED or management
st.caption(f"Goes to `{dest}` · NotebookLM: {'yes, packed with the filings' if packed else 'no (kept out of the notebook)'}")

why = st.text_input("Why it matters (one line)", key="add_why")
url = st.text_input("URL (web page or YouTube link)", key="add_url")
text = st.text_area("…or paste text", height=120, key="add_text")
upload = st.file_uploader("…or upload a file", type=["pdf", "txt", "md", "docx", "html", "csv", "xlsx", *IMAGE_TYPES],
                          key="add_upload")
st.markdown("…or paste a picture")
pasted = paste_image(key="add_paste")
dry = st.checkbox("Preview only (dry run)", value=True, key="add_dry")
go = st.button("Add", type="primary", icon=":material/add:", key="add_go")

if go:
    if not tickers or not why.strip() or not (url.strip() or text.strip() or upload or pasted):
        st.error("Pick at least one stock, write why it matters, and give a URL, text, file or picture.",
                 title="Missing input")
    elif kind == "GURU" and not guru:
        st.error("Pick or type the guru's name.", title="Missing input")
    else:
        args = ["--ticker", ",".join(tickers), "--type", kind, "--why", why.strip(), "--actor", "MANUAL_DASHBOARD"]
        if guru:
            args += ["--guru", guru.strip()]
        if source.strip():
            args += ["--source", source.strip()]
        if url.strip():
            args += ["--url", url.strip()]
        tmp = None
        if upload:
            tmp = Path(tempfile.mkdtemp()) / upload.name
            tmp.write_bytes(upload.getvalue())
        elif pasted:
            data, ext = pasted
            tmp = Path(tempfile.mkdtemp()) / f"pasted{ext}"
            tmp.write_bytes(data)
        if tmp:
            args += ["--file", str(tmp)]
        elif text.strip():
            args += ["--text", text.strip()]
        if management:
            args.append("--management")
        if dry:
            args.append("--dry-run")
        with st.spinner("Working…"):
            ok, out = du.run_script("add_item.py", *args, timeout=400)
        (st.success if ok and "[ERROR]" not in out else st.error)(out.splitlines()[-1] if out else "no output", title="Receipt")
        st.code(out, language="text")
        if dry:
            st.info("This was a preview. Untick 'Preview only' and press Add to write the files.")
