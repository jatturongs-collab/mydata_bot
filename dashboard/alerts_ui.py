"""Price-alert widgets shared by the sidebar (every page) and the Alert page. Logic lives in scripts\\price_alerts.py."""
import io
import math
import struct
import wave

import streamlit as st

import dash_utils  # noqa: F401  (puts scripts\ on sys.path)
import price_alerts as PA

LOOK = {  # status -> (colour, icon, words)
    "ok": ("green", "notifications", "Above threshold"),
    "ringing": ("red", "notifications_active", "At or below threshold - ringing"),
    "acked": ("orange", "notifications_paused", "Below threshold - acknowledged"),
    "expired": ("orange", "notifications_off", "Below threshold - stopped ringing after 6 h"),
    "unknown": ("gray", "notifications", "No price yet"),
}


@st.cache_data(ttl=PA.BEEP_EVERY, show_spinner=False)
def prices():
    """One fetch per source every 10 minutes, shared by all tabs."""
    return {k: PA.fetch(k) for k in PA.MONITORS}


@st.cache_data(show_spinner=False)
def chime():
    """Two-tone bell as WAV bytes (made here, no file needed)."""
    rate, buf = 22050, io.BytesIO()
    frames = bytearray()
    for _ in range(3):
        for freq, dur in ((880, 0.18), (660, 0.28)):
            n = int(rate * dur)
            for i in range(n):
                env = math.exp(-4 * i / n)
                frames += struct.pack("<h", int(14000 * env * math.sin(2 * math.pi * freq * i / rate)))
        frames += b"\x00\x00" * int(rate * 0.15)
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(bytes(frames))
    return buf.getvalue()


def play():
    st.audio(chime(), format="audio/wav", autoplay=True)


def check():
    """Fetch (cached), update the shared state, return (state, keys to beep now)."""
    return PA.update(prices())


def bell_md(key, s, size="####"):
    colour, icon, _ = LOOK[PA.status(s)]
    m = PA.MONITORS[key]
    price = (m["fmt"] % s["price"]) if s["price"] is not None else "-"
    return f"{size} :{colour}[:material/{icon}:] {m['short']} {price}"


@st.fragment(run_every=60)
def sidebar_bells():
    """Two bells in the sidebar on every page; the only place that plays the sound."""
    state, beep = check()
    for k in PA.MONITORS:
        s = state[k]
        st.markdown(bell_md(k, s), help=f"{LOOK[PA.status(s)][2]}. Threshold {PA.MONITORS[k]['fmt'] % s['threshold']}")
        if PA.status(s) == "ringing":
            st.button("Acknowledge", key=f"sb_ack_{k}", icon=":material/check:", type="primary",
                      on_click=PA.acknowledge, args=(k,), width="stretch")
    if beep:
        st.toast("Price alert: " + ", ".join(PA.MONITORS[k]["short"] for k in beep), icon=":material/notifications_active:")
        play()
