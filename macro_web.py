#!/usr/bin/env python3
"""Interfaz web para el macro de Ramonia — sin tkinter."""

from __future__ import annotations

import json
import signal
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from macro_core import KEY_OPTIONS, MacroConfig, MacroEngine

PORT = 8765

HTML = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Ramonia Macro</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0; min-height: 100vh; display: grid; place-items: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #0f1419; color: #e7ecf1;
    }
    .card {
      width: min(420px, 92vw); background: #1a2332; border: 1px solid #2d3a4d;
      border-radius: 14px; padding: 24px; box-shadow: 0 12px 40px rgba(0,0,0,.35);
    }
    h1 { margin: 0 0 8px; font-size: 1.5rem; }
    .status {
      display: inline-block; padding: 6px 12px; border-radius: 999px;
      font-size: .9rem; font-weight: 600; margin-bottom: 20px;
    }
    .status.off { background: #2a3444; color: #aab4c0; }
    .status.on { background: #16361f; color: #6ee07a; }
    label { display: block; font-size: .85rem; color: #9aa7b5; margin-bottom: 6px; }
    .field { margin-bottom: 16px; }
    select, input {
      width: 100%; padding: 10px 12px; border-radius: 8px; border: 1px solid #3a4a61;
      background: #101722; color: #e7ecf1; font-size: 1rem;
    }
    select:disabled, input:disabled { opacity: .55; }
    .actions { display: flex; gap: 10px; margin: 20px 0 12px; }
    button {
      flex: 1; padding: 12px; border: 0; border-radius: 8px;
      font-size: 1rem; font-weight: 600; cursor: pointer;
    }
    #startBtn { background: #2ecc71; color: #0b1a10; }
    #stopBtn { background: #e74c3c; color: #fff; }
    button:disabled { opacity: .45; cursor: not-allowed; }
    .count { font-size: .95rem; color: #c7d2de; margin-bottom: 16px; }
    .hint {
      font-size: .82rem; line-height: 1.5; color: #7f8b99;
      border-top: 1px solid #2d3a4d; padding-top: 14px;
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>Ramonia Macro</h1>
    <div id="status" class="status off">Estado: PAUSADO</div>

    <div class="field">
      <label for="key">Tecla del juego</label>
      <select id="key"></select>
    </div>

    <div class="field">
      <label for="interval">Intervalo (ms)</label>
      <input id="interval" type="number" min="50" step="50" value="1000">
    </div>

    <div class="actions">
      <button id="startBtn">Iniciar</button>
      <button id="stopBtn" disabled>Detener</button>
    </div>

    <div class="count">Pulsaciones: <span id="count">0</span></div>

    <div class="hint">
      1. Abre Ramonia y entra al juego.<br>
      2. Enfoca la ventana del juego.<br>
      3. Pulsa Iniciar aquí.<br><br>
      Si no funciona: Ajustes &gt; Privacidad &gt; Accesibilidad<br>
      y permite Terminal o Cursor.
    </div>
  </div>

  <script>
    const keyEl = document.getElementById("key");
    const intervalEl = document.getElementById("interval");
    const statusEl = document.getElementById("status");
    const countEl = document.getElementById("count");
    const startBtn = document.getElementById("startBtn");
    const stopBtn = document.getElementById("stopBtn");

    async function api(path, method = "GET", body) {
      const opts = { method, headers: {} };
      if (body) {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(body);
      }
      const res = await fetch(path, opts);
      return res.json();
    }

    function setRunning(active) {
      statusEl.textContent = active ? "Estado: ACTIVO" : "Estado: PAUSADO";
      statusEl.className = "status " + (active ? "on" : "off");
      startBtn.disabled = active;
      stopBtn.disabled = !active;
      keyEl.disabled = active;
      intervalEl.disabled = active;
    }

    async function refresh() {
      const data = await api("/api/status");
      keyEl.value = data.action_key;
      intervalEl.value = data.interval_ms;
      countEl.textContent = data.press_count;
      setRunning(data.active);
    }

    startBtn.onclick = async () => {
      await api("/api/start", "POST", {
        action_key: keyEl.value,
        interval_ms: Number(intervalEl.value),
      });
      await refresh();
    };

    stopBtn.onclick = async () => {
      await api("/api/stop", "POST");
      await refresh();
    };

    (async () => {
      const data = await api("/api/status");
      keyEl.innerHTML = data.keys.map(k => `<option value="${k}">${k}</option>`).join("");
      await refresh();
      setInterval(refresh, 500);
    })();
  </script>
</body>
</html>
"""


class AppState:
    def __init__(self) -> None:
        self.config = MacroConfig()
        self.engine = MacroEngine(self.config)
        self.engine.start()
        self.server: ThreadingHTTPServer | None = None

    def status(self) -> dict:
        return {
            "active": self.engine.active,
            "action_key": self.config.action_key,
            "interval_ms": self.config.interval_ms,
            "press_count": self.engine.press_count,
            "keys": KEY_OPTIONS,
        }

    def apply_config(self, action_key: str, interval_ms: int) -> str | None:
        key = action_key.strip().lower()
        if key not in KEY_OPTIONS:
            return f"Tecla no valida: {action_key}"
        if interval_ms < 50:
            interval_ms = 50
        self.config.action_key = key
        self.config.interval_ms = interval_ms
        return None

    def shutdown(self) -> None:
        self.engine.stop()
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()


STATE = AppState()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            self._json(200, STATE.status())
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        data = self._read_json()

        if path == "/api/start":
            if STATE.engine.active:
                self._json(200, STATE.status())
                return
            err = STATE.apply_config(
                str(data.get("action_key", STATE.config.action_key)),
                int(data.get("interval_ms", STATE.config.interval_ms)),
            )
            if err:
                self._json(400, {"error": err})
                return
            STATE.engine.set_active(True)
            self._json(200, STATE.status())
            return

        if path == "/api/stop":
            STATE.engine.set_active(False)
            self._json(200, STATE.status())
            return

        self._json(404, {"error": "not found"})


def main() -> int:
    STATE.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}"

    def stop(_signum: int, _frame: object) -> None:
        print("\nCerrando macro...")
        STATE.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    print("Ramonia Macro (interfaz web)")
    print("----------------------------")
    print(f"Abre en el navegador: {url}")
    print("Ctrl+C para cerrar")
    print()

    threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        STATE.server.serve_forever()
    except KeyboardInterrupt:
        stop(0, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
