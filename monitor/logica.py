"""Lógica del monitor de goteo.

Recibe, cuadro por cuadro, qué clases vio el modelo y a qué hora. Con eso
cuenta las gotas, calcula el ritmo y decide qué alertas están activas.
No sabe nada de cámaras ni de YOLO, así que se prueba con tiempos simulados
(ver tests/test_logica.py).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, fields
from statistics import fmean
from typing import Callable, Optional

# Roles que entiende la lógica. fuentes.py traduce los nombres de clase del
# modelo ("camara de goteo", "gota", "flujo continuo") a estos roles.
CAMARA = "camara"
GOTA = "gota"
FLUJO = "flujo"
ROLES = (CAMARA, GOTA, FLUJO)

URGENTE = "urgente"
AVISO = "aviso"
INFO = "info"

TIPOS = {
    "flujo_continuo": (URGENTE, "Flujo continuo"),
    "goteo_detenido": (URGENTE, "Goteo detenido"),
    "ritmo_rapido": (AVISO, "Goteo demasiado rápido"),
    "ritmo_lento": (AVISO, "Goteo demasiado lento"),
    "camara_no_visible": (AVISO, "Cámara de goteo no visible"),
    "sin_video": (AVISO, "Sin video"),
}


@dataclass
class Parametros:
    intervalo_objetivo: Optional[float] = None  # segundos entre gotas; None = sin objetivo
    tolerancia: float = 0.20          # desviación aceptada del ritmo objetivo (±20 %)
    intervalos_promedio: int = 5      # cuántos intervalos recientes se promedian
    intervalos_minimos: int = 3       # intervalos medidos antes de juzgar el ritmo
    hueco_gota: float = 0.15          # s sin ver la gota para que la siguiente cuente como nueva
    separacion_minima: float = 0.25   # s mínimos entre dos gotas contadas
    factor_detenido: float = 2.0      # "detenido" si pasan factor × objetivo sin gotas...
    margen_detenido: float = 3.0      # ...y al menos objetivo + margen segundos
    persistencia_flujo: float = 2.0   # s seguidos viendo flujo continuo antes de alertar
    hueco_flujo: float = 0.5          # s sin verlo que no rompen la racha
    ausencia_camara: float = 3.0      # s sin ver la cámara de goteo antes de alertar
    ausencia_video: float = 3.0       # s sin recibir imágenes antes de alertar
    gracia_inicio: float = 20.0       # s de espera mientras arrancan la cámara y el modelo
    espera_resolver: float = 4.0      # s que una alerta debe estar resuelta antes de quitarla
    repetir_alerta: float = 60.0      # s entre avisos repetidos de una alerta que sigue activa


def formato_ritmo(gotas_min: float) -> str:
    return f"{gotas_min:.1f}" if gotas_min < 10 else f"{gotas_min:.0f}"


def mensaje_alerta(tipo: str, d: dict) -> str:
    if tipo == "flujo_continuo":
        return f"Se ve flujo continuo desde hace {d['seg']:.0f} s: el suero pasa en chorro, sin goteo."
    if tipo == "goteo_detenido":
        return (f"No cae ninguna gota desde hace {d['seg']:.0f} s "
                f"(se espera una cada {d['objetivo']:.1f} s).")
    if tipo in ("ritmo_rapido", "ritmo_lento"):
        return (f"{formato_ritmo(d['actual'])} gotas/min; "
                f"el objetivo es {formato_ritmo(d['objetivo'])} gotas/min.")
    if tipo == "camara_no_visible":
        return (f"El modelo no ve la cámara de goteo desde hace {d['seg']:.0f} s. "
                "Revisa que la cámara apunte al gotero.")
    if tipo == "sin_video":
        return f"No llegan imágenes de la cámara desde hace {d['seg']:.0f} s."
    return ""


Notificar = Callable[[str, str, str, bool], None]  # (titulo, mensaje, nivel, repetida)


class MonitorGoteo:
    def __init__(self, parametros: Optional[Parametros] = None,
                 notificar: Optional[Notificar] = None,
                 reloj: Callable[[], float] = time.time):
        self.p = parametros or Parametros()
        self._notificar = notificar
        self._reloj = reloj
        self._lock = threading.RLock()
        self.pausado = False
        self.eventos: deque = deque(maxlen=500)
        self.serie: deque = deque(maxlen=120)  # una muestra cada 5 s: 10 minutos
        self.alertas: dict = {}
        self.intervalos: deque = deque(maxlen=self.p.intervalos_promedio)
        t = self._reloj()
        self._reset_conteo(t)
        self._reset_fuente(t)

    # ------------------------------------------------------------ estado interno
    def _reset_conteo(self, t: float) -> None:
        self.total_gotas = 0
        self.ultima_gota: Optional[float] = None
        self._base = t  # desde cuándo se mide el tiempo sin gotas si no hay gota previa
        self.intervalos.clear()
        self.serie.clear()
        self._ultima_muestra = 0.0
        self._en_flujo = False

    def _reset_fuente(self, t: float) -> None:
        self._inicio_fuente = t
        self._ultimo_cuadro: Optional[float] = None
        self._periodo: Optional[float] = None  # tiempo medio entre cuadros
        self._visto = {r: None for r in ROLES}  # última hora en que se vio cada rol
        self._flujo_desde: Optional[float] = None
        self._rearmar = True
        self.detecciones = {r: False for r in ROLES}

    def _cortar_cadena(self, t: float) -> None:
        """El próximo intervalo no debe abarcar un periodo en que no se podía ver."""
        self.ultima_gota = None
        self._base = t

    def _rearme(self, t: float) -> None:
        # Primer cuadro tras arrancar, perder el video o reanudar: se da un margen
        # para volver a ver la cámara de goteo y no se mide el hueco como intervalo.
        self._visto[CAMARA] = t
        self._visto[FLUJO] = None
        self._flujo_desde = None
        self._cortar_cadena(t)
        self._rearmar = False

    def _hueco_gota(self) -> float:
        # Con pocos FPS, dos cuadros seguidos con la misma gota quedan más
        # separados; el hueco mínimo se ajusta para no contarla dos veces.
        return max(self.p.hueco_gota, 1.8 * (self._periodo or 0.0))

    def _limite_detenido(self, objetivo: float) -> float:
        return max(objetivo * self.p.factor_detenido, objetivo + self.p.margen_detenido)

    def _contar_gota(self, t: float) -> None:
        if self.ultima_gota is not None:
            dt = t - self.ultima_gota
            if dt < self.p.separacion_minima:
                return
            obj = self.p.intervalo_objetivo
            if obj and dt > self._limite_detenido(obj):
                # El goteo se había detenido: el ritmo de antes ya no sirve.
                self.intervalos.clear()
            else:
                self.intervalos.append(dt)
        self.ultima_gota = t
        self.total_gotas += 1

    def _evento(self, t: float, tipo: str, evento: str, nivel: str, titulo: str, mensaje: str) -> None:
        self.eventos.append({"hora": t, "tipo": tipo, "evento": evento, "nivel": nivel,
                             "titulo": titulo, "mensaje": mensaje})

    # ------------------------------------------------------------ reglas
    def _flujo_sostenido(self, t: float) -> bool:
        # Una detección suelta no basta: es la clase con más falsos positivos del modelo.
        visto = self._visto[FLUJO]
        return (self._flujo_desde is not None and visto is not None
                and t - visto <= self.p.hueco_flujo
                and visto - self._flujo_desde >= self.p.persistencia_flujo)

    def _condiciones(self, t: float, flujo: bool) -> dict:
        p = self.p
        c: dict = {}
        if self.pausado:
            return c

        # 1) ¿Llegan imágenes?
        if self._ultimo_cuadro is None:
            espera = t - self._inicio_fuente
            if espera > p.gracia_inicio:
                c["sin_video"] = {"seg": espera}
            return c
        sin_imagen = t - self._ultimo_cuadro
        if sin_imagen > p.ausencia_video:
            c["sin_video"] = {"seg": sin_imagen}
            return c
        if sin_imagen > max(1.0, 3 * (self._periodo or 0.0)):
            return c  # las imágenes se retrasan: no se puede juzgar el goteo

        # Las ausencias se miden hasta la última imagen recibida: lo que pasó
        # después no se vio, así que no se puede afirmar que no hubo gotas.
        observado = self._ultimo_cuadro

        # 2) ¿Se ve la cámara de goteo? Si no, nada de lo demás es confiable.
        visto = self._visto[CAMARA]
        if visto is None or observado - visto > p.ausencia_camara:
            c["camara_no_visible"] = {"seg": t - (visto if visto is not None else self._inicio_fuente)}
            return c

        # 3) Flujo continuo sostenido.
        if flujo:
            c["flujo_continuo"] = {"seg": t - self._flujo_desde}
            return c

        # 4) Ritmo: solo si hay un objetivo.
        obj = p.intervalo_objetivo
        if not obj:
            return c
        sin_gotas = observado - (self.ultima_gota if self.ultima_gota is not None else self._base)
        if sin_gotas > self._limite_detenido(obj):
            c["goteo_detenido"] = {"seg": sin_gotas, "objetivo": obj}
            return c
        if len(self.intervalos) >= p.intervalos_minimos:
            actual = 60.0 / fmean(self.intervalos)
            objetivo = 60.0 / obj
            if actual > objetivo * (1 + p.tolerancia):
                c["ritmo_rapido"] = {"actual": actual, "objetivo": objetivo}
            elif actual < objetivo * (1 - p.tolerancia):
                c["ritmo_lento"] = {"actual": actual, "objetivo": objetivo}
        return c

    def _evaluar(self, t: float) -> list:
        flujo = not self.pausado and self._flujo_sostenido(t)
        if flujo:
            self._en_flujo = True
        elif self._en_flujo:
            # Terminó un chorro: el tiempo que duró no cuenta como "sin gotas"
            # y lo contado en medio no sirve para el ritmo.
            self._en_flujo = False
            self.intervalos.clear()
            self._cortar_cadena(t)
        cond = self._condiciones(t, flujo)

        avisos = []
        for tipo, datos in cond.items():
            nivel, titulo = TIPOS[tipo]
            a = self.alertas.get(tipo)
            if a is None:
                a = {"tipo": tipo, "nivel": nivel, "titulo": titulo, "desde": t,
                     "ultimo_aviso": t, "resuelta_desde": None, "datos": datos}
                self.alertas[tipo] = a
                mensaje = mensaje_alerta(tipo, datos)
                self._evento(t, tipo, "activada", nivel, titulo, mensaje)
                avisos.append((titulo, mensaje, nivel, False))
            else:
                a["datos"] = datos
                a["resuelta_desde"] = None
                if t - a["ultimo_aviso"] >= self.p.repetir_alerta:
                    a["ultimo_aviso"] = t
                    avisos.append((titulo, mensaje_alerta(tipo, datos), nivel, True))

        # Sin video o sin ver la cámara de goteo no se puede comprobar el resto:
        # esas alertas quedan como estaban en vez de darse por resueltas.
        a_ciegas = "sin_video" in cond or "camara_no_visible" in cond
        for tipo, a in list(self.alertas.items()):
            if tipo in cond:
                continue
            if a_ciegas and tipo not in ("sin_video", "camara_no_visible"):
                a["resuelta_desde"] = None
                continue
            if a["resuelta_desde"] is None:
                a["resuelta_desde"] = t
            elif t - a["resuelta_desde"] >= self.p.espera_resolver:
                del self.alertas[tipo]
                self._evento(t, tipo, "resuelta", INFO, a["titulo"], "La situación volvió a la normalidad.")
        return avisos

    def _enviar(self, avisos: list) -> None:
        if not self._notificar:
            return
        for titulo, mensaje, nivel, repetida in avisos:
            try:
                self._notificar(titulo, mensaje, nivel, repetida)
            except Exception:  # una notificación fallida no debe detener el monitor
                pass

    # ------------------------------------------------------------ API pública
    def procesar_cuadro(self, presentes, t: Optional[float] = None, cruces: Optional[int] = None) -> None:
        """presentes: roles (CAMARA, GOTA, FLUJO) detectados en este cuadro.

        cruces: gotas que cruzaron la línea de conteo en este cuadro (con tracking). Si es None
        (no hay línea marcada) se cuenta como antes: una gota nueva cada vez que reaparece."""
        t = self._reloj() if t is None else t
        presentes = set(presentes)
        with self._lock:
            if self._ultimo_cuadro is not None:
                dt = t - self._ultimo_cuadro
                if 0 < dt < 2:
                    self._periodo = dt if self._periodo is None else 0.9 * self._periodo + 0.1 * dt
                if dt > self.p.ausencia_video:
                    self._rearmar = True
            if self._rearmar:
                self._rearme(t)
            self._ultimo_cuadro = t
            self.detecciones = {r: (r in presentes) for r in ROLES}

            if CAMARA in presentes:
                visto = self._visto[CAMARA]
                if visto is not None and t - visto > self.p.ausencia_camara:
                    self._cortar_cadena(t)  # el tiempo sin verla no cuenta como intervalo
                self._visto[CAMARA] = t
            if FLUJO in presentes:
                visto = self._visto[FLUJO]
                if visto is None or t - visto > self.p.hueco_flujo:
                    self._flujo_desde = t
                self._visto[FLUJO] = t
            if cruces is not None:
                for _ in range(cruces):
                    self._contar_gota(t)
            elif GOTA in presentes:
                visto = self._visto[GOTA]
                if visto is None or t - visto > self._hueco_gota():
                    self._contar_gota(t)
            if GOTA in presentes:
                self._visto[GOTA] = t

            avisos = self._evaluar(t)
        self._enviar(avisos)

    def tick(self, t: Optional[float] = None) -> None:
        """Revisa los tiempos aunque no lleguen cuadros (p. ej., si se cae la cámara)."""
        t = self._reloj() if t is None else t
        with self._lock:
            if t - self._ultima_muestra >= 5.0:
                self._ultima_muestra = t
                self.serie.append((t, self._ritmo_actual()))
            avisos = self._evaluar(t)
        self._enviar(avisos)

    def _ritmo_actual(self) -> Optional[float]:
        if not self.intervalos:
            return None
        return 60.0 / fmean(self.intervalos)

    def pausar(self) -> None:
        with self._lock:
            if self.pausado:
                return
            t = self._reloj()
            self.pausado = True
            self.alertas.clear()
            self._evento(t, "pausa", "info", INFO, "Monitoreo en pausa", "Las alertas están desactivadas.")

    def reanudar(self) -> None:
        with self._lock:
            if not self.pausado:
                return
            t = self._reloj()
            self.pausado = False
            self._rearmar = True
            self._evento(t, "pausa", "info", INFO, "Monitoreo reanudado", "Las alertas vuelven a estar activas.")

    def reiniciar_conteo(self) -> None:
        with self._lock:
            t = self._reloj()
            self._reset_conteo(t)
            self.alertas.clear()
            self._evento(t, "reinicio", "info", INFO, "Conteo reiniciado", "Se borraron las gotas y el ritmo medidos.")

    def iniciar_fuente(self, descripcion: str = "") -> None:
        """Llamar al cambiar de cámara o de modelo."""
        with self._lock:
            t = self._reloj()
            self._reset_fuente(t)
            self._cortar_cadena(t)
            self.alertas.clear()
            if descripcion:
                self._evento(t, "fuente", "info", INFO, "Fuente de video", descripcion)

    def actualizar(self, **cambios) -> None:
        validos = {f.name for f in fields(Parametros)}
        with self._lock:
            t = self._reloj()
            for k, v in cambios.items():
                if k not in validos:
                    raise KeyError(k)
                setattr(self.p, k, v)
            if "intervalos_promedio" in cambios:
                self.intervalos = deque(self.intervalos, maxlen=self.p.intervalos_promedio)
            if "intervalo_objetivo" in cambios:
                obj = self.p.intervalo_objetivo
                if obj:
                    msg = f"{formato_ritmo(60 / obj)} gotas/min (una gota cada {obj:.2f} s)."
                else:
                    msg = "Sin objetivo: solo se vigilan el flujo continuo y la cámara."
                self._evento(t, "objetivo", "info", INFO, "Ritmo objetivo", msg)

    def estado(self, t: Optional[float] = None) -> dict:
        t = self._reloj() if t is None else t
        with self._lock:
            p = self.p
            obj = p.intervalo_objetivo
            alertas = sorted(self.alertas.values(), key=lambda a: (a["nivel"] != URGENTE, a["desde"]))
            if self.pausado:
                nivel, titulo, detalle = "pausa", "En pausa", "Las alertas están desactivadas."
            elif alertas:
                a = alertas[0]
                nivel, titulo, detalle = a["nivel"], a["titulo"], mensaje_alerta(a["tipo"], a["datos"])
            elif self._ultimo_cuadro is None:
                nivel, titulo, detalle = "espera", "Conectando…", "Esperando las primeras imágenes de la cámara."
            elif not obj:
                nivel, titulo, detalle = ("sin_objetivo", "Sin ritmo objetivo",
                                          "Indica en la pestaña Suero cada cuánto debe caer una gota.")
            elif len(self.intervalos) < p.intervalos_minimos:
                nivel, titulo, detalle = ("calibrando", "Midiendo el ritmo…",
                                          "Contando las primeras gotas antes de compararlas con el objetivo.")
            else:
                nivel, titulo, detalle = ("normal", "Goteo normal",
                                          f"Dentro de ±{p.tolerancia * 100:.0f} % del ritmo objetivo.")

            promedio = fmean(self.intervalos) if self.intervalos else None
            return {
                "hora": t,
                "nivel": nivel,
                "titulo": titulo,
                "detalle": detalle,
                "pausado": self.pausado,
                "ritmo": 60.0 / promedio if promedio and not self._en_flujo else None,
                "intervalo_promedio": promedio,
                "objetivo_intervalo": obj,
                "objetivo_ritmo": 60.0 / obj if obj else None,
                "tolerancia": p.tolerancia,
                "sin_gotas": (t - (self.ultima_gota if self.ultima_gota is not None else self._base))
                             if self._ultimo_cuadro is not None else None,
                "total_gotas": self.total_gotas,
                "intervalos_medidos": len(self.intervalos),
                "detecciones": dict(self.detecciones),
                "fps": (1.0 / self._periodo) if self._periodo else None,
                "alertas": [{"tipo": a["tipo"], "nivel": a["nivel"], "titulo": a["titulo"],
                             "mensaje": mensaje_alerta(a["tipo"], a["datos"]), "desde": a["desde"]}
                            for a in alertas],
                "serie": [[h, r] for h, r in self.serie],
            }

    def lista_eventos(self) -> list:
        with self._lock:
            return list(self.eventos)
