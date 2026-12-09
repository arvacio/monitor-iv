"""Monitor IV: servidor web del monitor de goteo.

Uso:
    python app.py                # abre http://localhost:8000
    python app.py --puerto 8080

Desde el celular (en la misma red Wi-Fi) se abre la dirección que se imprime al arrancar.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import os
import re
import socket
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

try:  # usa los certificados de Windows (necesario con antivirus o redes que inspeccionan HTTPS)
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

import segno
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from monitor.config import RAIZ, VIDEOS, Config, ruta_modelo
from monitor.fuentes import Simulador, info_video, sin_acentos
from monitor.servicio import Servicio

PUERTO = 8000


def ip_local() -> str:
    """IP de esta computadora en la red local (no envía nada por la red)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def url_app() -> str:
    return f"http://{ip_local()}:{PUERTO}"


config = Config.cargar()
servicio = Servicio(config, url_app())


@asynccontextmanager
async def ciclo(_app: FastAPI):
    servicio.iniciar()
    yield
    servicio.detener()


class EstaticosSinCache(StaticFiles):
    """El navegador revisa cada vez si cambió el CSS o el JavaScript (con ETag: si no cambió,
    no lo vuelve a descargar). Sin esto, tras actualizar la app el celular puede seguir
    mostrando la versión anterior."""

    async def get_response(self, path, scope):
        respuesta = await super().get_response(path, scope)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


app = FastAPI(title="Monitor IV", lifespan=ciclo)
app.mount("/static", EstaticosSinCache(directory=RAIZ / "static"), name="static")


@app.get("/", include_in_schema=False)
def inicio():
    """La página, con una huella en la dirección del CSS y del JavaScript que cambia cuando se
    editan. Así el navegador nunca mezcla la página nueva con estilos guardados de antes."""
    carpeta = RAIZ / "static"
    html = (carpeta / "index.html").read_text(encoding="utf-8")
    for nombre in ("estilos.css", "app.js"):
        huella = hashlib.md5((carpeta / nombre).read_bytes()).hexdigest()[:10]
        html = html.replace(f'"/static/{nombre}"', f'"/static/{nombre}?v={huella}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------ estado
@app.get("/api/estado")
def estado():
    return servicio.estado()


# ------------------------------------------------------------------ configuración
class CambiosConfig(BaseModel):
    fuente: Optional[str] = Field(None, max_length=300)
    modelo: Optional[str] = Field(None, max_length=300)
    confianza: Optional[float] = Field(None, ge=0.05, le=0.95)
    dispositivo: Optional[Literal["gpu", "cpu"]] = None
    tamano_imagen: Optional[int] = Field(None, ge=160, le=1920)
    intervalo_objetivo: Optional[float] = Field(None, ge=0, le=600)  # 0 = quitar objetivo
    tolerancia: Optional[float] = Field(None, ge=0.05, le=0.6)
    escenario_simulador: Optional[str] = None
    repetir_video: Optional[bool] = None
    ntfy_activo: Optional[bool] = None
    ntfy_servidor: Optional[str] = Field(None, pattern=r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?/?$")
    ntfy_tema: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{6,64}$")
    hueco_gota: Optional[float] = Field(None, ge=0.03, le=2)
    persistencia_flujo: Optional[float] = Field(None, ge=0.2, le=30)
    ausencia_camara: Optional[float] = Field(None, ge=0.5, le=60)
    repetir_alerta: Optional[float] = Field(None, ge=10, le=3600)
    roi: Optional[list[float]] = Field(None, max_length=4)  # zona [x1, y1, x2, y2]; [] = toda la imagen
    linea_conteo: Optional[float] = Field(None, ge=0, lt=1)  # altura de la línea; 0 = quitarla


def datos_config() -> dict:
    d = config.todo()
    servidor = str(d["ntfy_servidor"]).rstrip("/")
    return {**d, "url_app": url_app(), "url_ntfy": f"{servidor}/{d['ntfy_tema']}",
            "escenarios": Simulador.ESCENARIOS}


@app.get("/api/config")
def leer_config():
    return datos_config()


@app.post("/api/config")
def cambiar_config(c: CambiosConfig):
    cambios = c.model_dump(exclude_none=True)

    if "intervalo_objetivo" in cambios:
        v = cambios["intervalo_objetivo"]
        if 0 < v < 0.3:
            raise HTTPException(422, "El intervalo entre gotas debe ser de al menos 0.3 s (200 gotas/min).")
        cambios["intervalo_objetivo"] = v or None

    if "fuente" in cambios:
        f = cambios["fuente"].strip()
        if f.startswith("video:"):
            if not video_existe(f[6:]):
                raise HTTPException(422, "Ese video no existe. Súbelo primero.")
        elif not (f == "simulador" or f.isdigit() or re.match(r"^(https?|rtsp)://\S+$", f)):
            raise HTTPException(422, "La fuente debe ser «simulador», el número de una webcam, una URL o un video.")
        cambios["fuente"] = f

    if "modelo" in cambios:
        # Solo modelos dentro de la carpeta de la app: un .pt puede ejecutar código al cargarse.
        ruta = ruta_modelo(cambios["modelo"].strip()).resolve()
        if ruta.suffix != ".pt" or RAIZ not in ruta.parents:
            raise HTTPException(422, "El modelo debe ser un archivo .pt dentro de la carpeta de la app.")
        if not ruta.is_file():
            raise HTTPException(422, f"No existe el archivo {ruta.relative_to(RAIZ)}.")
        cambios["modelo"] = ruta.relative_to(RAIZ).as_posix()

    if "escenario_simulador" in cambios and cambios["escenario_simulador"] not in Simulador.ESCENARIOS:
        raise HTTPException(422, "Escenario desconocido.")

    if "roi" in cambios:
        r = cambios["roi"]
        if not r:
            cambios["roi"] = None  # lista vacía: analizar toda la imagen
        elif (len(r) == 4 and 0 <= r[0] < r[2] <= 1 and 0 <= r[1] < r[3] <= 1
              and r[2] - r[0] >= 0.05 and r[3] - r[1] >= 0.05):
            cambios["roi"] = [round(v, 4) for v in r]
        else:
            raise HTTPException(422, "La zona debe ser [x1, y1, x2, y2] con valores de 0 a 1, x1 menor que x2, "
                                     "y1 menor que y2, y medir al menos 5 % de ancho y de alto.")

    if "linea_conteo" in cambios:
        cambios["linea_conteo"] = round(cambios["linea_conteo"], 4) or None

    servicio.aplicar(cambios)
    return datos_config()


# ------------------------------------------------------------------ controles
@app.post("/api/control/{accion}")
def control(accion: Literal["pausar", "reanudar", "reiniciar"]):
    if accion == "pausar":
        servicio.monitor.pausar()
    elif accion == "reanudar":
        servicio.monitor.reanudar()
    else:
        servicio.monitor.reiniciar_conteo()
    return servicio.estado()


@app.post("/api/notificacion-prueba")
def notificacion_prueba():
    ok, detalle = servicio.notificador.enviar_ahora(
        "Prueba de Monitor IV", "Si ves esto, las alertas del monitor llegarán a este dispositivo.", "info")
    return {"ok": ok, "detalle": detalle}


# ------------------------------------------------------------------ historial
@app.get("/api/eventos")
def eventos():
    return list(reversed(servicio.monitor.lista_eventos()))


@app.get("/api/eventos.csv")
def eventos_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["fecha y hora", "evento", "nivel", "título", "detalle"])
    for e in servicio.monitor.lista_eventos():
        w.writerow([datetime.fromtimestamp(e["hora"]).strftime("%Y-%m-%d %H:%M:%S"),
                    e["evento"], e["nivel"], e["titulo"], e["mensaje"]])
    nombre = datetime.now().strftime("monitor-iv-eventos-%Y%m%d-%H%M.csv")
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


# ------------------------------------------------------------------ videos de prueba
EXTENSIONES_VIDEO = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
TAMANO_MAXIMO = 1024 ** 3  # 1 GB
_info_videos: dict = {}


def video_existe(nombre: str) -> bool:
    # Solo nombres simples dentro de videos/ (nada de rutas como ../otro.mp4).
    return bool(nombre) and Path(nombre).name == nombre and (VIDEOS / nombre).is_file()


def nombre_seguro(nombre: str) -> str:
    base, ext = os.path.splitext(Path(nombre).name)
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", sin_acentos(base)).strip("_")[:60] or "video"
    return base + ext.lower()


def destino_libre(nombre: str) -> Path:
    base, ext = os.path.splitext(nombre)
    destino, n = VIDEOS / nombre, 2
    while destino.exists():
        destino, n = VIDEOS / f"{base}-{n}{ext}", n + 1
    return destino


@app.get("/api/videos")
def listar_videos():
    if not VIDEOS.is_dir():
        return []
    lista = []
    archivos = [p for p in VIDEOS.iterdir()
                if p.is_file() and p.suffix.lower() in EXTENSIONES_VIDEO and ".parcial" not in p.name]
    for p in sorted(archivos, key=lambda p: p.stat().st_mtime, reverse=True):
        st = p.stat()
        clave = (p.name, st.st_mtime, st.st_size)
        if clave not in _info_videos:
            _info_videos[clave] = info_video(p) or {}
        lista.append({"nombre": p.name, "tamano": st.st_size, **_info_videos[clave]})
    return lista


@app.post("/api/videos")
async def subir_video(request: Request, nombre: str = Query(..., max_length=200)):
    """Recibe el archivo tal cual en el cuerpo de la petición (sin formulario)."""
    seguro = nombre_seguro(nombre)
    if os.path.splitext(seguro)[1] not in EXTENSIONES_VIDEO:
        raise HTTPException(422, "Formato no admitido. Usa MP4, MOV, AVI, MKV o WEBM.")
    largo = request.headers.get("content-length")
    if largo and largo.isdigit() and int(largo) > TAMANO_MAXIMO:
        raise HTTPException(413, "El video pesa más de 1 GB. Recórtalo o grábalo en menor resolución.")

    VIDEOS.mkdir(parents=True, exist_ok=True)
    destino = destino_libre(seguro)
    temporal = destino.with_name(destino.stem + ".parcial" + destino.suffix)
    total = 0
    try:
        with open(temporal, "wb") as f:
            async for trozo in request.stream():
                total += len(trozo)
                if total > TAMANO_MAXIMO:
                    raise HTTPException(413, "El video pesa más de 1 GB.")
                f.write(trozo)
        if total == 0:
            raise HTTPException(422, "El archivo está vacío.")
        info = await run_in_threadpool(info_video, temporal)
        if info is None:
            raise HTTPException(422, "No se pudo leer este video. Si es de iPhone, grábalo con "
                                     "Ajustes → Cámara → Formatos → «Más compatible» y vuelve a subirlo.")
        os.replace(temporal, destino)
    finally:
        temporal.unlink(missing_ok=True)
    return {"nombre": destino.name, "tamano": total, **info}


@app.delete("/api/videos/{nombre}")
def borrar_video(nombre: str):
    if not video_existe(nombre):
        raise HTTPException(404, "Ese video no existe.")
    if config["fuente"] == f"video:{nombre}":
        raise HTTPException(409, "Este video se está usando. Cambia la fuente antes de borrarlo.")
    (VIDEOS / nombre).unlink()
    return {"ok": True}


# ------------------------------------------------------------------ video y QR
@app.get("/video", include_in_schema=False)
async def video(request: Request):
    async def cuadros():
        visto = -1
        while not await request.is_disconnected():
            jpeg, n = servicio.ultimo_jpeg()
            if jpeg is not None and n != visto:
                visto = n
                yield (b"--cuadro\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            await asyncio.sleep(0.04)

    return StreamingResponse(cuadros(), media_type="multipart/x-mixed-replace; boundary=cuadro",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/qr/{que}.svg", include_in_schema=False)
def qr(que: Literal["app", "ntfy"]):
    texto = url_app() if que == "app" else datos_config()["url_ntfy"]
    buf = io.BytesIO()
    segno.make(texto, error="m").save(buf, kind="svg", scale=5, border=2, dark="#1b1f24", light="#ffffff")
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ arranque
def main() -> None:
    global PUERTO
    p = argparse.ArgumentParser(description="Monitor IV: monitor de goteo con YOLO.")
    p.add_argument("--puerto", type=int, default=PUERTO)
    p.add_argument("--host", default="0.0.0.0", help="0.0.0.0 para abrirlo desde el celular")
    args = p.parse_args()
    PUERTO = args.puerto
    servicio.notificador.url_app = url_app()

    print("\n  Monitor IV")
    print(f"  En esta computadora:  http://localhost:{PUERTO}")
    print(f"  Desde el celular:     {url_app()}   (misma red Wi-Fi)")
    print("  Para detenerlo: Ctrl+C\n")
    uvicorn.run(app, host=args.host, port=PUERTO, log_level="warning")


if __name__ == "__main__":
    main()
