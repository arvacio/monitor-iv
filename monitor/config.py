"""Configuración de la app. Se guarda en config.json, junto a app.py."""

from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = Path(os.environ.get("MONITOR_IV_CONFIG", RAIZ / "config.json"))
VIDEOS = Path(os.environ.get("MONITOR_IV_VIDEOS", RAIZ / "videos"))  # videos de prueba subidos

PREDETERMINADA = {
    # "simulador", el número de una webcam ("0"), una URL (p. ej. http://IP-del-celular:8080/video)
    # o "video:nombre.mp4" para un video de prueba de la carpeta videos/
    "fuente": "simulador",
    "modelo": "modelos/best.pt",
    "confianza": 0.25,
    "dispositivo": "gpu",        # "gpu" (si no hay, usa el CPU) o "cpu"
    "tamano_imagen": 640,
    "intervalo_objetivo": None,  # segundos entre gotas; None = sin objetivo
    "tolerancia": 0.20,
    "escenario_simulador": "normal",
    "repetir_video": True,
    "ntfy_activo": True,
    "ntfy_servidor": "https://ntfy.sh",
    "ntfy_tema": "",             # se genera al primer arranque
    # Avanzados (ver Parametros en logica.py)
    "hueco_gota": 0.15,
    "persistencia_flujo": 2.0,
    "ausencia_camara": 3.0,
    "repetir_alerta": 60.0,
    # Zona de análisis (ROI): [x1, y1, x2, y2] en fracciones de la imagen; None = toda la imagen
    "roi": None,
    # Línea de conteo: altura (0 = arriba, 1 = abajo) donde se cuenta la gota; None = sin línea
    "linea_conteo": None,
}

# Claves que también son parámetros de la lógica de alertas.
PARAMETROS_LOGICA = ("intervalo_objetivo", "tolerancia", "hueco_gota",
                     "persistencia_flujo", "ausencia_camara", "repetir_alerta")
# Claves que obligan a reabrir la cámara o recargar el modelo.
REINICIAN_FUENTE = ("fuente", "modelo", "dispositivo")


class Config:
    def __init__(self, datos: dict):
        self._datos = datos
        self._lock = threading.Lock()

    @classmethod
    def cargar(cls) -> "Config":
        datos = dict(PREDETERMINADA)
        if ARCHIVO.exists():
            try:
                guardados = json.loads(ARCHIVO.read_text(encoding="utf-8"))
                datos.update({k: v for k, v in guardados.items() if k in PREDETERMINADA})
            except (OSError, ValueError):
                pass  # archivo dañado: se usan los valores predeterminados
        if datos["dispositivo"] != "cpu":
            datos["dispositivo"] = "gpu"  # versiones anteriores guardaban "", "0" o "1"
        roi = datos["roi"]
        if not (isinstance(roi, list) and len(roi) == 4 and all(isinstance(v, (int, float)) for v in roi)):
            datos["roi"] = None  # editada a mano con un formato que no sirve: toda la imagen
        linea = datos["linea_conteo"]
        if not (isinstance(linea, (int, float)) and 0 < linea < 1):
            datos["linea_conteo"] = None
        cfg = cls(datos)
        if not datos["ntfy_tema"]:
            # Un nombre difícil de adivinar: en ntfy.sh, quien conoce el tema puede leer los avisos.
            datos["ntfy_tema"] = "monitor-iv-" + secrets.token_hex(6)
            cfg.guardar()
        return cfg

    def __getitem__(self, clave: str):
        with self._lock:
            return self._datos[clave]

    def todo(self) -> dict:
        with self._lock:
            return dict(self._datos)

    def actualizar(self, cambios: dict) -> set:
        """Aplica los cambios, los guarda y devuelve las claves que cambiaron."""
        with self._lock:
            cambiadas = {k for k, v in cambios.items() if self._datos.get(k) != v}
            self._datos.update(cambios)
        if cambiadas:
            self.guardar()
        return cambiadas

    def guardar(self) -> None:
        with self._lock:
            texto = json.dumps(self._datos, ensure_ascii=False, indent=2)
        temporal = ARCHIVO.with_suffix(".tmp")
        temporal.write_text(texto, encoding="utf-8")
        os.replace(temporal, ARCHIVO)


def ruta_modelo(texto: str) -> Path:
    ruta = Path(texto)
    return ruta if ruta.is_absolute() else (RAIZ / ruta)
