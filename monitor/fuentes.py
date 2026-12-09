"""De dónde salen las imágenes y las detecciones: una cámara con el modelo
YOLO, o el simulador para probar la app sin cámara ni suero reales."""

from __future__ import annotations

import random
import re
import shutil
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .logica import CAMARA, FLUJO, GOTA

NOMBRE_ROL = {CAMARA: "cámara de goteo", GOTA: "gota", FLUJO: "flujo continuo"}


@dataclass
class Deteccion:
    rol: Optional[str]
    nombre: str
    confianza: float
    caja: tuple  # x1, y1, x2, y2 en píxeles
    id: Optional[int] = None  # número de seguimiento (BoT-SORT): la misma gota conserva su id entre cuadros


def sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def rol_de_clase(nombre: str) -> Optional[str]:
    """Traduce el nombre de una clase del modelo al rol que usa la lógica."""
    n = sin_acentos(nombre).lower()
    if "camara" in n or "caudal" in n:  # el equipo también le dice "caudal"
        return CAMARA
    if "flujo" in n or "chorro" in n:
        return FLUJO
    if "gota" in n:
        return GOTA
    return None


def origen_de_video(texto: str):
    t = str(texto).strip()
    if t.isdigit():
        return int(t)
    # DroidCam muestra en el celular solo «http://IP:4747/», pero el video está en /video.
    if re.match(r"^https?://[^/]+:4747/?$", t, re.IGNORECASE):
        return t.rstrip("/") + "/video"
    return t


class Camara:
    """Lee la cámara en su propio hilo y conserva solo la imagen más reciente.

    Así el modelo nunca procesa imágenes atrasadas, algo común con las cámaras
    por red (como el celular con IP Webcam)."""

    def __init__(self, origen: str):
        self.origen = origen_de_video(origen)
        self.error: Optional[str] = None
        self._lock = threading.Lock()
        self._cuadro = None
        self._hora = 0.0
        self._n = 0
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="camara")
        self._hilo.start()

    def _abrir(self):
        if isinstance(self.origen, int) and sys.platform == "win32":
            cap = cv2.VideoCapture(self.origen, cv2.CAP_DSHOW)  # en Windows abre más rápido
        else:
            cap = cv2.VideoCapture(self.origen)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _bucle(self) -> None:
        cap = None
        while not self._parar.is_set():
            if cap is None:
                cap = self._abrir()
                if not cap.isOpened():
                    cap.release()
                    cap = None
                    self.error = f"No se pudo abrir la cámara «{self.origen}». Reintentando…"
                    self._parar.wait(2.0)
                    continue
                self.error = None
            ok, cuadro = cap.read()
            if not ok:
                cap.release()
                cap = None
                self.error = "La cámara dejó de enviar imágenes. Reintentando…"
                self._parar.wait(1.0)
                continue
            with self._lock:
                self._cuadro, self._hora, self._n = cuadro, time.time(), self._n + 1
        if cap is not None:
            cap.release()

    def leer(self, ultimo_n: int):
        """Devuelve (cuadro, hora, n) si hay una imagen nueva desde `ultimo_n`."""
        with self._lock:
            if self._cuadro is None or self._n == ultimo_n:
                return None
            return self._cuadro, self._hora, self._n

    def cerrar(self) -> None:
        self._parar.set()
        self._hilo.join(timeout=3)


class ArchivoVideo:
    """Reproduce un video grabado como si fuera una cámara en vivo.

    Respeta la velocidad original del video: si la computadora no alcanza, se
    salta cuadros en vez de ir más lento. Así los tiempos entre gotas son los
    reales y la lógica de alertas funciona igual que con la cámara."""

    ANCHO_MAX = 1280  # los videos de celular en 4K se reducen: el modelo usa 640 px de todos modos
    MAX_SALTOS = 15   # cuadros seguidos que se pueden saltar antes de re-sincronizar

    def __init__(self, ruta, repetir):
        self.ruta = Path(ruta)
        self.nombre = self.ruta.name
        self._repetir = repetir  # función: lee la configuración en vivo
        self.duracion: Optional[float] = None
        self.posicion = 0.0
        self.vueltas = 0
        self.terminado = False
        self._error: Optional[str] = None
        self._lock = threading.Lock()
        self._cuadro = None
        self._hora = 0.0
        self._n = 0
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="video")
        self._hilo.start()

    @property
    def error(self) -> Optional[str]:
        if self._error:
            return self._error
        if self.terminado:
            return "El video terminó. Activa «Repetir al terminar» o pulsa Aplicar para verlo otra vez."
        return None

    def _bucle(self) -> None:
        while not self._parar.is_set():
            cap = cv2.VideoCapture(str(self.ruta))
            if not cap.isOpened():
                self._error = f"No se pudo abrir el video «{self.nombre}»."
                return
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not 1 <= fps <= 240:
                fps = 30.0
            total = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            self.duracion = total / fps if total and total > 0 else None
            periodo = 1.0 / fps
            inicio = time.perf_counter()
            i = mostrados = saltos = 0
            primera = None   # marca del primer cuadro (algunos videos no empiezan en 0)
            t_video = -periodo
            while not self._parar.is_set():
                if not cap.grab():
                    break  # fin del video
                i += 1
                # Cada cuadro se muestra en su momento real: muchos celulares graban con
                # cuadros a ritmo variable y un ritmo fijo falsearía el tiempo entre gotas.
                marca = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                if primera is None:
                    primera = marca
                siguiente = marca - primera
                t_video = siguiente if siguiente > t_video else t_video + periodo
                atraso = time.perf_counter() - (inicio + t_video)
                if atraso > periodo and saltos < self.MAX_SALTOS:
                    saltos += 1
                    continue  # vamos atrasados: este cuadro no se muestra
                saltos = 0
                if atraso > 1.0:
                    inicio += atraso  # ni saltando cuadros alcanza: se re-sincroniza
                elif atraso < 0 and self._parar.wait(-atraso):
                    break
                ok, cuadro = cap.retrieve()
                if not ok:
                    continue
                alto, ancho = cuadro.shape[:2]
                if ancho > self.ANCHO_MAX:
                    cuadro = cv2.resize(cuadro, (self.ANCHO_MAX, int(alto * self.ANCHO_MAX / ancho)))
                with self._lock:
                    self._cuadro, self._hora, self._n = cuadro, time.time(), self._n + 1
                self.posicion = t_video
                mostrados += 1
            cap.release()
            resto = inicio + t_video + periodo - time.perf_counter()  # el último cuadro también dura su tiempo
            if resto > 0:
                self._parar.wait(resto)
            if self._parar.is_set():
                return
            if mostrados == 0:
                self._error = f"El video «{self.nombre}» no tiene imágenes que se puedan leer."
                return
            # Llegó al final: espera a que se active "repetir" (o a que lo cierren).
            self.terminado = True
            while not self._parar.is_set() and not self._repetir():
                self._parar.wait(0.3)
            if self._parar.is_set():
                return
            self.terminado = False
            self.vueltas += 1

    def leer(self, ultimo_n: int):
        with self._lock:
            if self._cuadro is None or self._n == ultimo_n:
                return None
            return self._cuadro, self._hora, self._n

    def cerrar(self) -> None:
        self._parar.set()
        self._hilo.join(timeout=3)


def info_video(ruta) -> Optional[dict]:
    """Duración y tamaño de un video, o None si OpenCV no lo puede leer."""
    cap = cv2.VideoCapture(str(ruta))
    try:
        if not cap.isOpened():
            return None
        ok, cuadro = cap.read()
        if not ok or cuadro is None:
            return None
        fps = cap.get(cv2.CAP_PROP_FPS)
        total = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        fps_valido = 1 <= fps <= 240
        return {
            "duracion": total / fps if fps_valido and total > 0 else None,
            "ancho": int(cuadro.shape[1]),
            "alto": int(cuadro.shape[0]),
            "fps": round(fps, 1) if fps_valido else None,
        }
    finally:
        cap.release()


def elegir_dispositivo(pedido: str = "gpu") -> tuple:
    """Decide dónde corre el modelo: (device para YOLO, nombre para mostrar, aviso o None).

    - "gpu": GPU NVIDIA si PyTorch la puede usar, si no GPU de Apple; si no hay, CPU.
    - "cpu": siempre CPU.
    """
    import torch

    if str(pedido or "").strip().lower() == "cpu":
        return "cpu", "CPU", None
    if torch.cuda.is_available():
        return "0", f"GPU NVIDIA ({torch.cuda.get_device_name(0)})", None
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps", "GPU de Apple", None
    if shutil.which("nvidia-smi") and torch.version.cuda is None:
        aviso = ("Hay una GPU NVIDIA, pero el PyTorch instalado no la puede usar: se usa el CPU. "
                 "Instala PyTorch con CUDA para que vaya más rápido.")
    else:
        aviso = None  # sin GPU: se usa el CPU, que es lo esperado
    return "cpu", "CPU", aviso


class DetectorYolo:
    def __init__(self, ruta, dispositivo: str = "gpu"):
        from ultralytics import YOLO  # se importa aquí para que el simulador funcione sin ultralytics

        self.modelo = YOLO(str(ruta))
        self.nombres = {int(i): str(n) for i, n in self.modelo.names.items()}
        self.roles = {i: rol_de_clase(n) for i, n in self.nombres.items()}
        faltan = [NOMBRE_ROL[r] for r in (CAMARA, GOTA, FLUJO) if r not in self.roles.values()]
        avisos = [f"El modelo no tiene clase para: {', '.join(faltan)}. Esas alertas no funcionarán."] if faltan else []

        self.dispositivo, self.procesador, aviso = elegir_dispositivo(dispositivo)
        try:
            self._calentar()
        except Exception as e:  # GPU sin memoria, driver viejo, etc.: se sigue con el CPU
            if self.dispositivo == "cpu":
                raise
            aviso = f"La {self.procesador} falló ({str(e)[:120]}): se usa el CPU."
            self.dispositivo, self.procesador = "cpu", "CPU"
            self._calentar()
        if aviso:
            avisos.append(aviso)
        self.advertencia = " ".join(avisos) or None

    def _calentar(self) -> None:
        # Una primera pasada: comprueba que el procesador funciona y la primera imagen real no tarda de más.
        self.modelo.predict(np.zeros((320, 320, 3), np.uint8), device=self.dispositivo, verbose=False)

    def detectar(self, cuadro, confianza: float, tamano: int) -> list:
        # track() en vez de predict(): BoT-SORT le da a cada objeto un id que se conserva entre
        # cuadros, así se sabe cuándo la MISMA gota cruza la línea de conteo.
        try:
            r = self.modelo.track(cuadro, persist=True, tracker="botsort.yaml", conf=confianza, imgsz=tamano,
                                  device=self.dispositivo, verbose=False)[0]
        except Exception as e:
            if self.dispositivo == "cpu":
                raise
            # La GPU falló a medio camino (sin memoria, driver): se sigue con el CPU.
            self.advertencia = f"La {self.procesador} falló ({str(e)[:120]}): se usa el CPU."
            self.dispositivo, self.procesador = "cpu", "CPU"
            self.reiniciar_seguimiento()
            r = self.modelo.track(cuadro, persist=True, tracker="botsort.yaml", conf=confianza, imgsz=tamano,
                                  device="cpu", verbose=False)[0]
        if r.boxes is None:
            return []
        ids = r.boxes.id.int().tolist() if r.boxes.id is not None else [None] * len(r.boxes)
        return [Deteccion(self.roles.get(int(c)), self.nombres.get(int(c), str(int(c))),
                          float(p), tuple(int(v) for v in caja), i)
                for caja, p, c, i in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist(), ids)]

    def reiniciar_seguimiento(self) -> None:
        """Olvida los objetos seguidos (p. ej., al cambiar la zona: las coordenadas ya no coinciden)."""
        predictor = getattr(self.modelo, "predictor", None)
        for t in getattr(predictor, "trackers", None) or []:
            t.reset()


class Simulador:
    """Dibuja un gotero sintético y entrega las detecciones que daría el modelo.

    Sirve para probar la app y como respaldo en una presentación."""

    ESCENARIOS = {
        "normal": "Goteo al ritmo objetivo",
        "lento": "Goteo 60 % más lento",
        "rapido": "Goteo 40 % más rápido",
        "detenido": "No caen gotas",
        "flujo": "Flujo continuo (chorro)",
        "tapada": "Cámara de goteo tapada",
        "sin_video": "La cámara no envía imágenes",
    }
    ANCHO, ALTO, FPS = 640, 480, 30
    CAMARA_CAJA = (250, 130, 390, 410)
    PUNTA_Y, LIQUIDO_Y = 172, 352
    CAIDA = 0.32  # s que tarda una gota en caer

    def __init__(self, escenario, intervalo):
        self._escenario = escenario  # funciones: leen la configuración en vivo
        self._intervalo = intervalo
        ahora = time.time()
        self._proxima = ahora + 0.6
        self._caida_desde: Optional[float] = None
        self._id_gota = 0
        self._siguiente_cuadro = ahora
        self._fondo = self._dibujar_fondo()

    def _dibujar_fondo(self) -> np.ndarray:
        img = np.full((self.ALTO, self.ANCHO, 3), (236, 232, 228), np.uint8)
        x1, y1, x2, y2 = self.CAMARA_CAJA
        cx = (x1 + x2) // 2
        cv2.line(img, (cx, 0), (cx, y1), (190, 186, 182), 10)           # tubo desde la bolsa
        cv2.line(img, (cx, y2), (cx, self.ALTO), (190, 186, 182), 10)   # tubo hacia el paciente
        capa = img.copy()
        cv2.rectangle(capa, (x1, y1), (x2, y2), (250, 238, 222), -1)
        cv2.rectangle(capa, (x1, self.LIQUIDO_Y + 8), (x2, y2), (214, 170, 120), -1)  # líquido
        img = cv2.addWeighted(capa, 0.85, img, 0.15, 0)
        cv2.rectangle(img, (x1, y1), (x2, y2), (150, 140, 130), 2)
        cv2.rectangle(img, (cx - 9, y1), (cx + 9, self.PUNTA_Y - 6), (150, 140, 130), -1)  # boquilla
        return img

    def siguiente(self):
        espera = self._siguiente_cuadro - time.time()
        if espera > 0:
            time.sleep(espera)
        self._siguiente_cuadro = max(self._siguiente_cuadro + 1 / self.FPS, time.time())
        t = time.time()

        esc = self._escenario()
        if esc == "sin_video":
            return None
        cuadro = self._fondo.copy()
        dets = []
        x1, y1, x2, y2 = self.CAMARA_CAJA
        cx = (x1 + x2) // 2
        tapada = esc == "tapada"
        if not tapada:
            dets.append(Deteccion(CAMARA, "camara de goteo", random.uniform(0.88, 0.96), self.CAMARA_CAJA))

        if esc in ("normal", "lento", "rapido", "tapada"):
            intervalo = self._intervalo() * {"lento": 1.6, "rapido": 0.6}.get(esc, 1.0)
            if t >= self._proxima:
                self._caida_desde = t
                self._id_gota += 1
                self._proxima = t + intervalo * random.uniform(0.96, 1.04)
            self._proxima = min(self._proxima, t + intervalo * 1.05)  # si el objetivo cambia
        else:
            self._proxima = t + 0.6

        if self._caida_desde is not None:
            f = (t - self._caida_desde) / self.CAIDA
            if f > 1:
                self._caida_desde = None
            elif not tapada and esc != "flujo":
                y = int(self.PUNTA_Y + (self.LIQUIDO_Y - self.PUNTA_Y) * f * f)
                cv2.circle(cuadro, (cx, y), 7, (200, 140, 70), -1)
                cv2.circle(cuadro, (cx - 2, y - 2), 2, (255, 240, 225), -1)
                dets.append(Deteccion(GOTA, "gota", random.uniform(0.75, 0.93), (cx - 10, y - 11, cx + 10, y + 11), self._id_gota))

        if esc == "flujo":
            ondula = int(2 * np.sin(t * 25))
            cv2.line(cuadro, (cx + ondula, self.PUNTA_Y), (cx, self.LIQUIDO_Y + 8), (200, 140, 70), 6)
            dets.append(Deteccion(FLUJO, "flujo continuo", random.uniform(0.7, 0.9),
                                  (cx - 12, self.PUNTA_Y - 4, cx + 12, self.LIQUIDO_Y + 10)))
        if tapada:
            cv2.ellipse(cuadro, (cx + 30, 280), (190, 130), -15, 0, 360, (120, 150, 190), -1)

        cv2.putText(cuadro, "SIMULADOR", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (90, 90, 90), 2)
        return cuadro, t, dets


# ------------------------------------------------------------------ zona de análisis (ROI)
# La zona es [x1, y1, x2, y2] en fracciones de la imagen (0 a 1): esquina superior izquierda e
# inferior derecha. Así sirve igual para cualquier resolución de cámara.
COLOR_ZONA = (0, 200, 255)  # amarillo (BGR)


def caja_roi(roi, ancho: int, alto: int) -> Optional[tuple]:
    """La zona en píxeles (x1, y1, x2, y2), o None si no hay zona o no es válida."""
    try:
        x1, y1, x2, y2 = (float(v) for v in roi)
    except (TypeError, ValueError):
        return None
    caja = (int(max(0.0, x1) * ancho), int(max(0.0, y1) * alto),
            int(min(1.0, x2) * ancho), int(min(1.0, y2) * alto))
    if caja[2] - caja[0] < 8 or caja[3] - caja[1] < 8:
        return None
    return caja


def recortar_roi(cuadro: np.ndarray, roi) -> tuple:
    """El pedazo de la imagen dentro de la zona y su esquina superior izquierda (dx, dy).

    Solo ese pedazo entra al modelo: lo de afuera no cuenta y la cámara de goteo se ve más grande.
    (Tapar lo de afuera con negro hacía que el modelo dejara de reconocer la cámara de goteo.)"""
    caja = caja_roi(roi, cuadro.shape[1], cuadro.shape[0])
    if caja is None:
        return cuadro, (0, 0)
    x1, y1, x2, y2 = caja
    return np.ascontiguousarray(cuadro[y1:y2, x1:x2]), (x1, y1)


def mover_detecciones(dets: list, dx: int, dy: int) -> list:
    """Pasa las cajas detectadas en el recorte a coordenadas de la imagen completa."""
    if not (dx or dy):
        return dets
    return [Deteccion(d.rol, d.nombre, d.confianza,
                      (d.caja[0] + dx, d.caja[1] + dy, d.caja[2] + dx, d.caja[3] + dy), d.id) for d in dets]


def dentro_de_roi(dets: list, roi, ancho: int, alto: int) -> list:
    """Solo las detecciones cuyo centro cae dentro de la zona (lo usa el simulador)."""
    caja = caja_roi(roi, ancho, alto)
    if caja is None:
        return dets
    x1, y1, x2, y2 = caja
    return [d for d in dets
            if x1 <= (d.caja[0] + d.caja[2]) / 2 <= x2 and y1 <= (d.caja[1] + d.caja[3]) / 2 <= y2]


def dibujar_roi(cuadro: np.ndarray, roi) -> np.ndarray:
    """Oscurece lo que queda fuera de la zona y la marca con un recuadro amarillo."""
    caja = caja_roi(roi, cuadro.shape[1], cuadro.shape[0])
    if caja is None:
        return cuadro
    x1, y1, x2, y2 = caja
    dentro = cuadro[y1:y2, x1:x2].copy()
    salida = cv2.convertScaleAbs(cuadro, alpha=0.45)
    salida[y1:y2, x1:x2] = dentro
    grosor = max(2, round(cuadro.shape[1] / 480))
    cv2.rectangle(salida, (x1, y1), (x2 - 1, y2 - 1), COLOR_ZONA, grosor)
    return salida


COLOR_ROL = {CAMARA: (200, 120, 30), GOTA: (60, 160, 40), FLUJO: (40, 40, 210), None: (130, 130, 130)}


def dibujar_detecciones(cuadro: np.ndarray, dets: list) -> np.ndarray:
    for d in dets:
        x1, y1, x2, y2 = d.caja
        color = COLOR_ROL.get(d.rol, COLOR_ROL[None])
        cv2.rectangle(cuadro, (x1, y1), (x2, y2), color, 2)
        texto = (f"#{d.id} " if d.id is not None else "") + f"{sin_acentos(d.nombre)} {d.confianza:.2f}"
        (w, h), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ya = max(y1, h + 6)
        cv2.rectangle(cuadro, (x1, ya - h - 6), (x1 + w + 6, ya), color, -1)
        cv2.putText(cuadro, texto, (x1 + 3, ya - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return cuadro


# ------------------------------------------------------------------ línea de conteo
# Una línea horizontal; su altura es una fracción de la imagen (0 = arriba, 1 = abajo).
# Una gota se cuenta cuando su centro pasa de arriba a abajo de la línea.
COLOR_LINEA = (255, 0, 255)  # magenta (BGR)


class ContadorLinea:
    """Cuenta una gota cuando su recuadro toca la línea de conteo.

    Una gota cae en pocos cuadros y el tracker tarda un cuadro en darle id, así que no se
    espera a que el centro cruce: basta con que el recuadro toque la línea (o que, entre
    dos cuadros, la haya saltado por completo). Para no contar dos veces la misma gota:
    - un id ya contado no se vuelve a contar;
    - un toque poco después del último conteo es la misma gota (sin id todavía, o con
      un id nuevo porque el tracker la perdió un momento)."""

    OLVIDAR = 2.0         # s sin ver un id para olvidarlo
    VENTANA_MINIMA = 0.2  # s tras un conteo en que otro toque se toma como la misma gota

    def __init__(self):
        self._previo: dict = {}   # id -> (borde inferior y, hora)
        self._contados: set = set()
        self._ultimo_conteo: Optional[float] = None
        self._ultima_hora: Optional[float] = None
        self._periodo: Optional[float] = None  # tiempo medio entre cuadros
        self.ultimo_cruce: Optional[tuple] = None  # (id, hora) para resaltarlo en el video

    def reiniciar(self) -> None:
        self._previo.clear()
        self._contados.clear()

    def _ventana(self) -> float:
        # Con pocas imágenes por segundo la misma gota puede tocar la línea en cuadros más separados.
        return max(self.VENTANA_MINIMA, 1.5 * (self._periodo or 0.0))

    def actualizar(self, dets: list, linea: Optional[float], alto: int, t: float) -> int:
        """Devuelve cuántas gotas nuevas tocaron la línea en este cuadro."""
        if self._ultima_hora is not None and 0 < t - self._ultima_hora < 2:
            dt = t - self._ultima_hora
            self._periodo = dt if self._periodo is None else 0.9 * self._periodo + 0.1 * dt
        self._ultima_hora = t
        if linea is None:
            return 0
        y = linea * alto
        cuenta = 0
        for d in dets:
            if d.rol != GOTA:
                continue
            arriba, abajo = d.caja[1], d.caja[3]
            previo = self._previo.get(d.id) if d.id is not None else None
            toca = arriba <= y <= abajo
            salto = previo is not None and previo[0] < y < arriba  # la saltó entre dos cuadros
            if d.id is not None:
                self._previo[d.id] = (abajo, t)
            if not (toca or salto) or (d.id is not None and d.id in self._contados):
                continue
            if d.id is not None:
                self._contados.add(d.id)
            if self._ultimo_conteo is not None and t - self._ultimo_conteo < self._ventana():
                continue  # la misma gota que se acaba de contar
            self._ultimo_conteo = t
            self.ultimo_cruce = (d.id, t)
            cuenta += 1
        for i in [i for i, (_, h) in self._previo.items() if t - h > self.OLVIDAR]:
            del self._previo[i]
            self._contados.discard(i)
        return cuenta


def dibujar_linea(cuadro: np.ndarray, linea: Optional[float], roi=None, resaltar: bool = False) -> np.ndarray:
    """Dibuja la línea de conteo (dentro de la zona, si hay zona)."""
    if linea is None:
        return cuadro
    alto, ancho = cuadro.shape[:2]
    caja = caja_roi(roi, ancho, alto)
    x1, x2 = (caja[0], caja[2] - 1) if caja else (0, ancho - 1)
    y = int(round(linea * (alto - 1)))
    grosor = max(2, round(ancho / 400)) * (2 if resaltar else 1)
    cv2.line(cuadro, (x1, y), (x2, y), (255, 255, 255) if resaltar else COLOR_LINEA, grosor, cv2.LINE_AA)
    cv2.putText(cuadro, "conteo", (x1 + 4, max(14, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_LINEA, 1, cv2.LINE_AA)
    return cuadro
