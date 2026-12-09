# Monitor IV: app web

Aplicación web para el proyecto [IV-automatic-monitor](https://github.com/AntonioDeJesusMunozMunoz/IV-automatic-monitor).
Usa el modelo YOLO del equipo para vigilar el goteo de un suero, comparar el ritmo con el
indicado y avisar al celular cuando algo va mal.

La laptop corre el modelo y sirve la página. Cualquier celular o computadora en la misma red
Wi-Fi la abre en el navegador y recibe las alertas con [ntfy](https://ntfy.sh).

> Prototipo académico: no es un dispositivo médico ni sustituye la vigilancia del personal de salud.

## Descargar y probar (paso a paso)

Necesitas **Python 3.10 o más reciente** ([python.org](https://www.python.org/downloads/); en
Windows marca «Add python.exe to PATH» al instalarlo) y, de preferencia,
[Git](https://git-scm.com/downloads). Los comandos son para PowerShell en Windows.

**1. Descarga el proyecto.** Copia la dirección del repositorio desde el botón verde **Code**
de GitHub y ejecuta (cambia la dirección por la que copiaste):

```powershell
git clone https://github.com/USUARIO/monitor-iv.git
cd monitor-iv
```

Sin Git: en el botón **Code** elige **Download ZIP**, descomprímelo y abre PowerShell dentro de
la carpeta.

**2. Crea un entorno e instala lo necesario** (solo la primera vez; descarga varios cientos de MB):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

- Si Windows no reconoce `python`, usa `py` en su lugar (`py -m venv .venv`).
- Si pip falla con `CERTIFICATE_VERIFY_FAILED` (pasa con algunos antivirus o redes escolares),
  agrega `--use-feature=truststore` al final del comando de pip.
- Si ya tienes el entorno del proyecto IV-automatic-monitor (con `ultralytics` y `torch` para la
  GPU), puedes usarlo: activa ese entorno y ejecuta solo `pip install -r requirements.txt`.

**3. Arranca la app:**

```powershell
.\.venv\Scripts\python.exe app.py
```

**4. Ábrela** en <http://localhost:8000>. Empieza en modo simulador, así que puedes probarla sin
cámara. Para cerrarla, pulsa `Ctrl + C` en PowerShell.

**Para recibir cambios nuevos**, dentro de la carpeta `monitor-iv`: `git pull` (y, si cambió
`requirements.txt`, repite el comando de pip del paso 2).

En Mac o Linux los pasos son iguales, pero el Python del entorno está en `.venv/bin/python`
(por ejemplo `.venv/bin/python app.py`).

Al abrirla por primera vez, la app crea su propio `config.json` con un tema de ntfy único para
esa computadora. Ese archivo no se sube a GitHub: cada quien tiene sus propias alertas.

## Uso

```powershell
.\.venv\Scripts\python.exe app.py
```

- En la laptop: <http://localhost:8000>
- Desde el celular: la dirección que se imprime al arrancar (por ejemplo `http://192.168.1.72:8000`).
  La primera vez, Windows puede preguntar si permite el acceso a la red: acéptalo para redes privadas.

La app arranca en modo **simulador**: dibuja un gotero de prueba y no necesita cámara ni modelo.
Para usar la cámara real, ve a **Ajustes → Cámara y modelo**:

- **Webcam de esta computadora:** número 0 normalmente.
- **Cámara del celular:** instala *DroidCam* (Android o iPhone), ábrela y escribe la dirección
  que muestra en la forma `http://IP-del-celular:4747/video`. Va con `http`, no `https`; el
  celular y la laptop deben estar en la misma red y la app DroidCam abierta. Si la red de la
  escuela bloquea la conexión entre aparatos, conecta ambos al hotspot del celular. (Con
  *IP Webcam* en Android la dirección es `http://IP-del-celular:8080/video`.)
- **Video de prueba:** un video grabado del goteo (ver abajo).
- **Modelo:** por defecto `modelos/best.pt`, que es `results/fotos_tecX3X2/best.pt` del
  repositorio (YOLO26n, clases *camara de goteo*, *flujo continuo* y *gota*).
- **Procesador:** *GPU* (predeterminado) usa la tarjeta gráfica NVIDIA, o la de una Mac, si la
  hay; si la computadora no tiene, usa el CPU sin dar error. *CPU* usa siempre el CPU.

## Pestañas

Cada sección tiene textos cortos, siempre visibles, que explican en palabras simples qué significa
cada dato y ajuste.

| Pestaña | Para qué sirve |
|---|---|
| **Monitor** | Estado con color, ritmo actual y objetivo, segundos desde la última gota, lo que ve el modelo, video en vivo y gráfica de los últimos 10 minutos. Botones para pausar alertas, reiniciar el conteo y activar un sonido de alarma en el navegador. |
| **Suero** | Ritmo objetivo en gotas/min, en segundos entre gotas o calculado con volumen, duración y tipo de gotero (`gotas/min = mL × gotas por mL ÷ minutos`). Tolerancia aceptada. |
| **Ajustes** | Cámara, modelo, confianza, alertas por ntfy (con código QR para suscribirse), código QR para abrir la app en el celular y ajustes avanzados. |
| **Historial** | Cada alerta activada y resuelta, con opción de descargar un CSV. |

## Alertas

| Alerta | Nivel | Cuándo |
|---|---|---|
| Flujo continuo | Urgente | El modelo ve *flujo continuo* durante 2 s seguidos. Una detección suelta no basta, porque es la clase con más falsos positivos. |
| Goteo detenido | Urgente | Pasa más del doble del intervalo esperado sin gotas (como mínimo, el intervalo más 3 s). |
| Ritmo demasiado rápido o lento | Aviso | El promedio de las últimas 5 gotas se sale de la tolerancia (±20 % por defecto). |
| Cámara de goteo no visible | Aviso | El modelo deja de ver la cámara de goteo durante 3 s. Mientras tanto no se juzga el ritmo. |
| Sin video | Aviso | La cámara deja de enviar imágenes durante 3 s. |

Una alerta activa se repite cada 60 s y se da por resuelta cuando la situación lleva 4 s normal.
Sin ritmo objetivo solo se vigilan el flujo continuo, la cámara y el video.

**Cómo se cuenta una gota:** cada vez que aparece la clase *gota* después de un hueco sin verla.
Con pocas imágenes por segundo el hueco mínimo se ajusta solo para no contar dos veces la misma gota.

## Notificaciones con ntfy

1. Instala la app **ntfy** en el celular.
2. Suscríbete al tema que aparece en **Ajustes** (es aleatorio, por ejemplo `monitor-iv-82048a0da593`).
   Puedes escanear el código QR.
3. Pulsa **Enviar notificación de prueba**.

En el servidor público `ntfy.sh`, cualquiera que conozca el tema puede leer los avisos.
No lo publiquen o usen un servidor ntfy propio (se cambia en *Cambiar servidor o tema*).

## Simulador para la presentación

En **Ajustes**, con la fuente *Simulador*, el menú **Escenario** cambia al instante:
goteo normal, lento, rápido, detenido, flujo continuo, cámara tapada y sin video.
Así se puede mostrar cada alerta aunque falle la cámara el día de la presentación.

## Video de prueba

Para probar el modelo con un goteo real sin tener la cámara conectada:

1. Graben el gotero con el celular, de frente a la cámara de goteo y con el celular quieto.
   Unos 30 s a 1 min basta.
2. En **Ajustes → Cámara y modelo**, elijan **Video de prueba** y pulsen **Subir video…**.
   Desde el celular se puede grabar en ese momento o elegirlo de la galería.
3. Pulsen **Aplicar** y vean el resultado en **Monitor**.

El video se analiza **a su velocidad real**, como si fuera la cámara en vivo: el ritmo en
gotas/min es el verdadero. Si la computadora no alcanza a analizar todas las imágenes, se salta
algunas en vez de ir más lento. También respeta los videos con cuadros a ritmo variable, que es
como graban muchos celulares.

- Formatos: MP4, MOV, M4V, AVI, MKV o WEBM, hasta 1 GB. Los de iPhone (HEVC) funcionan; si alguno
  no se puede leer, graben con *Ajustes → Cámara → Formatos → Más compatible*.
- **Repetir al terminar** (activado por defecto) lo reproduce en bucle. Si se desactiva, al
  terminar aparece la alerta *Sin video*: sirve para mostrarla en la presentación.
- Los videos se guardan en la carpeta `videos/` de la app. Se borran con el botón **Borrar**
  (no se puede borrar el que se está usando).

## Zona de análisis (ROI)

Sirve para que el modelo mire solo la cámara de goteo e ignore el fondo: reflejos, la bolsa, la
manguera o personas que pasan. Así no cuenta gotas falsas ni da alarmas de flujo continuo por
algo que está fuera de la cámara de goteo.

En **Monitor**, bajo el video, pulsa **Marcar zona** y arrastra un rectángulo alrededor de la
cámara de goteo con un poco de margen. Funciona con el mouse y con el dedo. La zona queda como un
recuadro amarillo y lo de afuera se ve oscuro. **Usar toda la imagen** la quita. Si mueves la
cámara, vuelve a marcarla: si la cámara de goteo queda fuera, saldrá el aviso *Cámara de goteo no
visible*.

Solo el pedazo dentro de la zona entra al modelo, así que la cámara de goteo se ve más grande.
Con los videos de prueba del equipo, recortar contó tantas gotas o más que tapar el fondo de negro,
y tapar hacía que el modelo dejara de reconocer la cámara de goteo. La zona no corrige los dobles
conteos ni las gotas que el modelo no ve dentro de la cámara de goteo.

También se puede cambiar con la API: `POST /api/config` con `{"roi": [x1, y1, x2, y2]}`, en
fracciones de la imagen (0 a 1, esquina superior izquierda y esquina inferior derecha). Con
`{"roi": []}` se vuelve a usar toda la imagen. La idea original es de Adrian Rios Ramos.

## API REST

Otra app (por ejemplo, una app móvil) puede leer los mismos datos:

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/estado` | Nivel, ritmo, objetivo, segundos sin gotas, detecciones y alertas activas |
| GET / POST | `/api/config` | Leer o cambiar la configuración (JSON parcial; incluye la zona `roi`) |
| POST | `/api/control/{pausar\|reanudar\|reiniciar}` | Controles del monitor |
| POST | `/api/notificacion-prueba` | Envía una notificación de prueba |
| GET | `/api/eventos`, `/api/eventos.csv` | Historial |
| GET | `/api/videos` | Videos de prueba subidos, con duración y tamaño |
| POST | `/api/videos?nombre=goteo.mp4` | Sube un video (el archivo va tal cual en el cuerpo de la petición) |
| DELETE | `/api/videos/{nombre}` | Borra un video que no se esté usando |
| GET | `/video` | Video en vivo (MJPEG) con las detecciones dibujadas |

La documentación interactiva está en <http://localhost:8000/docs>.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest
```

- `tests/test_logica.py`: las reglas de alertas con video simulado (ritmo normal, lento, rápido,
  detenido, chorro, cámara tapada, video cortado, pausa y repetición de avisos).
- `tests/test_api.py`: la app completa con el simulador y un servidor ntfy falso local (tarda unos 15 s),
  y que la página pida el CSS y el JavaScript con una huella para que el navegador no use copias viejas.
- `tests/test_video.py`: reproducción de videos a velocidad real (también de ritmo variable si hay
  `ffmpeg` instalado), repetición, fin del video y la API para subir y borrar.
- `tests/test_dispositivo.py`: elección del procesador (GPU si la hay, si no CPU).
- `tests/test_roi.py`: la zona de análisis (recorte, coordenadas, dibujo, validación y su efecto
  con el simulador).

Las pruebas usan una configuración y una carpeta de videos temporales: no tocan las suyas.

## Limitaciones conocidas

- **Velocidad:** en una laptop sin GPU el modelo analiza unas 6 imágenes por segundo, así que
  puede perder gotas que caen muy rápido. Con la GPU NVIDIA del equipo va mucho más rápido.
  El número aparece en la tarjeta *Gotas contadas*.
- **Qué se etiquetó como gota:** el conteo asume que el modelo deja de ver la gota entre una y otra.
  Si etiquetaron la gota colgando de la punta y el modelo la ve casi siempre, hay que probar con el
  gotero real y ajustar el *hueco mínimo entre dos gotas* en Ajustes avanzados.
- **Seguridad:** la app no pide contraseña. Cualquiera en la misma red puede verla y cambiar
  los ajustes, así que úsenla solo en una red de confianza.

## Estructura

```
app.py                 servidor web (FastAPI) y API
monitor/logica.py      conteo de gotas, ritmo y reglas de alertas (sin dependencias de visión)
monitor/fuentes.py     cámara, video de prueba, modelo YOLO y simulador
monitor/servicio.py    une cámara, modelo, lógica y notificaciones
monitor/notificador.py envío a ntfy
monitor/config.py      configuración guardada en config.json
static/                página web (HTML, CSS y JavaScript sin dependencias externas)
modelos/best.pt        modelo del equipo
videos/                videos de prueba subidos desde la app (no se suben a git)
tests/                 pruebas
```
