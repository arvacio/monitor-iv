"""Elección del procesador: GPU si hay, si no CPU (simulando cada caso)."""

import pytest
import torch

from monitor import fuentes
from monitor.fuentes import elegir_dispositivo


@pytest.fixture
def sin_gpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    monkeypatch.setattr(fuentes.shutil, "which", lambda nombre: None)


@pytest.fixture
def con_gpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 1)
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda i: "RTX de prueba")


def test_gpu_sin_gpu_usa_cpu_sin_avisar(sin_gpu):
    assert elegir_dispositivo("gpu") == ("cpu", "CPU", None)


def test_gpu_con_gpu_la_usa(con_gpu):
    assert elegir_dispositivo("gpu") == ("0", "GPU NVIDIA (RTX de prueba)", None)


def test_gpu_de_apple(sin_gpu, monkeypatch):
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    assert elegir_dispositivo("gpu")[:2] == ("mps", "GPU de Apple")


def test_cpu_siempre_es_cpu(con_gpu):
    assert elegir_dispositivo("cpu") == ("cpu", "CPU", None)


def test_configuracion_vieja_se_convierte_a_gpu(tmp_path, monkeypatch):
    """Versiones anteriores guardaban "" (automático), "0" o "1"; ahora solo hay "gpu" o "cpu"."""
    import json
    from monitor import config as modulo
    archivo = tmp_path / "config.json"
    monkeypatch.setattr(modulo, "ARCHIVO", archivo)
    for viejo, esperado in (("", "gpu"), ("0", "gpu"), ("1", "gpu"), ("cpu", "cpu"), ("gpu", "gpu")):
        archivo.write_text(json.dumps({"dispositivo": viejo, "ntfy_tema": "monitor-iv-prueba"}), encoding="utf-8")
        assert modulo.Config.cargar()["dispositivo"] == esperado


def test_avisa_si_hay_nvidia_pero_pytorch_no_la_usa(sin_gpu, monkeypatch):
    monkeypatch.setattr(fuentes.shutil, "which", lambda nombre: "C:/nvidia-smi.exe")
    monkeypatch.setattr(torch.version, "cuda", None)
    assert "PyTorch con CUDA" in elegir_dispositivo("gpu")[2]


def test_si_la_gpu_falla_al_arrancar_sigue_con_cpu(con_gpu, monkeypatch):
    ruta = fuentes.Path(__file__).resolve().parent.parent / "modelos" / "best.pt"
    if not ruta.is_file():
        pytest.skip("No está el modelo.")
    from ultralytics import YOLO

    original = YOLO.predict

    def predict(self, *args, device=None, **kw):
        if device != "cpu":
            raise RuntimeError("CUDA error: no kernel image is available")
        return original(self, *args, device=device, **kw)

    monkeypatch.setattr(YOLO, "predict", predict)
    det = fuentes.DetectorYolo(ruta, "gpu")
    assert (det.dispositivo, det.procesador) == ("cpu", "CPU")
    assert "falló" in det.advertencia and "se usa el CPU" in det.advertencia


def test_si_la_gpu_falla_durante_el_tracking_sigue_con_cpu(con_gpu, monkeypatch):
    ruta = fuentes.Path(__file__).resolve().parent.parent / "modelos" / "best.pt"
    if not ruta.is_file():
        pytest.skip("No está el modelo.")
    import numpy as np
    from ultralytics import YOLO

    monkeypatch.setattr(fuentes.DetectorYolo, "_calentar", lambda self: None)  # el arranque en "GPU" sale bien
    original = YOLO.track
    usados = []

    def track(self, *args, device=None, **kw):
        usados.append(device)
        if device != "cpu":
            raise RuntimeError("CUDA out of memory")
        return original(self, *args, device=device, **kw)

    monkeypatch.setattr(YOLO, "track", track)
    det = fuentes.DetectorYolo(ruta, "gpu")
    assert det.dispositivo == "0"
    assert det.detectar(np.zeros((320, 320, 3), np.uint8), 0.25, 320) == []
    assert usados == ["0", "cpu"] and (det.dispositivo, det.procesador) == ("cpu", "CPU")
    assert "se usa el CPU" in det.advertencia
    det.detectar(np.zeros((320, 320, 3), np.uint8), 0.25, 320)
    assert usados[-1] == "cpu"  # ya no vuelve a intentar la GPU
