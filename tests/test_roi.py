"""Zona de análisis (ROI): recorte, coordenadas, dibujo, validación en la API y efecto en el monitor."""

import time

import numpy as np
from fastapi.testclient import TestClient

import app as aplicacion  # conftest.py ya apuntó la configuración a una carpeta temporal
from monitor.fuentes import (Deteccion, Simulador, caja_roi, dentro_de_roi, dibujar_roi,
                             mover_detecciones, recortar_roi)


def test_caja_en_pixeles():
    assert caja_roi([0.25, 0.1, 0.75, 0.9], 640, 480) == (160, 48, 480, 432)
    assert caja_roi([-0.2, 0, 1.4, 1], 100, 100) == (0, 0, 100, 100)  # se recorta a la imagen


def test_sin_zona_o_zona_invalida():
    for roi in (None, [], [0.1, 0.2], "texto", [0.5, 0.5, 0.5, 0.9], [0.9, 0.1, 0.2, 0.8]):
        assert caja_roi(roi, 640, 480) is None


def test_recortar_devuelve_el_pedazo_y_su_esquina():
    cuadro = np.arange(480 * 640 * 3, dtype=np.uint32).reshape(480, 640, 3).astype(np.uint8)
    recorte, (dx, dy) = recortar_roi(cuadro, [0.25, 0.1, 0.75, 0.9])
    assert recorte.shape == (384, 320, 3) and (dx, dy) == (160, 48)
    assert np.array_equal(recorte, cuadro[48:432, 160:480])
    assert recorte.flags["C_CONTIGUOUS"]
    igual, esquina = recortar_roi(cuadro, None)
    assert igual is cuadro and esquina == (0, 0)


def test_mover_detecciones_a_la_imagen_completa():
    d = Deteccion("gota", "gota", 0.9, (10, 20, 30, 40))
    assert mover_detecciones([d], 160, 48)[0].caja == (170, 68, 190, 88)
    assert mover_detecciones([d], 0, 0) == [d]


def test_el_simulador_ignora_lo_que_queda_fuera():
    camara = Deteccion("camara", "camara de goteo", 0.9, Simulador.CAMARA_CAJA)  # centro (320, 270)
    fuera = Deteccion("gota", "gota", 0.9, (10, 10, 30, 30))
    assert dentro_de_roi([camara, fuera], [0.3, 0.2, 0.7, 0.9], 640, 480) == [camara]
    assert dentro_de_roi([camara, fuera], None, 640, 480) == [camara, fuera]


def test_dibujar_oscurece_afuera_y_respeta_adentro():
    cuadro = np.full((100, 200, 3), 200, np.uint8)
    img = dibujar_roi(cuadro, [0.25, 0.25, 0.75, 0.75])
    assert img[5, 5].tolist() == [90, 90, 90]            # afuera: más oscuro
    assert img[50, 100].tolist() == [200, 200, 200]      # adentro: igual
    assert cuadro[5, 5].tolist() == [200, 200, 200]      # no modifica la imagen original
    assert dibujar_roi(cuadro, None) is cuadro


def test_api_valida_la_zona():
    c = TestClient(aplicacion.app)  # sin «with»: no arranca la cámara
    r = c.post("/api/config", json={"roi": [0.2, 0.1, 0.8, 0.923456]})
    assert r.status_code == 200 and r.json()["roi"] == [0.2, 0.1, 0.8, 0.9235]
    for mala in ([0.8, 0.1, 0.2, 0.9], [0.1, 0.1, 0.12, 0.9], [0, 0, 1.5, 1], [0.1, 0.2, 0.3]):
        r = c.post("/api/config", json={"roi": mala})
        assert r.status_code == 422, mala
    assert c.get("/api/config").json()["roi"] == [0.2, 0.1, 0.8, 0.9235]  # lo inválido no cambió nada
    r = c.post("/api/config", json={"roi": []})
    assert r.status_code == 200 and r.json()["roi"] is None


def _esperar(c, condicion, segundos=5):
    fin = time.time() + segundos
    while time.time() < fin:
        e = c.get("/api/estado").json()
        if condicion(e):
            return e
        time.sleep(0.1)
    raise AssertionError(f"No se cumplió la condición; detecciones: {e['detecciones']}")


def test_zona_que_deja_fuera_la_camara_de_goteo():
    with TestClient(aplicacion.app) as c:
        c.post("/api/config", json={"fuente": "simulador", "escenario_simulador": "normal", "roi": []})
        _esperar(c, lambda e: e["detecciones"]["camara"])
        c.post("/api/config", json={"roi": [0, 0, 0.3, 0.3]})  # esquina sin la cámara de goteo
        _esperar(c, lambda e: not e["detecciones"]["camara"])
        c.post("/api/config", json={"roi": []})
        _esperar(c, lambda e: e["detecciones"]["camara"])
