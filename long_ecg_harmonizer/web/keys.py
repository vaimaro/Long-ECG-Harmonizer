"""Keyboard shortcuts of the desktop application, captured in the browser and sent to the server."""
from __future__ import annotations

import json

import param
from panel.custom import JSComponent

# key combination (as produced by combo() below) -> action name used by App.shortcut()
SHORTCUTS = {
    "Ctrl+O": "open", "F5": "analyse", "Ctrl+E": "export", "Ctrl+B": "bookmark", "F": "fit",
    "1": "win0", "2": "win1", "3": "win2", "4": "win3", "5": "win4", "6": "win5", "7": "win6",
    "Ctrl+ArrowLeft": "bad-", "Ctrl+ArrowRight": "bad+",
    "Ctrl+Shift+ArrowLeft": "medium-", "Ctrl+Shift+ArrowRight": "medium+",
    "Alt+ArrowLeft": "rr-", "Alt+ArrowRight": "rr+",
    "ArrowLeft": "left", "ArrowRight": "right", "PageUp": "pgup", "PageDown": "pgdown",
    "Home": "home", "End": "end", "+": "zoomin", "=": "zoomin", "-": "zoomout",
}

HELP = [("Ctrl+O", "Open…"), ("F5", "Analyse / re-analyse"), ("Ctrl+E", "Export HDF5…"),
        ("1 … 7", "Window 10 s, 20 s, 1 min, 5 min, 1 h, 1 day, Full"), ("F", "Fit amplitude"),
        ("← / →", "Scroll a quarter window"), ("Page Up / Page Down", "Scroll a whole window"),
        ("Home / End", "Start / end of the recording"), ("+ / −", "Zoom in / out"),
        ("Ctrl+← / Ctrl+→", "Previous / next Bad episode"), ("Ctrl+Shift+← / →", "Previous / next Medium episode"),
        ("Alt+← / Alt+→", "Previous / next abnormal RR interval"), ("Ctrl+B", "Bookmark the centre of the view"),
        ("Mouse wheel / drag", "Zoom / pan the ECG"), ("Double-click", "10 s window at that time")]


class KeyListener(JSComponent):
    """Invisible component: listens to keydown on the page and forwards known shortcuts."""

    keys = param.List(default=list(SHORTCUTS))

    _esm = """
export function render({ model }) {
  const known = new Set(model.keys);
  function combo(e) {
    let k = e.key;
    if (k.length === 1) k = k.toUpperCase();
    const parts = [];
    if (e.ctrlKey || e.metaKey) parts.push('Ctrl');
    if (e.altKey) parts.push('Alt');
    if (e.shiftKey && k.length > 1) parts.push('Shift');
    parts.push(k);
    return parts.join('+');
  }
  function onKey(e) {
    const path = e.composedPath ? e.composedPath() : [e.target];
    for (const el of path) {
      if (!el || !el.tagName) continue;
      const tag = el.tagName.toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable) return;
    }
    const c = combo(e);
    if (!known.has(c)) return;
    e.preventDefault();
    model.send_msg(c);
  }
  window.addEventListener('keydown', onKey, true);
  model.on('remove', () => window.removeEventListener('keydown', onKey, true));
  const el = document.createElement('span');
  el.style.display = 'none';
  return el;
}
"""

    def __init__(self, callback, **params):
        super().__init__(width=0, height=0, margin=0, **params)
        self._callback = callback

    def _handle_msg(self, msg):
        key = msg if isinstance(msg, str) else json.dumps(msg)
        action = SHORTCUTS.get(key)
        if action:
            self._callback(action)
