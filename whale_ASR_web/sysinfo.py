"""Small, dependency-free system / environment probes for the web UI."""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional


def docker_detected() -> bool:
    if os.environ.get("container"):
        return True
    if Path("/.dockerenv").exists():
        return True
    try:
        cgroup = Path("/proc/1/cgroup").read_text(encoding="utf-8", errors="ignore")
        return "docker" in cgroup or "kubepods" in cgroup or "containerd" in cgroup
    except OSError:
        return False


def _linux_flags() -> str:
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    for line in text.splitlines():
        if line.lower().startswith(("flags", "features")):
            return line.split(":", 1)[-1].strip().lower()
    return ""


def _mac_flags() -> str:
    try:
        out = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.features"],
            capture_output=True, timeout=5,
        ).stdout.decode("utf-8", "ignore")
        return out.strip().lower()
    except Exception:
        return ""


def _windows_feature(feature_id: int) -> Optional[bool]:
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        result = kernel32.IsProcessorFeaturePresent(feature_id)
        return bool(result)
    except Exception:
        return None


def cpu_info() -> Dict[str, object]:
    system = platform.system()
    flags = ""
    avx: Optional[bool] = None
    avx2: Optional[bool] = None
    avx512: Optional[bool] = None

    if system == "Linux":
        flags = _linux_flags()
        avx = "avx" in flags
        avx2 = "avx2" in flags
        avx512 = "avx512f" in flags
    elif system == "Darwin":
        flags = _mac_flags()
        avx = "avx" in flags
        avx2 = "avx2" in flags
        avx512 = "avx512f" in flags
    elif system == "Windows":
        # PF_AVX_INSTRUCTIONS_AVAILABLE = 39, PF_AVX2 = 40, PF_AVX512F = 41
        avx = _windows_feature(39)
        avx2 = _windows_feature(40)
        avx512 = _windows_feature(41)

    try:
        cores = len(os.sched_getaffinity(0))  # type: ignore[attr-defined]
    except Exception:
        cores = os.cpu_count() or 1

    return {
        "arch": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cores": cores,
        "avx": avx,
        "avx2": avx2,
        "avx512": avx512,
        "avx2_hint": (
            "支持 AVX2，可用 avx2 版本的 llama-funasr 二进制"
            if avx2 is True
            else "未检测到 AVX2；请使用通用 x64 版本二进制"
            if avx2 is False
            else "当前平台无法自动检测，请查看二进制包说明"
        ),
    }


def system_info() -> Dict[str, object]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "executable": sys.executable,
        "hostname": platform.node(),
        "docker": docker_detected(),
        "cwd": str(Path.cwd()),
    }


def path_status(path: str, kind: str = "file") -> Dict[str, object]:
    result: Dict[str, object] = {
        "path": path or "",
        "exists": False,
        "is_file": False,
        "size": 0,
        "size_human": "-",
        "error": "",
    }
    if not path:
        result["error"] = "未配置路径"
        return result
    target = Path(path).expanduser()
    try:
        exists = target.exists()
        is_file = target.is_file()
        size = target.stat().st_size if is_file else 0
    except OSError as exc:
        result["error"] = str(exc)
        return result
    result.update(
        {
            "path": str(target),
            "exists": exists,
            "is_file": is_file,
            "size": size,
            "size_human": human_size(size) if size else "-",
        }
    )
    if kind == "file" and not is_file:
        result["error"] = "文件不存在"
    return result


def human_size(value: float) -> str:
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"


def _run_quiet(cmd: List[str], timeout: int = 8) -> tuple:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        return proc.returncode, proc.stdout.decode("utf-8", "ignore")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def nvidia_info() -> Dict[str, object]:
    devices: List[Dict[str, str]] = []
    driver = ""
    cuda_version = ""
    caps: List[str] = []

    if shutil.which("nvidia-smi"):
        _, text = _run_quiet(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total,compute_cap",
             "--format=csv,noheader"],
            8,
        )
        for line in text.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 2 or not parts[0] or "failed" in line.lower():
                continue
            devices.append(
                {
                    "name": parts[0],
                    "driver": parts[1],
                    "memory": parts[2] if len(parts) > 2 else "",
                    "compute_cap": parts[3] if len(parts) > 3 else "",
                }
            )
            driver = driver or parts[1]
            if len(parts) > 3 and parts[3] and parts[3] not in caps:
                caps.append(parts[3])

        if not devices:
            # Older drivers may not support the compute_cap field.
            _, text2 = _run_quiet(
                ["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                 "--format=csv,noheader"],
                8,
            )
            for line in text2.splitlines():
                parts = [part.strip() for part in line.split(",")]
                if len(parts) >= 2 and parts[0] and "failed" not in line.lower():
                    devices.append(
                        {
                            "name": parts[0],
                            "driver": parts[1],
                            "memory": parts[2] if len(parts) > 2 else "",
                            "compute_cap": "",
                        }
                    )
                    driver = driver or parts[1]

        if not devices:
            _, listing = _run_quiet(["nvidia-smi", "-L"], 8)
            for line in listing.splitlines():
                match = re.match(r"GPU\s+\d+:\s+(.+?)\s+\(", line)
                if match:
                    devices.append(
                        {"name": match.group(1), "driver": "", "memory": "", "compute_cap": ""}
                    )

        _, plain = _run_quiet(["nvidia-smi"], 8)
        match = re.search(r"CUDA Version:\s*([\d.]+)", plain)
        if match:
            cuda_version = match.group(1)

    device_nodes = any(Path(f"/dev/nvidia{i}").exists() for i in range(8))
    available = bool(devices) or device_nodes
    source = "nvidia-smi" if devices else ("device-node" if device_nodes else "")
    if devices:
        note = ""
    elif device_nodes:
        note = "已检测到 /dev/nvidia*（nvidia-smi 不可用）"
    else:
        note = "未检测到 NVIDIA GPU / 驱动"
    return {
        "available": available,
        "devices": devices,
        "driver": driver,
        "cuda_version": cuda_version,
        "compute_caps": caps,
        "device_nodes": device_nodes,
        "source": source,
        "note": note,
    }


_SOFTWARE_VULKAN = ("llvmpipe", "lavapipe", "swiftshader", "software")


def vulkan_info() -> Dict[str, object]:
    text = ""
    if shutil.which("vulkaninfo"):
        _, text = _run_quiet(["vulkaninfo", "--summary"], 10)

    devices: List[Dict[str, str]] = []
    for block in re.split(r"\r?\nGPU\d+:", text):
        name_match = re.search(r"deviceName\s*=\s*([^\r\n]+)", block)
        if not name_match:
            continue
        name = name_match.group(1).strip()
        driver_match = re.search(r"driverName\s*=\s*([^\r\n]+)", block)
        info_match = re.search(r"driverInfo\s*=\s*([^\r\n]+)", block)
        type_match = re.search(r"deviceType\s*=\s*([^\r\n]+)", block)
        software = any(token in name.lower() or token in (info_match.group(1).lower() if info_match else "")
                       for token in _SOFTWARE_VULKAN)
        devices.append(
            {
                "name": name,
                "driver": driver_match.group(1).strip() if driver_match else "",
                "driver_info": info_match.group(1).strip() if info_match else "",
                "device_type": type_match.group(1).strip() if type_match else "",
                "software": "yes" if software else "no",
            }
        )

    hardware = [device for device in devices if device["software"] == "no"]
    return {
        "available": bool(hardware),
        "devices": devices,
        "hardware_count": len(hardware),
        "software_only": bool(devices) and not hardware,
        "source": "vulkaninfo" if text else "",
        "note": (
            ""
            if hardware
            else "未检测到可用的硬件 Vulkan 设备"
            if not devices
            else "只检测到软件 Vulkan 设备（llvmpipe/lavapipe），不用于推理"
        ),
    }


_accel_cache: Dict[str, object] = {"at": 0.0, "value": None}


def acceleration_info(use_cache: bool = True) -> Dict[str, object]:
    now = time.time()
    if use_cache and _accel_cache["value"] is not None and now - float(_accel_cache["at"]) < 10:
        return dict(_accel_cache["value"])  # type: ignore[arg-type]

    cpu = cpu_info()
    nvidia = nvidia_info()
    vulkan = vulkan_info()
    value: Dict[str, object] = {
        "cpu": cpu,
        "nvidia": nvidia,
        "vulkan": vulkan,
        "gpu_available": bool(nvidia["available"] or vulkan["available"]),
    }
    _accel_cache.update({"at": now, "value": value})
    return dict(value)


def disk_info(path: str) -> Dict[str, object]:
    try:
        usage = shutil.disk_usage(path if Path(path).exists() else ".")
        return {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "total_human": human_size(usage.total),
            "used_human": human_size(usage.used),
            "free_human": human_size(usage.free),
            "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0,
        }
    except OSError as exc:
        return {"error": str(exc)}
