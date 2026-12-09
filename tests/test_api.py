"""Prueba de punta a punta con el simulador: API, alertas y notificación ntfy.

Usa un servidor ntfy falso en esta computadora, así que no envía nada a internet.
Tarda unos 15 segundos porque el simulador corre en tiempo real.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

import app as aplicacion  # conftest.py ya apuntó la configuración a una carpeta temporal


@pytest.fixture(scope="module")
def ntfy_falso():
    recibidos = []

    class Manejador(BaseHTTPRequestHandler):
        def do_POST(self):
            largo = int(self.headers.get("Content-Length", 0))
            recibidos.append(json.loads(self.rfile.read(largo)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    servidor = HTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_port}", recibidos
    servidor.shutdown()


def esperar(cliente, condicion, segundos=10):
    fin = time.time() + segundos
    while time.time() < fin:
        e = cliente.get("/api/estado").json()
        if condicion(e):
            return e
        time.sleep(0.2)
    raise AssertionError(f"No se cumplió la condición; último estado: {e['nivel']} {e['titulo']}")


def test_simulador_de_punta_a_punta(ntfy_falso):
    url_ntfy, recibidos = ntfy_falso
    with TestClient(aplicacion.app) as c:
        cfg = c.get("/api/config").json()
        assert cfg["fuente"] == "simulador"
        assert cfg["ntfy_tema"].startswith("monitor-iv-")

        r = c.post("/api/config", json={"intervalo_objetivo": 1.0, "ntfy_servidor": url_ntfy})
        assert r.status_code == 200

        # El simulador gotea al ritmo objetivo: debe llegar a "normal" (~60 gotas/min).
        e = esperar(c, lambda e: e["nivel"] == "normal", 12)
        assert abs(e["ritmo"] - 60) < 8
        assert e["detecciones"]["camara"] is True

        # Chorro continuo: alerta urgente y notificación.
        c.post("/api/config", json={"escenario_simulador": "flujo"})
        e = esperar(c, lambda e: e["nivel"] == "urgente", 6)
        assert e["alertas"][0]["tipo"] == "flujo_continuo"
        time.sleep(0.5)
        assert any(m["title"] == "Flujo continuo" and m["priority"] == 5 for m in recibidos)

        eventos = c.get("/api/eventos").json()
        assert any(ev["tipo"] == "flujo_continuo" and ev["evento"] == "activada" for ev in eventos)
        assert c.get("/api/eventos.csv").status_code == 200

        # Validaciones de la configuración.
        assert c.post("/api/config", json={"modelo": "../../otro.pt"}).status_code == 422
        assert c.post("/api/config", json={"fuente": "file:///etc/passwd"}).status_code == 422
        assert c.post("/api/config", json={"intervalo_objetivo": 0.1}).status_code == 422

        assert c.get("/api/qr/app.svg").headers["content-type"].startswith("image/svg")
        c.post("/api/config", json={"escenario_simulador": "normal"})


def test_pagina_enlaza_estilos_con_huella():
    """La página pide el CSS y el JavaScript con una huella que cambia al editarlos, para que el
    navegador nunca use una copia vieja guardada."""
    import re
    c = TestClient(aplicacion.app)  # sin «with»: no arranca la cámara, solo sirve la página
    r = c.get("/")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert re.search(r'href="/static/estilos\.css\?v=[0-9a-f]{10}"', r.text)
    assert re.search(r'src="/static/app\.js\?v=[0-9a-f]{10}"', r.text)
    huella = re.search(r"estilos\.css\?v=([0-9a-f]{10})", r.text).group(1)
    assert c.get(f"/static/estilos.css?v={huella}").status_code == 200
