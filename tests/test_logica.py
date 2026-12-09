"""Pruebas de la lógica de alertas con video simulado (sin cámara ni modelo)."""

import math

from monitor.logica import CAMARA, FLUJO, GOTA, MonitorGoteo, Parametros


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def crear(objetivo=1.5, **kw):
    reloj = Reloj()
    avisos = []
    m = MonitorGoteo(Parametros(intervalo_objetivo=objetivo, **kw),
                     notificar=lambda *a: avisos.append(a), reloj=reloj)
    return m, reloj, avisos


def correr(m, reloj, segundos, fps=30, intervalo=None, visible=0.3, camara=True,
           flujo=False, primera=0.5, hay_video=True):
    """Simula `segundos` de video. Cae una gota cada `intervalo` s, visible `visible` s."""
    inicio = reloj.t
    fin = inicio + segundos
    paso = 1.0 / fps
    while reloj.t < fin - 1e-9:
        if hay_video:
            presentes = set()
            if camara:
                presentes.add(CAMARA)
            if flujo:
                presentes.add(FLUJO)
            if intervalo:
                rel = reloj.t - inicio - primera
                if rel >= 0:
                    k = math.floor(rel / intervalo)
                    if rel - k * intervalo < visible:
                        presentes.add(GOTA)
            m.procesar_cuadro(presentes, t=reloj.t)
        m.tick(reloj.t)
        reloj.t += paso


def tipos(m):
    return {a["tipo"] for a in m.estado()["alertas"]}


def test_ritmo_normal_sin_alertas():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 20, intervalo=1.5)
    e = m.estado()
    assert e["nivel"] == "normal"
    assert abs(e["ritmo"] - 40) < 1
    assert e["total_gotas"] == 13
    assert avisos == []


def test_cada_gota_cuenta_una_vez_aunque_parpadee():
    m, reloj, _ = crear(objetivo=None)
    # Una gota visible 0.3 s, pero el modelo no la ve en un cuadro intermedio.
    vistos = [True] * 4 + [False] + [True] * 4
    for v in vistos:
        m.procesar_cuadro({CAMARA, GOTA} if v else {CAMARA}, t=reloj.t)
        reloj.t += 1 / 30
    assert m.estado()["total_gotas"] == 1


def test_pocos_fps_no_cuenta_doble():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 20, fps=5, intervalo=1.5, visible=0.45)
    e = m.estado()
    assert e["total_gotas"] == 13
    assert abs(e["ritmo"] - 40) < 2
    assert e["nivel"] == "normal"


def test_ritmo_lento():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 20, intervalo=2.5)
    assert tipos(m) == {"ritmo_lento"}
    assert avisos[0][0] == "Goteo demasiado lento"


def test_ritmo_rapido():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 20, intervalo=1.0)
    assert tipos(m) == {"ritmo_rapido"}


def test_goteo_detenido_y_recuperacion():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 10, intervalo=1.5)
    correr(m, reloj, 6)  # dejan de caer gotas
    assert tipos(m) == {"goteo_detenido"}
    assert avisos[-1][2] == "urgente"
    # Vuelve a gotear: el hueco no debe provocar después una alerta de "lento".
    correr(m, reloj, 15, intervalo=1.5)
    assert tipos(m) == set()
    assert m.estado()["nivel"] == "normal"


def test_flujo_breve_no_alerta_pero_sostenido_si():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 5, intervalo=1.5)
    correr(m, reloj, 1, flujo=True)
    assert "flujo_continuo" not in tipos(m)
    correr(m, reloj, 3, flujo=True)
    assert tipos(m) == {"flujo_continuo"}
    assert m.estado()["nivel"] == "urgente"
    assert any(a[0] == "Flujo continuo" and a[2] == "urgente" for a in avisos)


def test_camara_no_visible_no_dispara_goteo_detenido():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 10, intervalo=1.5)
    correr(m, reloj, 6, camara=False)  # alguien tapa la cámara
    assert tipos(m) == {"camara_no_visible"}
    # Al volver a verse, el tiempo tapado no cuenta como "sin gotas".
    correr(m, reloj, 1, intervalo=1.5)
    assert "goteo_detenido" not in tipos(m)
    correr(m, reloj, 10, intervalo=1.5)
    assert tipos(m) == set()


def test_sin_video():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 5, intervalo=1.5)
    correr(m, reloj, 5, hay_video=False)
    assert tipos(m) == {"sin_video"}
    correr(m, reloj, 10, intervalo=1.5)
    assert "sin_video" not in tipos(m)
    assert "goteo_detenido" not in tipos(m)


def test_sin_video_al_arrancar_respeta_la_espera():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 15, hay_video=False)
    assert tipos(m) == set()  # todavía puede estar cargando el modelo
    correr(m, reloj, 10, hay_video=False)
    assert tipos(m) == {"sin_video"}


def test_pausa_suprime_alertas():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 5, intervalo=1.5)
    m.pausar()
    correr(m, reloj, 10)
    assert tipos(m) == set()
    assert m.estado()["nivel"] == "pausa"
    assert avisos == []


def test_alerta_se_repite_cada_minuto():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 5, intervalo=1.5)
    correr(m, reloj, 130)
    detenido = [a for a in avisos if a[0] == "Goteo detenido"]
    assert [a[3] for a in detenido] == [False, True, True]


def activadas(m):
    return [e["tipo"] for e in m.lista_eventos() if e["evento"] == "activada"]


def test_fin_de_flujo_no_dispara_goteo_detenido():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 10, intervalo=1.5)
    correr(m, reloj, 12, flujo=True)  # chorro largo, sin gotas
    correr(m, reloj, 10, intervalo=1.5)
    assert activadas(m) == ["flujo_continuo"]
    assert m.estado()["nivel"] == "normal"


def test_video_cortado_no_dispara_goteo_detenido():
    m, reloj, _ = crear(objetivo=1.5)
    correr(m, reloj, 5, intervalo=1.5)
    correr(m, reloj, 2.5)  # hay video pero aún no toca otra gota
    correr(m, reloj, 8, hay_video=False)  # el límite de "detenido" se cumple sin video
    assert activadas(m) == ["sin_video"]


def test_alerta_no_se_resuelve_ni_repite_por_un_corte_de_video():
    m, reloj, avisos = crear(objetivo=1.5)
    correr(m, reloj, 20, intervalo=2.5)  # lento
    correr(m, reloj, 6, hay_video=False)
    assert tipos(m) == {"ritmo_lento", "sin_video"}
    correr(m, reloj, 3, intervalo=2.5)
    assert activadas(m) == ["ritmo_lento", "sin_video"]
    assert len([a for a in avisos if a[0] == "Goteo demasiado lento"]) == 1


def test_sin_objetivo_solo_vigila_flujo_y_camara():
    m, reloj, _ = crear(objetivo=None)
    correr(m, reloj, 20)  # sin gotas
    assert tipos(m) == set()
    assert m.estado()["nivel"] == "sin_objetivo"
    correr(m, reloj, 3, flujo=True)
    assert tipos(m) == {"flujo_continuo"}
