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


def test_automatico_sin_gpu_usa_cpu_sin_avisar(sin_gpu):
    assert elegir_dispositivo("") == ("cpu", "CPU", None)


def test_automatico_con_gpu_la_usa(con_gpu):
    assert elegir_dispositivo("") == ("0", "GPU NVIDIA (RTX de prueba)", None)


def test_cpu_siempre_es_cpu(con_gpu):
    assert elegir_dispositivo("cpu") == ("cpu", "CPU", None)


def test_gpu_pedida_que_no_existe_cae_al_cpu(sin_gpu, con_gpu):
    assert elegir_dispositivo("1")[:2] == ("cpu", "CPU")  # solo hay una GPU (la 0)


def test_gpu_pedida_sin_gpu_avisa(sin_gpu):
    dispositivo, nombre, aviso = elegir_dispositivo("0")
    assert (dispositivo, nombre) == ("cpu", "CPU")
    assert "se usa el CPU" in aviso


def test_avisa_si_hay_nvidia_pero_pytorch_no_la_usa(sin_gpu, monkeypatch):
    monkeypatch.setattr(fuentes.shutil, "which", lambda nombre: "C:/nvidia-smi.exe")
    monkeypatch.setattr(torch.version, "cuda", None)
    assert "PyTorch con CUDA" in elegir_dispositivo("")[2]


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
    det = fuentes.DetectorYolo(ruta, "")
    assert (det.dispositivo, det.procesador) == ("cpu", "CPU")
    assert "falló" in det.advertencia and "se usa el CPU" in det.advertencia
