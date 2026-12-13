"""Hardware detection. Does not import torch, so the GUI starts fast and works without it."""

import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from importlib import metadata

import psutil

from . import paths

GB = 1e9


@dataclass(frozen=True)
class Hardware:
    os: str
    cpu: str
    ram_gb: float
    backend: str  # cuda | mps | cpu
    gpu: str
    vram_gb: float  # dedicated memory; 0 on unified memory and CPU-only machines
    disk_free_gb: float

    @property
    def budget_gb(self) -> float:
        """Memory a model may use while the system stays responsive."""
        if self.backend == "cuda":
            return round(self.vram_gb * 0.9, 1)
        if self.backend == "mps":
            # Metal's own recommended working set is roughly two thirds of unified memory.
            return round(self.ram_gb * 0.67, 1)
        return round(self.ram_gb * 0.6, 1)

    @property
    def suggested_max_params_b(self) -> float:
        """Largest main model (billions of parameters, 16-bit) worth searching for."""
        bytes_per_param = 4 if self.backend == "cpu" else 2
        return max(0.5, round(self.budget_gb * 0.8 / bytes_per_param, 1))

    def to_dict(self) -> dict:
        return asdict(self) | {"budget_gb": self.budget_gb}


def _run(*cmd: str) -> str:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=True, **flags).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_nvidia_smi(text: str) -> tuple[str, float]:
    """Return the GPU with the most memory from `name, memory.total` CSV (MiB)."""
    best = ("", 0.0)
    for line in text.splitlines():
        name, _, mib = line.rpartition(",")
        try:
            gb = float(mib) * 1024**2 / GB
        except ValueError:
            continue
        if gb > best[1]:
            best = (name.strip(), round(gb, 1))
    return best


def detect() -> Hardware:
    system = platform.system()
    cpu = platform.processor() or platform.machine()
    backend, gpu, vram = "cpu", "", 0.0
    if system == "Darwin":
        cpu = _run("sysctl", "-n", "machdep.cpu.brand_string") or cpu
        if platform.machine() == "arm64":
            backend, gpu = "mps", cpu
    else:
        gpu, vram = parse_nvidia_smi(
            _run("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
        )
        if gpu:
            backend = "cuda"
    return Hardware(
        os=f"{system} {platform.release()}",
        cpu=cpu,
        ram_gb=round(psutil.virtual_memory().total / GB, 1),
        backend=backend,
        gpu=gpu,
        vram_gb=vram,
        disk_free_gb=round(shutil.disk_usage(paths.home()).free / GB, 1),
    )


def runtime_problem(hw: Hardware) -> str:
    """Why local inference would not work as detected: '' | 'missing' | 'cpu_torch'."""
    try:
        torch = metadata.version("torch")
        metadata.version("diffusers")
        metadata.version("transformers")
    except metadata.PackageNotFoundError:
        return "missing"
    # PyPI's Windows wheels are CPU-only and carry no local version tag.
    if hw.backend == "cuda" and ("+cpu" in torch or (sys.platform == "win32" and "+cu" not in torch)):
        return "cpu_torch"
    return ""
