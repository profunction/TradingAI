"""目标电脑硬件检测与本地模型档位推荐（Phase 6）。

设计约束：
- 纯标准库实现；psutil 只在可选回退路径延迟 import，缺失不影响运行。
- 云端只做 compileall / 单测，不实际执行硬件探测；本文件在 import 时无任何副作用。
- 只读检测，不安装依赖、不下载模型、不联网、不写任何密钥。
- 输出为 JSON，供 install.bat 决定模型档位；最终是否下载模型必须由用户确认。
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ModelProfile:
    """本地模型档位：只给建议，绝不自动下载模型。"""

    name: str
    model_size_b: int
    quant: str
    concurrent_models: int
    context_length: int
    requires_gpu: bool
    notes: str


PROFILE_MINIMAL = ModelProfile(
    name="MINIMAL",
    model_size_b=3,
    quant="Q4_K_M",
    concurrent_models=1,
    context_length=2048,
    requires_gpu=False,
    notes="CPU Only / 内存不足 16GB：最小模型、最短上下文、严格顺序加载",
)
PROFILE_SMALL = ModelProfile(
    name="SMALL_4BIT_SEQUENTIAL",
    model_size_b=7,
    quant="Q4_K_M",
    concurrent_models=1,
    context_length=4096,
    requires_gpu=False,
    notes="16GB 最低档：4-bit 量化、5 个模型顺序加载，用完释放内存",
)
PROFILE_MEDIUM = ModelProfile(
    name="MEDIUM_4BIT",
    model_size_b=14,
    quant="Q4_K_M",
    concurrent_models=2,
    context_length=8192,
    requires_gpu=False,
    notes="32GB 推荐档：中档模型，可并行 2 个；按实测 RAM/VRAM 再收敛",
)
PROFILE_LARGE = ModelProfile(
    name="LARGE_GPU",
    model_size_b=32,
    quant="Q4_K_M",
    concurrent_models=2,
    context_length=16384,
    requires_gpu=True,
    notes="大内存 + 独显：仅在 VRAM 实测充足时由用户手动选择",
)


def recommend_profile(
    ram_gb: float,
    vram_gb: float = 0.0,
    gpu_available: bool = False,
    disk_free_gb: float = 0.0,
) -> ModelProfile:
    """按硬件给出保守档位；缺数据时降级，不猜测、不承诺性能。"""
    if ram_gb <= 0:
        return PROFILE_MINIMAL
    if disk_free_gb > 0 and disk_free_gb < 30:
        # 磁盘不足以容纳模型与行情/备份时只给最小档。
        return PROFILE_MINIMAL
    if gpu_available and vram_gb >= 16 and ram_gb >= 32:
        return PROFILE_LARGE
    if ram_gb >= 32:
        return PROFILE_MEDIUM
    if ram_gb >= 16:
        return PROFILE_SMALL
    return PROFILE_MINIMAL


def cpu_info() -> dict[str, Any]:
    """CPU 型号与逻辑核数；型号读取失败不影响核数。"""
    cores = os.cpu_count() or 0
    model = ""
    system = platform.system()
    try:
        if system == "Windows":
            model = (os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or "").strip()
        elif system == "Darwin":
            output = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            model = output.stdout.strip() if output.returncode == 0 else ""
        else:
            proc_cpuinfo = Path("/proc/cpuinfo")
            if proc_cpuinfo.is_file():
                for line in proc_cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("model name"):
                        model = line.split(":", 1)[1].strip()
                        break
    except (OSError, subprocess.SubprocessError):
        model = ""
    return {"logical_cores": cores, "model": model or "UNAVAILABLE"}


def ram_total_gb() -> float:
    """物理内存总量（GB）。Windows 用 ctypes，Linux 读 /proc，最后尝试 psutil。"""
    try:
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.ullTotalPhys / (1024 ** 3), 2)
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / (1024 ** 2), 2)
    except (OSError, AttributeError, ValueError):
        pass
    # 可选回退：仅在系统接口都失败时延迟加载 psutil。
    try:
        import psutil  # type: ignore[import-not-found]

        return round(psutil.virtual_memory().total / (1024 ** 3), 2)
    except Exception:  # noqa: BLE001 - 探测失败必须降级为 0，不得猜测
        return 0.0


def gpu_info() -> dict[str, Any]:
    """NVIDIA 走 nvidia-smi；失败降级为 UNAVAILABLE，不假装无 GPU。"""
    result: dict[str, Any] = {
        "vendor": "UNKNOWN",
        "model": "UNAVAILABLE",
        "vram_gb": 0.0,
        "nvidia_smi_available": False,
        "probe_note": "",
    }
    smi = shutil.which("nvidia-smi")
    if not smi:
        result["probe_note"] = "nvidia-smi 未找到：GPU/VRAM 未验证；不代表没有 GPU"
        return result
    result["nvidia_smi_available"] = True
    try:
        query = subprocess.run(
            [smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if query.returncode != 0 or not query.stdout.strip():
            raise RuntimeError(query.stderr.strip()[:120] or "empty output")
        first = query.stdout.strip().splitlines()[0]
        name, _, vram_mb = first.partition(",")
        result.update({
            "vendor": "NVIDIA",
            "model": name.strip() or "UNAVAILABLE",
            "vram_gb": round(float(vram_mb.strip()) / 1024, 2),
            "probe_note": "nvidia-smi 实测；多 GPU 时只报告第一块",
        })
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result["probe_note"] = f"nvidia-smi 调用失败，已降级：{type(exc).__name__}"
    return result


def disk_free_gb(path: str = ".") -> float:
    """返回可用磁盘空间（GB），用于判断是否足够放模型与备份。"""
    try:
        return round(shutil.disk_usage(path).free / (1024 ** 3), 2)
    except OSError:
        return 0.0


@dataclass
class HardwareReport:
    """硬件检测报告；所有未知值如实标注 UNAVAILABLE / 0。"""

    cpu: dict[str, Any]
    ram_gb: float
    gpu: dict[str, Any]
    disk_free_gb: float
    recommended_profile: dict[str, Any]
    verification_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect(path: str = ".") -> HardwareReport:
    """执行只读硬件探测并生成档位建议。"""
    cpu = cpu_info()
    ram = ram_total_gb()
    gpu = gpu_info()
    free = disk_free_gb(path)
    profile = recommend_profile(
        ram_gb=ram,
        vram_gb=float(gpu.get("vram_gb", 0.0)),
        gpu_available=gpu.get("vendor") == "NVIDIA" and gpu.get("nvidia_smi_available") is True,
        disk_free_gb=free,
    )
    return HardwareReport(
        cpu=cpu,
        ram_gb=ram,
        gpu=gpu,
        disk_free_gb=free,
        recommended_profile=asdict(profile),
    )


def recommended_tags_from_env_example() -> dict[str, str]:
    """从 .env.example 读取 5 个免费模型 tag，保证安装建议与模板单一来源。

    不在这里复制模型名，避免模板改了而安装提示仍指向旧 / 不存在的标签。
    读不到文件时返回空字典，由调用方输出「请按模板自行填写」，绝不编造 tag。
    """
    example = Path(__file__).resolve().parents[1] / ".env.example"
    if not example.is_file():
        return {}
    tags: dict[str, str] = {}
    for line in example.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("OLLAMA_MODEL_"):
            continue
        key, _, value = stripped.partition("=")
        value = value.split("#", 1)[0].strip()
        if key.startswith("OLLAMA_MODEL_") and value:
            tags[key] = value
    return tags


def minimal_tags_from_env_example() -> dict[str, str]:
    """从 .env.example 的 MINIMAL 档位注释块读取 3B 级标签。

    注释行形如 "#   OLLAMA_MODEL_QWEN=qwen2.5:3b"，不会成为当前配置，也不被
    recommended_tags_from_env_example() 读取。与标准档共用同一份模板，避免漂移。
    """
    example = Path(__file__).resolve().parents[1] / ".env.example"
    if not example.is_file():
        return {}
    tags: dict[str, str] = {}
    for line in example.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        body = stripped.lstrip("#").strip()
        if not body.startswith("OLLAMA_MODEL_"):
            continue
        key, _, value = body.partition("=")
        value = value.split("#", 1)[0].strip()
        if key.startswith("OLLAMA_MODEL_") and value:
            tags[key] = value
    return tags


def recommended_tags(profile_name: str | None = None) -> dict[str, str]:
    """按硬件档位选标签：MINIMAL 给 3B 级，其余用 .env.example 标准档。

    档位只决定「建议 pull 什么」；运行时 5 个模型仍以目标电脑 .env 为准。
    修复此前 MINIMAL 判定却推荐 7b/9b 标准档、低内存机器装完跑不动的不一致。
    """
    standard = recommended_tags_from_env_example()
    if profile_name == "MINIMAL":
        minimal = minimal_tags_from_env_example()
        if minimal:
            return {key: minimal.get(key, value) for key, value in standard.items()}
    return standard


def main() -> int:
    """输出 JSON 报告；不下载任何模型，需用户确认后才执行 ollama pull。"""
    report = detect()
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    profile_name = str(report.recommended_profile.get("name", ""))
    lines = [
        "\n提示：模型档位是建议，不是已安装状态；请在确认后再手动执行 ollama pull。",
        f"本机判定档位：{profile_name}（{report.recommended_profile.get('notes', '')}）",
    ]
    tags = recommended_tags(profile_name)
    if tags:
        if profile_name == "MINIMAL":
            lines.append("按 MINIMAL 档位推荐 3B 级 tag（来源 .env.example 的 MINIMAL 注释块）：")
            lines.append("注：mistral 家族无 3B 官方模型，该槽位仍用家族最小的 mistral:7b。")
        else:
            lines.append("推荐 tag 来自 .env.example（Ollama 官方库真实标签，默认 Q4_K_M 量化）：")
        lines.extend(f"  {key}={value}" for key, value in tags.items())
        lines.append("确认磁盘空间后手动下载，并把 .env 的 5 个变量改成完全一致的 tag：")
        lines.extend(f"  ollama pull {value}" for value in tags.values())
    else:
        lines.append("未找到 .env.example 中的 OLLAMA_MODEL_* 推荐值，请按模板自行填写。")
    print("\n".join(lines), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
