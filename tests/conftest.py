"""Las pruebas usan una configuración y una carpeta de videos temporales.

Se fija aquí, antes de que cualquier prueba importe la app, para no tocar el
config.json ni la carpeta videos/ reales.
"""

import os
import tempfile

_carpeta = tempfile.mkdtemp(prefix="monitor-iv-pruebas-")
os.environ["MONITOR_IV_CONFIG"] = os.path.join(_carpeta, "config.json")
os.environ["MONITOR_IV_VIDEOS"] = os.path.join(_carpeta, "videos")
