"""Live load of processor, graphics card and memory, and what is built in."""

import platform
import re
import sys
import time
from dataclasses import dataclass, field

import psutil

from . import paths
from .hardware import Hardware, _run


@dataclass
class Sample:
    cpu: float = 0.0  # percent
    cores: list[float] = field(default_factory=list)
    ram: float = 0.0
    ram_used: float = 0.0  # GB
    gpu: float | None = None
    gpu_memory: float | None = None  # GB
    gpu_heat: float | None = None
    swap: float = 0.0  # GB
    read: float = 0.0  # disk, MB/s
    written: float = 0.0
    down: float = 0.0  # network, MB/s
    up: float = 0.0
    models: float = 0.0  # GB held by the local models' processes


TUNNEL = re.compile(r"lo\d*$|utun|tun|tap|wg|bridge|br-|docker|veth|virbr|awdl|llw|.*(loopback|tailscale|vethernet)",
                    re.IGNORECASE)


def rate(megabytes: float) -> str:
    """Short speed such as 12 KB/s or 3.4 MB/s."""
    return f"{megabytes:.1f} MB/s" if megabytes >= 1 else f"{megabytes * 1000:.0f} KB/s"


class Monitor:
    """Call sample() about once a second from a background thread."""

    def __init__(self, hw: Hardware):
        self.hw = hw
        self._last: tuple | None = None
        psutil.cpu_percent(percpu=True)

    def sample(self) -> Sample:
        memory = psutil.virtual_memory()
        cores = psutil.cpu_percent(percpu=True)
        found = Sample(sum(cores) / max(1, len(cores)), cores, memory.percent,
                       (memory.total - memory.available) / 1e9, swap=psutil.swap_memory().used / 1e9)
        disk, now = psutil.disk_io_counters(), time.monotonic()
        # Tunnels are left out: what goes through them is counted again at the real network card.
        cards = [c for name, c in psutil.net_io_counters(pernic=True).items() if not TUNNEL.match(name)]
        counts = (disk.read_bytes if disk else 0, disk.write_bytes if disk else 0, sum(c.bytes_recv for c in cards),
                  sum(c.bytes_sent for c in cards))
        if self._last:
            spent = max(0.1, now - self._last[0])
            found.read, found.written, found.down, found.up = (
                max(0, a - b) / 1e6 / spent for a, b in zip(counts, self._last[1], strict=True))
        self._last = (now, counts)
        for child in psutil.Process().children(recursive=True):
            try:
                found.models += child.memory_info().rss / 1e9
            except psutil.Error:
                continue
        self._gpu(found)
        return found

    def _gpu(self, found: Sample) -> None:
        if self.hw.backend == "mps":
            text = _run("ioreg", "-r", "-d", "1", "-c", "IOAccelerator")
            if load := re.search(r'"Device Utilization %"=(\d+)', text):
                found.gpu = float(load[1])
            if used := re.search(r'"In use system memory"=(\d+)', text):
                found.gpu_memory = int(used[1]) / 1e9
        elif self.hw.backend == "cuda":
            text = _run("nvidia-smi", "--query-gpu=utilization.gpu,memory.used,temperature.gpu",
                        "--format=csv,noheader,nounits")
            try:
                load, used, heat = (float(v) for v in text.splitlines()[0].split(","))
                found.gpu, found.gpu_memory, found.gpu_heat = load, used * 1024**2 / 1e9, heat
            except (ValueError, IndexError):
                pass


def facts(hw: Hardware) -> dict[str, list[tuple[str, str]]]:
    """Built-in hardware as (text id, value), by section. Takes a moment."""
    cpu = [("sys_model", hw.cpu), ("sys_cores", f"{psutil.cpu_count(logical=False)} / {psutil.cpu_count()}")]
    gpu = [("sys_model", hw.gpu or "-")]
    if sys.platform == "darwin":
        fast, slow = _run("sysctl", "-n", "hw.perflevel0.logicalcpu"), _run("sysctl", "-n", "hw.perflevel1.logicalcpu")
        if fast and slow:
            cpu.append(("sys_fast_slow", f"{fast} + {slow}"))
        if count := re.search(r'"gpu-core-count" = (\d+)', _run("ioreg", "-r", "-d", "1", "-c", "IOAccelerator")):
            gpu.append(("sys_cores", count[1]))
        gpu += [("sys_engine", "Metal (MPS)"), ("sys_vram", f"{psutil.virtual_memory().total / 2**30:.0f} GB")]
    else:
        speed = psutil.cpu_freq()
        if speed and speed.max:
            cpu.append(("sys_speed", f"{speed.max / 1000:.1f} GHz"))
        if hw.gpu:
            driver = _run("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader").splitlines()
            gpu += [("sys_vram", f"{hw.vram_gb:.0f} GB"), ("sys_engine", "CUDA")]
            gpu += [("sys_driver", driver[0])] if driver else []
    disk = psutil.disk_usage(str(paths.home()))
    return {
        "cpu": cpu, "gpu": gpu,
        "ram": [("sys_total", f"{psutil.virtual_memory().total / 2**30:.0f} GB"),
                ("sys_budget", f"{hw.budget_gb:.1f} GB"),
                ("sys_params", f"{hw.suggested_max_params_b:.1f} B")],
        "disk": [("sys_total", f"{disk.total / 1e9:.0f} GB"), ("sys_free", f"{disk.free / 1e9:.0f} GB")],
        "system": [("sys_os", f"{'macOS ' + platform.mac_ver()[0] if sys.platform == 'darwin' else hw.os}"),
                   ("sys_python", platform.python_version())],
    }

