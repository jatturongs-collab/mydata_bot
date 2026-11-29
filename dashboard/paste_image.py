"""Paste box: click it, press Ctrl+V, and a picture from the clipboard (Snipping Tool, screenshot) comes back as bytes.

Streamlit's file uploader cannot take a pasted image, so this is a small inline custom component (CCv2).
"""
import base64
import re

import streamlit as st

_HTML = """
<div class="box" tabindex="0">
  <div class="hint">Click here, then press <b>Ctrl+V</b> to paste a picture</div>
  <img class="preview" alt="pasted picture" />
  <button class="clear" type="button">Remove picture</button>
</div>
"""

_CSS = """
.box {
  border: 1px dashed var(--st-border-color, #999);
  border-radius: 0.5rem;
  padding: 0.75rem;
  min-height: 3rem;
  font-family: var(--st-font, sans-serif);
  color: var(--st-text-color, inherit);
  outline: none;
}
.box:focus { border-color: var(--st-primary-color, #ff4b4b); border-style: solid; }
.preview { display: none; max-width: 100%; max-height: 260px; margin-top: 0.5rem; }
.clear { display: none; margin-top: 0.5rem; }
"""

_JS = """
export default function (component) {
  const { data, parentElement, setStateValue } = component
  const box = parentElement.querySelector(".box")
  const img = parentElement.querySelector(".preview")
  const clear = parentElement.querySelector(".clear")
  const hint = parentElement.querySelector(".hint")
  if (!box || !img || !clear || !hint) return

  const show = (url) => {
    img.src = url || ""
    img.style.display = url ? "block" : "none"
    clear.style.display = url ? "inline-block" : "none"
    hint.textContent = url ? "Picture pasted. Ctrl+V again to replace it." : "Click here, then press Ctrl+V to paste a picture"
  }
  show(data && data.url)

  box.onpaste = (e) => {
    const items = (e.clipboardData && e.clipboardData.items) || []
    for (const it of items) {
      if (it.kind === "file" && it.type.startsWith("image/")) {
        e.preventDefault()
        const reader = new FileReader()
        reader.onload = () => {
          show(reader.result)
          setStateValue("image", reader.result)
        }
        reader.readAsDataURL(it.getAsFile())
        return
      }
    }
    hint.textContent = "No picture on the clipboard. Copy one (Win+Shift+S), then try again."
  }
  clear.onclick = () => {
    show("")
    setStateValue("image", "")
  }
}
"""

_PASTE = st.components.v2.component("mydata_paste_image", html=_HTML, css=_CSS, js=_JS)
_DATA_URL = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif|bmp);base64,(.+)$", re.S)


def paste_image(*, key: str):
    """Render the paste box. Returns (bytes, extension) of the pasted picture, or None."""
    url = (st.session_state.get(key) or {}).get("image") or ""
    _PASTE(key=key, data={"url": url}, on_image_change=lambda: None)
    return decode(url)


def decode(url: str):
    """'data:image/png;base64,...' -> (bytes, '.png'); anything else -> None."""
    m = _DATA_URL.match(url or "")
    if not m:
        return None
    ext = {"jpeg": ".jpg"}.get(m.group(1), "." + m.group(1))
    return base64.b64decode(m.group(2)), ext
