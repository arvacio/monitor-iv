"""Envía las alertas al celular con ntfy (https://ntfy.sh)."""

from __future__ import annotations

import queue
import threading
import time
from typing import Optional

import requests

PRIORIDAD = {"urgente": 5, "aviso": 4, "info": 3}
ETIQUETAS = {"urgente": ["rotating_light"], "aviso": ["warning"], "info": ["information_source"]}


class Notificador:
    def __init__(self, config, url_app: Optional[str] = None):
        self.config = config
        self.url_app = url_app  # al tocar la notificación se abre el monitor
        self.ultimo: Optional[dict] = None
        self._cola: queue.Queue = queue.Queue(maxsize=100)
        threading.Thread(target=self._bucle, daemon=True, name="ntfy").start()

    def enviar(self, titulo: str, mensaje: str, nivel: str, repetida: bool = False) -> None:
        """Encola un aviso; se envía en segundo plano para no frenar la detección."""
        if not self.config["ntfy_activo"]:
            return
        try:
            self._cola.put_nowait((titulo, mensaje, nivel, repetida))
        except queue.Full:
            pass

    def enviar_ahora(self, titulo: str, mensaje: str, nivel: str = "info") -> tuple:
        return self._publicar(titulo, mensaje, nivel, False)

    def _bucle(self) -> None:
        while True:
            self._publicar(*self._cola.get())

    def _publicar(self, titulo: str, mensaje: str, nivel: str, repetida: bool) -> tuple:
        servidor = str(self.config["ntfy_servidor"]).rstrip("/")
        cuerpo = {
            "topic": self.config["ntfy_tema"],
            "title": ("Sigue: " if repetida else "") + titulo,
            "message": mensaje,
            "priority": PRIORIDAD.get(nivel, 3),
            "tags": ETIQUETAS.get(nivel, []),
        }
        if self.url_app:
            cuerpo["click"] = self.url_app
        try:
            # Se publica en JSON para que los acentos lleguen bien.
            r = requests.post(servidor, json=cuerpo, timeout=8)
            ok = r.ok
            detalle = "Enviada." if ok else f"El servidor de ntfy respondió {r.status_code}."
        except requests.RequestException:
            ok, detalle = False, f"No se pudo conectar con {servidor}."
        self.ultimo = {"hora": time.time(), "ok": ok, "detalle": detalle, "titulo": cuerpo["title"]}
        return ok, detalle
