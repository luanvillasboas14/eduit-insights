"""Destino fictício das sondas. Não encaminha nada ao SIAA."""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_CORPO = (
    "<html><body><form>"
    "<input name='javax.faces.ViewState' value='laboratorio'>"
    "</form></body></html>"
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        corpo = _CORPO.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Set-Cookie", "TS01=laboratorio; Path=/")
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, fmt: str, *args) -> None:
        print("mock", self.command, self.path, flush=True)


def main() -> None:
    porta = int(os.environ.get("PORT", "8080"))
    servidor = ThreadingHTTPServer(("0.0.0.0", porta), _Handler)
    print(f"mock-siaa porta={porta}", flush=True)
    servidor.serve_forever()


if __name__ == "__main__":
    main()
