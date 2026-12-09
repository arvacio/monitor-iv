"""Une la fuente de video, el modelo, la lógica de alertas y las notificaciones."""

from __future__ import annotations

import threading
import time
from typing import Optional

import cv2

from .config import PARAMETROS_LOGICA, REINICIAN_FUENTE, VIDEOS, Config, ruta_modelo
from .fuentes import (ArchivoVideo, Camara, ContadorLinea, DetectorYolo, Simulador, dentro_de_roi,
                      dibujar_detecciones, dibujar_linea, dibujar_roi, mover_detecciones, recortar_roi)
from .logica import MonitorGoteo, Parametros
from .notificador import Notificador

CLASES_SIMULADOR = ["camara de goteo", "flujo continuo", "gota"]


class Servicio:
    def __init__(self, config: Config, url_app: Optional[str] = None):
        self.config = config
        self.notificador = Notificador(config, url_app)
        parametros = Parametros(**{k: config[k] for k in PARAMETROS_LOGICA})
        self.monitor = MonitorGoteo(parametros, notificar=self.notificador.enviar)

        self.estado_fuente = "detenida"  # cargando | activa | error
        self.error: Optional[str] = None
        self.advertencia: Optional[str] = None
        self.clases: list = []
        self.procesador: Optional[str] = None  # "CPU", "GPU NVIDIA (…)"…
        self._video: Optional[ArchivoVideo] = None  # si la fuente es un video de prueba

        self._lock_jpeg = threading.Lock()
        self._jpeg: Optional[bytes] = None
        self._jpeg_n = 0
        self._lock_fuente = threading.Lock()
        self._parar = threading.Event()
        self._hilo: Optional[threading.Thread] = None
        self._apagado = threading.Event()

    # ------------------------------------------------------------ ciclo de vida
    def iniciar(self) -> None:
        self._apagado = threading.Event()  # por si se reinicia tras detener()
        threading.Thread(target=self._bucle_tick, daemon=True, name="tick").start()
        self._lanzar()

    def detener(self) -> None:
        self._apagado.set()
        self._parar.set()

    def reiniciar_fuente(self) -> None:
        with self._lock_fuente:
            self._parar.set()
            if self._hilo is not None:
                self._hilo.join(timeout=5)
            self._lanzar()

    def _lanzar(self) -> None:
        fuente = self.config["fuente"]
        if fuente == "simulador":
            texto = "Simulador"
        elif fuente.startswith("video:"):
            texto = f"Video de prueba «{fuente[6:]}»"
        else:
            texto = f"Cámara «{fuente}»"
        self.monitor.iniciar_fuente(texto)
        with self._lock_jpeg:
            self._jpeg = None
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._trabajar, args=(self._parar,), daemon=True, name="deteccion")
        self._hilo.start()

    def aplicar(self, cambios: dict) -> None:
        cambiadas = self.config.actualizar(cambios)
        logica = {k: cambios[k] for k in PARAMETROS_LOGICA if k in cambiadas}
        if logica:
            self.monitor.actualizar(**logica)
        if cambiadas & set(REINICIAN_FUENTE):
            self.reiniciar_fuente()

    # ------------------------------------------------------------ hilos
    def _bucle_tick(self) -> None:
        while not self._apagado.is_set():
            self.monitor.tick()
            self._apagado.wait(0.25)

    def _trabajar(self, parar: threading.Event) -> None:
        fuente = self.config["fuente"]
        camara = simulador = detector = None
        self.error = self.advertencia = self.procesador = None
        self._video = None
        try:
            if fuente == "simulador":
                simulador = Simulador(lambda: self.config["escenario_simulador"],
                                      lambda: self.config["intervalo_objetivo"] or 1.5)
                self.clases = CLASES_SIMULADOR
            else:
                self.estado_fuente = "cargando"
                ruta = ruta_modelo(self.config["modelo"])
                if not ruta.is_file():
                    raise FileNotFoundError(f"No se encontró el modelo en {ruta}.")
                detector = DetectorYolo(ruta, self.config["dispositivo"])
                self.clases = list(detector.nombres.values())
                self.advertencia = detector.advertencia
                self.procesador = detector.procesador
                if fuente.startswith("video:"):
                    camara = ArchivoVideo(VIDEOS / fuente[6:], lambda: self.config["repetir_video"])
                    self._video = camara
                else:
                    camara = Camara(fuente)
            if parar.is_set():
                return
            self.estado_fuente = "activa"
        except Exception as e:  # modelo dañado, ultralytics sin instalar, etc.
            self.estado_fuente = "error"
            self.error = f"No se pudo iniciar la detección: {e}"
            return

        n = 0
        fallos = 0
        contador = ContadorLinea()
        roi_previa = self.config["roi"]
        try:
            while not parar.is_set():
                roi = self.config["roi"]  # zona de análisis; se lee en cada imagen: cambia al instante
                linea = self.config["linea_conteo"]
                if roi != roi_previa:  # otro recorte: los objetos seguidos ya no coinciden
                    roi_previa = roi
                    contador.reiniciar()
                    if detector is not None:
                        detector.reiniciar_seguimiento()
                if simulador is not None:
                    r = simulador.siguiente()
                    if r is None:
                        parar.wait(0.1)
                        continue
                    cuadro, t, dets = r
                    dets = dentro_de_roi(dets, roi, cuadro.shape[1], cuadro.shape[0])
                else:
                    r = camara.leer(n)
                    if r is None:
                        self.error = camara.error
                        parar.wait(0.005)
                        continue
                    cuadro, t, n = r
                    try:
                        recorte, (dx, dy) = recortar_roi(cuadro, roi)
                        dets = detector.detectar(recorte, self.config["confianza"], self.config["tamano_imagen"])
                        dets = mover_detecciones(dets, dx, dy)
                        # Si la GPU falló a medio camino, el detector ya pasó al CPU: que se vea.
                        self.procesador, self.advertencia = detector.procesador, detector.advertencia
                        fallos = 0
                        self.error = None
                    except Exception as e:
                        fallos += 1
                        self.error = f"Error al analizar la imagen: {e}"
                        parar.wait(min(2.0, 0.1 * fallos))
                        continue
                if parar.is_set():
                    break
                cruces = contador.actualizar(dets, linea, cuadro.shape[0], t) if linea is not None else None
                self.monitor.procesar_cuadro({d.rol for d in dets if d.rol}, t=t, cruces=cruces)
                cruce = contador.ultimo_cruce
                self._publicar(cuadro, dets, roi, linea, resaltar=cruce is not None and t - cruce[1] < 0.3)
        finally:
            if camara is not None:
                camara.cerrar()

    def _publicar(self, cuadro, dets, roi=None, linea=None, resaltar=False) -> None:
        img = dibujar_linea(dibujar_roi(cuadro.copy(), roi), linea, roi, resaltar)
        img = dibujar_detecciones(img, dets)
        alto, ancho = img.shape[:2]
        if ancho > 960:  # más liviano para el celular
            img = cv2.resize(img, (960, int(alto * 960 / ancho)))
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 72])
        if ok:
            with self._lock_jpeg:
                self._jpeg = buf.tobytes()
                self._jpeg_n += 1

    # ------------------------------------------------------------ consultas
    def ultimo_jpeg(self) -> tuple:
        with self._lock_jpeg:
            return self._jpeg, self._jpeg_n

    def estado(self) -> dict:
        e = self.monitor.estado()
        fuente = self.config["fuente"]
        video = self._video
        e["fuente"] = {
            "tipo": ("simulador" if fuente == "simulador"
                     else "video" if fuente.startswith("video:") else "camara"),
            "origen": fuente,
            "escenario": self.config["escenario_simulador"] if fuente == "simulador" else None,
            "estado": self.estado_fuente,
            "error": self.error,
            "advertencia": self.advertencia,
            "clases": self.clases,
            "procesador": self.procesador,
            "video": {"nombre": video.nombre, "posicion": video.posicion, "duracion": video.duracion,
                      "terminado": video.terminado, "vueltas": video.vueltas} if video else None,
        }
        e["notificaciones"] = {"activas": self.config["ntfy_activo"], "ultima": self.notificador.ultimo}
        return e
