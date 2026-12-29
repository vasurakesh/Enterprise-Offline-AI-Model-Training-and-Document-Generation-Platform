import psutil
import pynvml
from django.conf import settings


def read_gpus() -> list[dict]:
    """Reads NVIDIA GPUs. Returns an empty list on a CPU-only machine."""
    try:
        pynvml.nvmlInit()
    except pynvml.NVMLError:
        return []
    try:
        gpus = []
        for index in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            name = pynvml.nvmlDeviceGetName(handle)
            gpus.append(
                {
                    "index": index,
                    "name": name.decode() if isinstance(name, bytes) else name,
                    "percent": _optional(lambda h=handle: pynvml.nvmlDeviceGetUtilizationRates(h).gpu),
                    "memory_used": memory.used,
                    "memory_total": memory.total,
                    "temperature": _optional(
                        lambda h=handle: pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
                    ),
                }
            )
        return gpus
    except pynvml.NVMLError:
        return []
    finally:
        pynvml.nvmlShutdown()


def _optional(read):
    try:
        return read()
    except pynvml.NVMLError:
        return None


def read_system() -> dict:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(settings.DATA_DIR))
    gpus = read_gpus()
    loads = [gpu["percent"] for gpu in gpus if gpu["percent"] is not None]
    return {
        "cpu_percent": psutil.cpu_percent(interval=1),
        "ram_used": memory.total - memory.available,
        "ram_total": memory.total,
        "disk_used": disk.used,
        "disk_total": disk.used + disk.free,
        "gpu_percent": sum(loads) / len(loads) if loads else None,
        "gpu_memory_used": sum(gpu["memory_used"] for gpu in gpus) if gpus else None,
        "gpu_memory_total": sum(gpu["memory_total"] for gpu in gpus) if gpus else None,
        "gpus": gpus,
    }
