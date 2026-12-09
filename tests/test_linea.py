"""Línea de conteo: cruces con el id del tracker, lógica, dibujo y validación en la API."""

import numpy as np
from fastapi.testclient import TestClient

import app as aplicacion  # conftest.py ya apuntó la configuración a una carpeta temporal
from monitor.fuentes import ContadorLinea, Deteccion, dibujar_linea
from monitor.logica import CAMARA, GOTA, MonitorGoteo, Parametros


def gota(id_, cy):
    return Deteccion(GOTA, "gota", 0.9, (90, cy - 5, 110, cy + 5), id_)


def test_cuenta_en_cuanto_el_recuadro_toca_la_linea():
    c = ContadorLinea()  # línea a la mitad de una imagen de 100 px: y = 50; la gota mide 10 px
    assert c.actualizar([gota(1, 20)], 0.5, 100, 0.00) == 0
    assert c.actualizar([gota(1, 46)], 0.5, 100, 0.03) == 1  # el borde de abajo (51) toca la línea
    assert c.actualizar([gota(1, 50)], 0.5, 100, 0.06) == 0  # la misma gota no se cuenta dos veces
    assert c.actualizar([gota(1, 54)], 0.5, 100, 0.09) == 0
    assert c.actualizar([gota(2, 30)], 0.5, 100, 1.00) == 0
    assert c.actualizar([gota(2, 52)], 0.5, 100, 1.03) == 1  # otra gota, otro id


def test_cuenta_aunque_el_tracker_aun_no_le_de_id():
    c = ContadorLinea()
    assert c.actualizar([gota(None, 48)], 0.5, 100, 0.00) == 1  # primer cuadro: todavía sin id
    assert c.actualizar([gota(7, 52)], 0.5, 100, 0.03) == 0     # ya con id: es la misma gota
    assert c.actualizar([gota(None, 50)], 0.5, 100, 1.00) == 1  # la siguiente gota


def test_cuenta_si_salta_la_linea_entre_dos_cuadros():
    c = ContadorLinea()
    assert c.actualizar([gota(1, 30)], 0.5, 100, 0.00) == 0
    assert c.actualizar([gota(1, 70)], 0.5, 100, 0.03) == 1  # de 35 a 65-75: no la tocó en ningún cuadro


def test_no_cuenta_lejos_de_la_linea_ni_otras_clases():
    c = ContadorLinea()
    assert c.actualizar([gota(3, 80)], 0.5, 100, 0.0) == 0       # apareció ya abajo, sin tocarla
    assert c.actualizar([gota(4, 20)], 0.5, 100, 0.1) == 0
    camara = Deteccion(CAMARA, "camara", 0.9, (0, 0, 100, 100), 9)
    assert c.actualizar([camara], 0.5, 100, 0.3) == 0
    assert c.actualizar([gota(5, 50)], None, 100, 0.4) == 0      # sin línea


def test_dos_gotas_seguidas_rapidas_cuentan_las_dos():
    c = ContadorLinea()
    t = 0.0
    for i in range(1, 4):  # una gota cada 0.4 s, 30 cuadros por segundo
        cuentas = []
        for y in range(20, 80, 6):
            cuentas.append(c.actualizar([gota(i, y)], 0.5, 100, t))
            t += 1 / 30
        assert sum(cuentas) == 1
        t += 0.1


def test_la_logica_cuenta_los_cruces_y_no_las_apariciones():
    m = MonitorGoteo(Parametros(), reloj=lambda: 0.0)
    # La gota se ve en muchos cuadros, pero solo cuenta cuando cruza.
    for i in range(10):
        m.procesar_cuadro({CAMARA, GOTA}, t=1 + i * 0.03, cruces=0)
    assert m.total_gotas == 0
    m.procesar_cuadro({CAMARA, GOTA}, t=1.4, cruces=1)
    m.procesar_cuadro({CAMARA}, t=3.0, cruces=0)
    m.procesar_cuadro({CAMARA, GOTA}, t=3.4, cruces=1)
    assert m.total_gotas == 2 and list(m.intervalos) == [2.0]


def test_dibujar_linea():
    cuadro = np.zeros((100, 200, 3), np.uint8)
    img = dibujar_linea(cuadro.copy(), 0.5)
    assert img[50, 100].tolist() == [255, 0, 255]
    assert dibujar_linea(cuadro, None) is cuadro


def test_api_valida_la_linea():
    c = TestClient(aplicacion.app)  # sin «with»: no arranca la cámara
    r = c.post("/api/config", json={"linea_conteo": 0.456789})
    assert r.status_code == 200 and r.json()["linea_conteo"] == 0.4568
    for mala in (-0.1, 1, 1.5):
        assert c.post("/api/config", json={"linea_conteo": mala}).status_code == 422, mala
    r = c.post("/api/config", json={"linea_conteo": 0})
    assert r.status_code == 200 and r.json()["linea_conteo"] is None
