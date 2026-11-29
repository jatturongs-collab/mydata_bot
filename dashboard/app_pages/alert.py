import streamlit as st

import alerts_ui as A
import price_alerts as PA

st.title("Alert")
st.caption("Prices are checked every 10 minutes while the dashboard is open in a browser tab. "
           "When a price is at or below its threshold the bell turns red and a sound plays every 10 minutes "
           "for up to 6 hours, until you click Acknowledge. The bells in the sidebar do the same on every page.")

with st.container(horizontal=True, vertical_alignment="center"):
    if st.button("Test sound", icon=":material/volume_up:",
                 help="Click once after opening the dashboard so the browser allows the alert sound"):
        A.play()
    if st.button("Check now", icon=":material/refresh:"):
        A.prices.clear()


def save_threshold(key):
    PA.set_threshold(key, st.session_state[f"thr_{key}"])


@st.fragment(run_every=60)
def cards():
    state = PA.load_state()
    with st.container(horizontal=True):
        for k, m in PA.MONITORS.items():
            s = state[k]
            stat = PA.status(s)
            colour, _, words = A.LOOK[stat]
            with st.container(border=True, width="stretch", height="stretch"):
                st.markdown(A.bell_md(k, s, size="###"))
                st.markdown(f":{colour}[{words}]")
                st.caption(f"{m['label']} - price date {s['asof'] or '-'}, checked {(s['checked'] or '-')[:16].replace('T', ' ')}")
                if f"thr_{k}" not in st.session_state:
                    st.session_state[f"thr_{k}"] = float(s["threshold"])
                st.number_input("Alert when price is at or below", key=f"thr_{k}", step=m["step"], format=m["fmt"],
                                min_value=0.0, on_change=save_threshold, args=(k,),
                                help=f"Default {m['fmt'] % m['default']}. Changing it re-arms the alert.")
                if s["triggered_at"]:
                    st.caption(f"Alert since {s['triggered_at'][:16].replace('T', ' ')}"
                               + (f", acknowledged {s['acked_at'][:16].replace('T', ' ')}" if s["acked_at"] else ""))
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.button("Acknowledge", key=f"pg_ack_{k}", icon=":material/check:", type="primary",
                              disabled=stat != "ringing", on_click=PA.acknowledge, args=(k,))
                    st.link_button("Source", m["url"], icon=":material/open_in_new:")
                err = A.prices().get(k, {}).get("error")
                if err:
                    st.warning(f"Last fetch failed: {err}", icon=":material/error:")


cards()
