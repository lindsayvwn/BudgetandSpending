"""Keep your place on the page when the app redraws after a save.

Streamlit redraws the page after every change. While it does, tables are rebuilt and the page can
briefly get shorter, so the browser jumps up. This remembers where you scrolled to yourself (so the
jump itself isn't remembered) and scrolls back there after each redraw.
Switching pages starts at the top as usual.
"""

from __future__ import annotations

import json

import streamlit as st
import streamlit.components.v1 as components

_SCRIPT = """
<script>
(function () {
  const win = window.parent, doc = win.document;
  const KEY = "spending_tracker_scroll";
  const page = %(page)s;
  const main = doc.querySelector('[data-testid="stMain"]');
  if (!main) return;
  const running = () => !!doc.querySelector('[data-testid="stStatusWidget"]');
  const save = () => win.sessionStorage.setItem(KEY, String(main.scrollTop));
  // Only scrolling you do yourself is remembered (wheel, touch, scroll keys, dragging the
  // scroll bar), so a jump while the page redraws is not. This frame is replaced on every
  // redraw, so the old listeners are taken off and new ones put on each time.
  const state = win.__scrollKeeperState = win.__scrollKeeperState || {until: 0, dragging: false};
  (win.__scrollKeeperOff || []).forEach(([el, type, fn]) => { try { el.removeEventListener(type, fn, true); } catch (e) {} });
  const active = () => { state.until = Date.now() + 600; };
  const on = [
    [main, "wheel", active],
    [main, "touchmove", active],
    [doc, "keydown", (e) => {
      const t = e.target, typing = t && (t.isContentEditable || /INPUT|TEXTAREA|SELECT|CANVAS/.test(t.tagName));
      if (!typing && /Page|Arrow|Home|End|^ $/.test(e.key)) active();
    }],
    [main, "pointerdown", (e) => { if (e.target === main) state.dragging = true; }],
    [doc, "pointerup", () => { if (state.dragging) { state.dragging = false; active(); } }],
    [main, "scroll", () => { if (state.dragging || Date.now() < state.until) save(); }],
  ];
  on.forEach(([el, type, fn]) => el.addEventListener(type, fn, true));
  win.__scrollKeeperOff = on;
  if (win.__scrollKeeperPage !== page) {  // a different page: start at the top
    win.__scrollKeeperPage = page;
    win.sessionStorage.setItem(KEY, "0");
    return;
  }
  const target = Number(win.sessionStorage.getItem(KEY) || 0);
  if (!target) return;
  // Put it back until the page has settled, or you scroll or click yourself.
  let stop = false, settled = 0;
  const quit = () => { stop = true; };
  on.push([doc, "wheel", quit], [doc, "touchmove", quit]);
  doc.addEventListener("wheel", quit, true); doc.addEventListener("touchmove", quit, true);
  const started = Date.now();
  (function put() {
    if (stop || settled >= 8 || Date.now() - started > 5000) return;
    if (running()) { settled = 0; }
    else if (Math.abs(main.scrollTop - target) > 2) {
      settled = 0;
      if (main.scrollHeight - main.clientHeight >= target - 2) main.scrollTop = target;
    } else { settled += 1; }
    setTimeout(put, 100);
  })();
})();
</script>
"""


def keep_scroll(page: str) -> None:
    """Call once per run, anywhere (the sidebar is best: it takes no room)."""
    run = st.session_state["_scroll_run"] = st.session_state.get("_scroll_run", 0) + 1
    # The run number makes the script run again on every redraw.
    components.html(_SCRIPT % {"page": json.dumps(page)} + f"<!-- {run} -->", height=0)
