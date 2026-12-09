"""Videos de prueba: reproducción a velocidad real y la API para subirlos y borrarlos.

Los videos se generan aquí mismo con OpenCV, así que no hace falta ningún archivo.
"""

import shutil
import subprocess
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as aplicacion  # conftest.py ya apuntó config y videos a una carpeta temporal
from monitor.config import VIDEOS, ruta_modelo
from monitor.fuentes import ArchivoVideo, info_video


def escribir_video(ruta, segundos=1.0, fps=30, ancho=320, alto=240):
    w = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"MJPG"), fps, (ancho, alto))
    for i in range(int(segundos * fps)):
        img = np.full((alto, ancho, 3), 40, np.uint8)
        cv2.putText(img, str(i), (20, 140), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 3)
        w.write(img)
    w.release()
    return ruta


def leer_durante(video, segundos):
    """Lee como lo hace el servicio y cuenta cuántos cuadros nuevos llegaron."""
    n = cuadros = 0
    fin = time.time() + segundos
    while time.time() < fin:
        r = video.leer(n)
        if r is None:
            time.sleep(0.002)
            continue
        n = r[2]
        cuadros += 1
    return cuadros


def esperar(cliente, condicion, segundos):
    fin = time.time() + segundos
    while time.time() < fin:
        e = cliente.get("/api/estado").json()
        if condicion(e):
            return e
        time.sleep(0.2)
    raise AssertionError(f"No se cumplió la condición; última fuente: {e['fuente']}")


def test_info_video(tmp_path):
    info = info_video(escribir_video(tmp_path / "a.avi", 2.0))
    assert (info["ancho"], info["alto"]) == (320, 240)
    assert abs(info["duracion"] - 2.0) < 0.1
    basura = tmp_path / "b.mp4"
    basura.write_bytes(b"no soy un video" * 100)
    assert info_video(basura) is None


def test_video_va_a_velocidad_real_y_se_repite(tmp_path):
    video = ArchivoVideo(escribir_video(tmp_path / "a.avi", 1.0), lambda: True)
    try:
        cuadros = leer_durante(video, 2.5)
    finally:
        video.cerrar()
    # 30 cuadros por segundo: ni más rápido (contaría gotas de más) ni mucho más lento.
    assert 60 <= cuadros <= 80, cuadros
    assert video.vueltas == 2
    assert video.error is None
    assert abs(video.duracion - 1.0) < 0.05


def test_video_sin_repetir_se_detiene_y_lo_avisa(tmp_path):
    video = ArchivoVideo(escribir_video(tmp_path / "a.avi", 1.0), lambda: False)
    try:
        cuadros = leer_durante(video, 1.6)
    finally:
        video.cerrar()
    assert 25 <= cuadros <= 31, cuadros
    assert video.terminado and video.vueltas == 0
    assert "terminó" in video.error


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Hace falta ffmpeg para crear un video de ritmo variable.")
def test_video_de_ritmo_variable_respeta_el_tiempo_real(tmp_path):
    # Como graban muchos celulares: 15 cuadros a 30/s (0.5 s) y luego 30 cuadros a 15/s (2 s).
    ruta = tmp_path / "variable.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30", "-frames:v", "45",
         "-vf", "setpts='if(lt(N,15),N/30,0.5+(N-15)/15)/TB'", "-fps_mode", "vfr",
         "-c:v", "mjpeg", "-q:v", "5", str(ruta)],
        check=True, timeout=60)
    video = ArchivoVideo(ruta, lambda: False)
    try:
        inicio = time.time()
        n = ultimo = 0
        while not video.terminado and time.time() - inicio < 6:
            r = video.leer(n)
            if r is None:
                time.sleep(0.002)
                continue
            n, ultimo = r[2], r[1]
        recorrido = ultimo - inicio
    finally:
        video.cerrar()
    assert video.terminado
    assert 2.2 < recorrido < 2.9, recorrido  # con un ritmo fijo de 30/s terminaría en 1.5 s


def test_video_que_no_existe_da_error(tmp_path):
    video = ArchivoVideo(tmp_path / "no-existe.mp4", lambda: True)
    time.sleep(0.3)
    video.cerrar()
    assert "No se pudo abrir" in video.error


def test_api_de_videos(tmp_path):
    original = escribir_video(tmp_path / "x.avi", 2.0).read_bytes()
    binario = {"Content-Type": "application/octet-stream"}
    with TestClient(aplicacion.app) as c:
        assert c.post("/api/config", json={"ntfy_activo": False}).status_code == 200  # nada sale a internet

        # Subir: el nombre se limpia y no se sobrescribe un video con el mismo nombre.
        r = c.post("/api/videos", params={"nombre": "Goteo de prueba.AVI"}, content=original, headers=binario)
        assert r.status_code == 200, r.text
        nombre = r.json()["nombre"]
        assert nombre == "Goteo_de_prueba.avi"
        assert abs(r.json()["duracion"] - 2.0) < 0.1
        r = c.post("/api/videos", params={"nombre": "Goteo de prueba.avi"}, content=original, headers=binario)
        assert r.json()["nombre"] == "Goteo_de_prueba-2.avi"
        assert {v["nombre"] for v in c.get("/api/videos").json()} == {nombre, "Goteo_de_prueba-2.avi"}

        # Lo que se rechaza, sin dejar archivos a medias.
        assert c.post("/api/videos", params={"nombre": "programa.exe"}, content=b"x", headers=binario).status_code == 422
        assert c.post("/api/videos", params={"nombre": "roto.mp4"}, content=b"basura" * 500,
                      headers=binario).status_code == 422
        assert c.post("/api/videos", params={"nombre": "vacio.mp4"}, content=b"", headers=binario).status_code == 422
        assert sorted(p.name for p in VIDEOS.iterdir()) == ["Goteo_de_prueba-2.avi", "Goteo_de_prueba.avi"]
        assert c.post("/api/config", json={"fuente": "video:no-existe.mp4"}).status_code == 422
        assert c.post("/api/config", json={"fuente": "video:../config.json"}).status_code == 422
        assert c.delete("/api/videos/no-existe.mp4").status_code == 404

        # Usarlo como fuente (carga el modelo real).
        if not ruta_modelo(c.get("/api/config").json()["modelo"]).is_file():
            pytest.skip("No está el modelo para analizar el video.")
        assert c.post("/api/config", json={"fuente": "video:" + nombre}).status_code == 200
        e = esperar(c, lambda e: (e["fuente"]["video"] or {}).get("posicion", 0) > 0.3, 90)
        assert e["fuente"]["tipo"] == "video"
        assert e["fuente"]["estado"] == "activa"
        assert e["fuente"]["video"]["nombre"] == nombre

        # No se puede borrar mientras se usa; después sí.
        assert c.delete("/api/videos/" + nombre).status_code == 409
        assert c.post("/api/config", json={"fuente": "simulador"}).status_code == 200
        assert c.delete("/api/videos/" + nombre).status_code == 200
        assert c.delete("/api/videos/Goteo_de_prueba-2.avi").status_code == 200
        assert c.get("/api/videos").json() == []
