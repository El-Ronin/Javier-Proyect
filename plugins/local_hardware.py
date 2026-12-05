import math
import os
import platform
import re
import shutil
import struct
import subprocess
import threading
import time

import psutil

MIN_CTX_SIZE = 512
MAX_CTX_SIZE = 65536
DEFAULT_CTX_SIZE = 4096
MIN_MAX_TOKENS = 128
MAX_MAX_TOKENS = 4096
DEFAULT_MAX_TOKENS = 512
OS_RAM_RESERVE_GB = 1.5
VRAM_SAFETY_RESERVE_MB = 512
VRAM_SAFE_RATIO = 0.85
MIN_VRAM_FOR_GPU_MB = 1024
CTX_STEPS = (1024, 2048, 4096, 8192, 16384, 32768)

# Tipos de valor GGUF v2/v3 según especificación oficial ggml
_GGUF_TYPE_UINT8 = 0
_GGUF_TYPE_INT8 = 1
_GGUF_TYPE_UINT16 = 2
_GGUF_TYPE_INT16 = 3
_GGUF_TYPE_UINT32 = 4
_GGUF_TYPE_INT32 = 5
_GGUF_TYPE_FLOAT32 = 6
_GGUF_TYPE_BOOL = 7
_GGUF_TYPE_STRING = 8
_GGUF_TYPE_ARRAY = 9
_GGUF_TYPE_UINT64 = 10
_GGUF_TYPE_INT64 = 11
_GGUF_TYPE_FLOAT64 = 12

_GGUF_SCALAR_STRUCTS: dict[int, tuple[str, int]] = {
    _GGUF_TYPE_UINT8: ("<B", 1),
    _GGUF_TYPE_INT8: ("<b", 1),
    _GGUF_TYPE_UINT16: ("<H", 2),
    _GGUF_TYPE_INT16: ("<h", 2),
    _GGUF_TYPE_UINT32: ("<I", 4),
    _GGUF_TYPE_INT32: ("<i", 4),
    _GGUF_TYPE_FLOAT32: ("<f", 4),
    _GGUF_TYPE_BOOL: ("<?", 1),
    _GGUF_TYPE_UINT64: ("<Q", 8),
    _GGUF_TYPE_INT64: ("<q", 8),
    _GGUF_TYPE_FLOAT64: ("<d", 8),
}

# Mapeo parcial de general.file_type en GGUF
_GGUF_FILE_TYPE_MAP: dict[int, str] = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    19: "IQ2_XXS",
    20: "IQ2_XS",
    21: "IQ3_XXS",
    22: "IQ1_S",
    23: "IQ4_NL",
    24: "IQ3_S",
    25: "IQ3_M",
    26: "IQ2_S",
    27: "IQ2_M",
    28: "IQ4_XS",
    29: "IQ1_M",
    30: "BF16",
    36: "TQ1_0",
    37: "TQ2_0",
}

_QUANT_RE = re.compile(
    r"(IQ[1-4]_(?:XXS|XS|S|M|NL)|Q[2-8]_[01K](?:_[SML])?|BF16|F16|F32|TQ[12]_0)",
    re.IGNORECASE,
)
_PARAMS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[bB](?:\b|[-_.])")

_HW_CACHE_LOCK = threading.Lock()
_HW_STATIC_CACHE: dict | None = None
_HW_FULL_CACHE: dict | None = None
_HW_FULL_CACHE_TS: float = 0.0
_HW_CACHE_TTL_SEC = 5.0


def parse_model_filename_hints(filename: str, file_size_bytes: int = 0) -> dict:
    """Extrae pistas básicas (cuantización y parámetros estimados) desde el nombre del archivo."""
    name = os.path.basename(str(filename or ""))
    quant = "Q4_K_M"
    m_q = _QUANT_RE.search(name)
    if m_q:
        quant = m_q.group(1).upper()

    params_b = 0.0
    m_p = _PARAMS_RE.search(name)
    if m_p:
        try:
            params_b = float(m_p.group(1))
        except ValueError:
            params_b = 0.0

    size_gb = round(file_size_bytes / (1024 ** 3), 2) if file_size_bytes > 0 else 0.0
    if params_b <= 0.0 and size_gb > 0.0:
        # Estimación aproximada según bits efectivos de cuantización
        bytes_per_param = 0.58 if "Q4" in quant else (0.72 if "Q5" in quant else (1.05 if "Q8" in quant else 0.6))
        params_b = round(max(0.3, size_gb / bytes_per_param), 1)

    return {
        "quantization": quant,
        "params_b_est": params_b,
        "file_size_bytes": int(file_size_bytes),
        "file_size_gb": size_gb,
    }


def _read_gguf_string(f) -> str:
    raw_len = f.read(8)
    if len(raw_len) < 8:
        raise EOFError("EOF leyendo longitud de cadena GGUF")
    (length,) = struct.unpack("<Q", raw_len)
    if length > 256 * 1024:
        # Saltar cadenas extremadamente largas sin cargarlas en RAM
        f.seek(length, os.SEEK_CUR)
        return ""
    data = f.read(length)
    if len(data) < length:
        raise EOFError("EOF leyendo cadena GGUF")
    return data.decode("utf-8", errors="replace")


def _skip_gguf_string(f) -> None:
    raw_len = f.read(8)
    if len(raw_len) < 8:
        raise EOFError("EOF saltando longitud de cadena GGUF")
    (length,) = struct.unpack("<Q", raw_len)
    f.seek(length, os.SEEK_CUR)


def _skip_gguf_value(f, vtype: int) -> None:
    if vtype in _GGUF_SCALAR_STRUCTS:
        _, size = _GGUF_SCALAR_STRUCTS[vtype]
        f.seek(size, os.SEEK_CUR)
        return
    if vtype == _GGUF_TYPE_STRING:
        _skip_gguf_string(f)
        return
    if vtype == _GGUF_TYPE_ARRAY:
        hdr = f.read(12)
        if len(hdr) < 12:
            raise EOFError("EOF leyendo cabecera de arreglo GGUF")
        elem_type, count = struct.unpack("<IQ", hdr)
        if elem_type in _GGUF_SCALAR_STRUCTS:
            _, size = _GGUF_SCALAR_STRUCTS[elem_type]
            f.seek(size * count, os.SEEK_CUR)
            return
        for _ in range(min(count, 2_000_000)):
            _skip_gguf_value(f, elem_type)
        return
    raise ValueError(f"Tipo de metadato GGUF desconocido: {vtype}")


def _read_gguf_value(f, vtype: int, keep_value: bool):
    if not keep_value or vtype == _GGUF_TYPE_ARRAY:
        _skip_gguf_value(f, vtype)
        return None
    if vtype in _GGUF_SCALAR_STRUCTS:
        fmt, size = _GGUF_SCALAR_STRUCTS[vtype]
        raw = f.read(size)
        if len(raw) < size:
            raise EOFError("EOF leyendo escalar GGUF")
        return struct.unpack(fmt, raw)[0]
    if vtype == _GGUF_TYPE_STRING:
        return _read_gguf_string(f)
    raise ValueError(f"Tipo de metadato GGUF desconocido: {vtype}")


def inspect_gguf_file(file_path: str) -> dict:
    """Lee la cabecera y metadatos clave de un archivo GGUF local de forma segura."""
    hints = parse_model_filename_hints(file_path, 0)
    result = {
        "valid": False,
        "version": 0,
        "file_size_bytes": 0,
        "file_size_gb": 0.0,
        "architecture": "",
        "model_name": "",
        "quantization": hints["quantization"],
        "context_length_max": 4096,
        "block_count": 0,
        "embedding_length": 0,
        "head_count": 0,
        "head_count_kv": 0,
        "head_dim": 0,
        "params_b_est": hints["params_b_est"],
    }

    if not file_path or not os.path.isfile(file_path):
        return result

    try:
        file_size = os.path.getsize(file_path)
    except OSError:
        return result

    hints = parse_model_filename_hints(file_path, file_size)
    result["file_size_bytes"] = file_size
    result["file_size_gb"] = hints["file_size_gb"]
    result["params_b_est"] = hints["params_b_est"]

    try:
        with open(file_path, "rb") as f:
            hdr = f.read(24)
            if len(hdr) < 24:
                return result
            magic, version, _tensor_count, kv_count = struct.unpack("<4sIQQ", hdr)
            if magic != b"GGUF" or version not in (2, 3):
                return result

            result["valid"] = True
            result["version"] = int(version)

            wanted_suffixes = (
                "general.architecture",
                "general.name",
                "general.file_type",
                ".context_length",
                ".block_count",
                ".embedding_length",
                ".attention.head_count",
                ".attention.head_count_kv",
                ".attention.key_length",
            )
            kv_meta: dict[str, object] = {}
            max_entries = min(int(kv_count), 4096)

            for _ in range(max_entries):
                key = _read_gguf_string(f)
                raw_type = f.read(4)
                if len(raw_type) < 4:
                    break
                (vtype,) = struct.unpack("<I", raw_type)
                keep = bool(key) and any(
                    key == s or key.endswith(s) for s in wanted_suffixes
                )
                val = _read_gguf_value(f, vtype, keep_value=keep)
                if keep and val is not None:
                    kv_meta[key] = val
    except (OSError, EOFError, struct.error, ValueError):
        return result

    arch = str(kv_meta.get("general.architecture") or "").strip()
    result["architecture"] = arch
    result["model_name"] = str(kv_meta.get("general.name") or "").strip()

    ftype = kv_meta.get("general.file_type")
    if isinstance(ftype, int) and ftype in _GGUF_FILE_TYPE_MAP:
        result["quantization"] = _GGUF_FILE_TYPE_MAP[ftype]

    def _pick_arch_int(suffix: str, default: int = 0) -> int:
        if arch and f"{arch}.{suffix}" in kv_meta:
            try:
                return int(kv_meta[f"{arch}.{suffix}"])
            except (TypeError, ValueError):
                pass
        for k, v in kv_meta.items():
            if k.endswith(f".{suffix}"):
                try:
                    return int(v)
                except (TypeError, ValueError):
                    pass
        return default

    ctx_max = _pick_arch_int("context_length", 0)
    if ctx_max >= 512:
        result["context_length_max"] = ctx_max

    blocks = _pick_arch_int("block_count", 0)
    emb = _pick_arch_int("embedding_length", 0)
    heads = _pick_arch_int("attention.head_count", 0)
    heads_kv = _pick_arch_int("attention.head_count_kv", 0) or heads
    key_len = _pick_arch_int("attention.key_length", 0)
    if key_len <= 0 and emb > 0 and heads > 0:
        key_len = max(64, emb // heads)

    result["block_count"] = blocks
    result["embedding_length"] = emb
    result["head_count"] = heads
    result["head_count_kv"] = heads_kv
    result["head_dim"] = key_len
    return result


def _read_cpu_name_windows() -> str:
    if os.name == "nt":
        try:
            import winreg

            key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as k:
                val, _ = winreg.QueryValueEx(k, "ProcessorNameString")
                clean = str(val or "").strip()
                if clean:
                    return re.sub(r"\s+", " ", clean)
        except OSError:
            pass
    proc = (platform.processor() or "").strip()
    return proc or "Procesador x64"


def _has_vulkan_runtime_windows() -> bool:
    if os.name != "nt":
        return False
    sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    return os.path.isfile(os.path.join(sys32, "vulkan-1.dll"))


def _detect_nvidia_gpu() -> dict | None:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi and os.name == "nt":
        prog_files = os.environ.get("ProgramFiles") or os.path.join(
            os.environ.get("SystemDrive", "C:") + os.sep, "Program Files"
        )
        cand = os.path.join(prog_files, "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe")
        if os.path.isfile(cand):
            nvidia_smi = cand
    if not nvidia_smi:
        return None

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.5,
            creationflags=flags,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                name = parts[0]
                vram_total_mb = int(float(parts[1]))
                vram_free_mb = int(float(parts[2]))
                return {
                    "has_dedicated_gpu": vram_total_mb >= 1024,
                    "gpu_name": name,
                    "gpu_vendor": "NVIDIA",
                    "vram_total_mb": vram_total_mb,
                    "vram_free_mb": vram_free_mb,
                }
    except Exception:
        pass
    return None


def _detect_registry_gpu_windows() -> dict | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        base_path = r"SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        best: dict | None = None
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_path) as base_key:
            for idx in range(16):
                try:
                    sub_name = winreg.EnumKey(base_key, idx)
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(base_key, sub_name) as sub_key:
                        desc, _ = winreg.QueryValueEx(sub_key, "DriverDesc")
                        desc_str = str(desc or "").strip()
                        low = desc_str.lower()
                        if not desc_str or any(
                            skip in low
                            for skip in (
                                "microsoft basic",
                                "remote desktop",
                                "virtual",
                                "parsec",
                                "citrix",
                                "vmware",
                            )
                        ):
                            continue

                        vram_bytes = 0
                        for val_name in (
                            "HardwareInformation.qwMemorySize",
                            "HardwareInformation.MemorySize",
                        ):
                            try:
                                raw_mem, _ = winreg.QueryValueEx(sub_key, val_name)
                                if isinstance(raw_mem, bytes):
                                    if len(raw_mem) >= 8:
                                        vram_bytes = int.from_bytes(raw_mem[:8], "little")
                                    elif len(raw_mem) >= 4:
                                        vram_bytes = int.from_bytes(raw_mem[:4], "little")
                                elif isinstance(raw_mem, int):
                                    vram_bytes = raw_mem
                                if vram_bytes > 0:
                                    break
                            except OSError:
                                continue

                        vram_mb = int(vram_bytes // (1024 * 1024)) if vram_bytes > 0 else 0
                        is_nvidia = "nvidia" in low or "geforce" in low or "rtx" in low or "gtx" in low
                        is_amd_dedicated = "radeon rx" in low or "radeon pro" in low
                        is_intel_arc = "arc" in low and "intel" in low
                        is_integrated = any(
                            tok in low
                            for tok in ("uhd graphics", "iris", "hd graphics", "radeon(tm) graphics")
                        )
                        has_dedicated = bool(
                            is_nvidia
                            or is_amd_dedicated
                            or is_intel_arc
                            or (vram_mb >= 2048 and not is_integrated)
                        )
                        vendor = "NVIDIA" if is_nvidia else ("AMD" if "amd" in low or "radeon" in low else ("Intel" if "intel" in low else "GPU"))
                        cand = {
                            "has_dedicated_gpu": has_dedicated,
                            "gpu_name": desc_str,
                            "gpu_vendor": vendor,
                            "vram_total_mb": vram_mb,
                            "vram_free_mb": int(vram_mb * 0.85) if has_dedicated else 0,
                        }
                        if best is None or (cand["has_dedicated_gpu"] and not best["has_dedicated_gpu"]) or cand["vram_total_mb"] > best["vram_total_mb"]:
                            best = cand
                except OSError:
                    continue
        return best
    except OSError:
        return None


def get_pc_hardware_profile(force_refresh: bool = False) -> dict:
    """Obtiene el perfil real de CPU, RAM y GPU/VRAM del equipo para diagnóstico de modelos."""
    global _HW_STATIC_CACHE, _HW_FULL_CACHE, _HW_FULL_CACHE_TS

    now = time.monotonic()
    with _HW_CACHE_LOCK:
        if not force_refresh and _HW_FULL_CACHE is not None and (now - _HW_FULL_CACHE_TS) < _HW_CACHE_TTL_SEC:
            return dict(_HW_FULL_CACHE)
        static = dict(_HW_STATIC_CACHE) if (_HW_STATIC_CACHE and not force_refresh) else None

    if static is None:
        cpu_name = _read_cpu_name_windows()
        phys = psutil.cpu_count(logical=False) or 0
        logi = psutil.cpu_count(logical=True) or os.cpu_count() or 4
        if phys <= 0:
            phys = max(1, logi // 2)
        vulkan_ok = _has_vulkan_runtime_windows()
        gpu_reg = _detect_nvidia_gpu() or _detect_registry_gpu_windows() or {
            "has_dedicated_gpu": False,
            "gpu_name": "Gráficos integrados / Sin GPU dedicada",
            "gpu_vendor": "Integrada",
            "vram_total_mb": 0,
            "vram_free_mb": 0,
        }
        static = {
            "cpu_name": cpu_name,
            "cpu_physical_cores": int(phys),
            "cpu_logical_cores": int(logi),
            "vulkan_available": bool(vulkan_ok),
            "gpu_static": gpu_reg,
        }
        with _HW_CACHE_LOCK:
            _HW_STATIC_CACHE = dict(static)

    mem = psutil.virtual_memory()
    ram_total_gb = round(mem.total / (1024 ** 3), 2)
    ram_available_gb = round(mem.available / (1024 ** 3), 2)
    ram_used_gb = round(mem.used / (1024 ** 3), 2)
    usable_ram_gb = round(max(0.0, ram_available_gb - OS_RAM_RESERVE_GB), 2)

    gpu_info = _detect_nvidia_gpu()
    if gpu_info is None:
        gpu_info = dict(static["gpu_static"])

    has_dedicated = bool(gpu_info.get("has_dedicated_gpu"))
    vram_total_mb = int(gpu_info.get("vram_total_mb") or 0)
    vram_free_mb = int(gpu_info.get("vram_free_mb") or 0)
    if has_dedicated and vram_total_mb > 0:
        safe_vram_mb = max(
            0,
            int(
                min(
                    max(0, vram_free_mb - VRAM_SAFETY_RESERVE_MB),
                    int(vram_total_mb * VRAM_SAFE_RATIO),
                )
            ),
        )
    else:
        safe_vram_mb = 0

    profile = {
        "cpu_name": static["cpu_name"],
        "cpu_physical_cores": static["cpu_physical_cores"],
        "cpu_logical_cores": static["cpu_logical_cores"],
        "ram_total_gb": ram_total_gb,
        "ram_available_gb": ram_available_gb,
        "ram_used_gb": ram_used_gb,
        "usable_ram_for_ai_gb": usable_ram_gb,
        "has_dedicated_gpu": has_dedicated,
        "gpu_name": str(gpu_info.get("gpu_name") or "Sin GPU dedicada"),
        "gpu_vendor": str(gpu_info.get("gpu_vendor") or "Integrada"),
        "vram_total_mb": vram_total_mb,
        "vram_free_mb": vram_free_mb,
        "vram_total_gb": round(vram_total_mb / 1024.0, 2) if vram_total_mb else 0.0,
        "vram_free_gb": round(vram_free_mb / 1024.0, 2) if vram_free_mb else 0.0,
        "safe_vram_assignable_mb": safe_vram_mb,
        "safe_vram_assignable_gb": round(safe_vram_mb / 1024.0, 2) if safe_vram_mb else 0.0,
        "vulkan_available": bool(static["vulkan_available"]),
    }

    with _HW_CACHE_LOCK:
        _HW_FULL_CACHE = dict(profile)
        _HW_FULL_CACHE_TS = now
    return profile


def sanitize_local_model_config(raw: dict | None) -> dict:
    """Valida y normaliza la configuración de ejecución de un modelo local."""
    raw = raw if isinstance(raw, dict) else {}
    try:
        ctx_size = int(raw.get("ctx_size", DEFAULT_CTX_SIZE) or DEFAULT_CTX_SIZE)
    except (TypeError, ValueError):
        ctx_size = DEFAULT_CTX_SIZE
    ctx_size = max(MIN_CTX_SIZE, min(MAX_CTX_SIZE, ctx_size))

    use_gpu = bool(raw.get("use_gpu", False))

    try:
        vram_limit_mb = int(raw.get("vram_limit_mb", 0) or 0)
    except (TypeError, ValueError):
        vram_limit_mb = 0
    vram_limit_mb = max(0, min(131072, vram_limit_mb))

    try:
        gpu_layers = int(raw.get("gpu_layers", -1))
    except (TypeError, ValueError):
        gpu_layers = -1
    if gpu_layers < -1:
        gpu_layers = -1
    elif gpu_layers > 200:
        gpu_layers = 200

    try:
        threads = int(raw.get("threads", 0) or 0)
    except (TypeError, ValueError):
        threads = 0
    threads = max(0, min(64, threads))

    try:
        max_tokens = int(raw.get("max_tokens", DEFAULT_MAX_TOKENS) or DEFAULT_MAX_TOKENS)
    except (TypeError, ValueError):
        max_tokens = DEFAULT_MAX_TOKENS
    max_tokens = max(MIN_MAX_TOKENS, min(MAX_MAX_TOKENS, max_tokens))

    return {
        "ctx_size": ctx_size,
        "use_gpu": use_gpu,
        "vram_limit_mb": vram_limit_mb,
        "gpu_layers": gpu_layers,
        "threads": threads,
        "max_tokens": max_tokens,
    }


def _estimate_kv_bytes_per_token(model_info: dict, weights_gb: float) -> tuple[int, int]:
    """Devuelve (kv_bytes_per_token, total_layers)."""
    blocks = int(model_info.get("block_count") or 0)
    kv_heads = int(model_info.get("head_count_kv") or model_info.get("head_count") or 0)
    head_dim = int(model_info.get("head_dim") or 0)
    if blocks > 0 and kv_heads > 0 and head_dim > 0:
        # 2 (K y V) * capas * kv_heads * head_dim * 2 bytes (FP16)
        return 2 * blocks * kv_heads * head_dim * 2, blocks

    params_b = float(model_info.get("params_b_est") or 0.0)
    if params_b <= 0.0 and weights_gb > 0.0:
        params_b = max(0.5, weights_gb / 0.6)

    if params_b <= 1.6:
        est_layers = 24
        est_kv_bytes = 32 * 1024  # ~32 KB/token (ej. Llama 1B / Qwen 1.5B GQA)
    elif params_b <= 4.5:
        est_layers = 36
        est_kv_bytes = 40 * 1024  # ~40 KB/token (ej. Qwen 2.5 3B GQA)
    elif params_b <= 9.0:
        est_layers = 36
        est_kv_bytes = 128 * 1024  # ~128 KB/token (7B-8B)
    else:
        est_layers = 48
        est_kv_bytes = 256 * 1024
    return est_kv_bytes, est_layers


def evaluate_model_compatibility(
    hw: dict,
    model_info: dict,
    user_cfg: dict | None = None,
) -> dict:
    """Evalúa memoria, ventana de tokens recomendada, VRAM y viabilidad frente al PC actual."""
    cfg = sanitize_local_model_config(user_cfg)
    weights_gb = float(model_info.get("file_size_gb") or model_info.get("size_gb") or 1.5)
    if weights_gb <= 0.0:
        weights_gb = 1.5

    kv_bytes_per_token, total_layers = _estimate_kv_bytes_per_token(model_info, weights_gb)
    model_max_ctx = max(1024, int(model_info.get("context_length_max") or 32768))
    ctx_size = min(cfg["ctx_size"], model_max_ctx) if model_max_ctx >= 512 else cfg["ctx_size"]

    kv_cache_gb = (kv_bytes_per_token * ctx_size) / (1024 ** 3)
    compute_overhead_gb = max(0.35, min(1.5, weights_gb * 0.12 + 0.25))
    total_required_gb = round(weights_gb + kv_cache_gb + compute_overhead_gb, 2)

    ram_avail_gb = float(hw.get("ram_available_gb") or 0.0)
    usable_ram_gb = float(hw.get("usable_ram_for_ai_gb") or max(0.0, ram_avail_gb - OS_RAM_RESERVE_GB))
    has_gpu = bool(hw.get("has_dedicated_gpu"))
    vulkan_ok = bool(hw.get("vulkan_available"))
    safe_vram_mb = int(hw.get("safe_vram_assignable_mb") or 0)
    vram_total_mb = int(hw.get("vram_total_mb") or 0)
    phys_cores = int(hw.get("cpu_physical_cores") or 4)
    logi_cores = int(hw.get("cpu_logical_cores") or phys_cores * 2)

    recommended_threads = max(2, min(12, phys_cores or max(2, logi_cores // 2)))
    recommended_use_gpu = bool(has_gpu and safe_vram_mb >= MIN_VRAM_FOR_GPU_MB and vulkan_ok)

    # Presupuesto efectivo de memoria para recomendar contexto máximo
    eff_vram_budget_gb = (safe_vram_mb / 1024.0) if recommended_use_gpu else 0.0
    total_budget_gb = usable_ram_gb + (eff_vram_budget_gb * VRAM_SAFE_RATIO if recommended_use_gpu else 0.0)

    recommended_max_ctx = CTX_STEPS[0]
    for step in CTX_STEPS:
        if step > model_max_ctx:
            break
        req_step = weights_gb + ((kv_bytes_per_token * step) / (1024 ** 3)) + compute_overhead_gb
        if req_step * 1.15 <= total_budget_gb:
            recommended_max_ctx = step

    if total_budget_gb < weights_gb + compute_overhead_gb:
        recommended_max_ctx = 1024

    if recommended_max_ctx >= 8192:
        recommended_ctx = 8192
    elif recommended_max_ctx >= 4096:
        recommended_ctx = 4096
    else:
        recommended_ctx = recommended_max_ctx

    # Cálculo de asignación GPU / RAM para la configuración solicitada
    use_gpu = bool(cfg["use_gpu"] and has_gpu)
    assigned_vram_mb = 0
    if use_gpu:
        requested_vram = cfg["vram_limit_mb"] if cfg["vram_limit_mb"] > 0 else safe_vram_mb
        assigned_vram_mb = max(0, min(requested_vram, vram_total_mb or requested_vram))

    assigned_vram_gb = assigned_vram_mb / 1024.0
    if use_gpu and assigned_vram_gb > 0.25:
        if cfg["gpu_layers"] >= 0:
            gpu_layers_assigned = min(total_layers, cfg["gpu_layers"])
        else:
            # Reservar espacio para overhead de cómputo y KV cache en GPU
            usable_for_weights = max(0.0, assigned_vram_gb - compute_overhead_gb * 0.7 - kv_cache_gb * 0.6)
            ratio = min(1.0, usable_for_weights / max(0.1, weights_gb))
            gpu_layers_assigned = int(math.floor(total_layers * ratio))
        gpu_offload_pct = int(round((gpu_layers_assigned / max(1, total_layers)) * 100))
        vram_for_weights = weights_gb * (gpu_layers_assigned / max(1, total_layers))
        est_vram_gb = round(
            min(assigned_vram_gb, vram_for_weights + (kv_cache_gb + compute_overhead_gb) * (gpu_offload_pct / 100.0)),
            2,
        )
        est_ram_gb = round(max(0.3, total_required_gb - est_vram_gb), 2)
    else:
        gpu_layers_assigned = 0
        gpu_offload_pct = 0
        est_vram_gb = 0.0
        est_ram_gb = total_required_gb

    recommended_vram_mb = min(
        safe_vram_mb,
        int(math.ceil((weights_gb + ((kv_bytes_per_token * recommended_ctx) / (1024 ** 3)) + compute_overhead_gb) * 1024)),
    ) if recommended_use_gpu else 0

    # Clasificación en 4 niveles formales
    risks: list[str] = []
    recommendations: list[str] = []

    if cfg["use_gpu"] and not has_gpu:
        risks.append("Activó aceleración por GPU dedicada, pero el equipo no reporta una GPU dedicada compatible.")
    if use_gpu and not vulkan_ok:
        risks.append("No se detectó vulkan-1.dll en Windows; el motor Vulkan podría fallar al inicializar GPU.")
    if use_gpu and safe_vram_mb > 0 and assigned_vram_mb > safe_vram_mb:
        risks.append(
            f"La VRAM asignada ({assigned_vram_mb} MB) supera el límite seguro libre actual ({safe_vram_mb} MB); puede provocar cierres o intercambio lento a RAM."
        )
    if ctx_size > recommended_max_ctx:
        risks.append(
            f"La ventana de {ctx_size:,} tokens excede el máximo recomendado para su equipo ({recommended_max_ctx:,} tokens)."
        )

    ram_margin = usable_ram_gb - est_ram_gb
    vram_over_limit = use_gpu and (assigned_vram_mb > max(safe_vram_mb, vram_total_mb) or (safe_vram_mb > 0 and assigned_vram_mb > int(safe_vram_mb * 1.15)))

    if ram_margin < -0.3 or est_ram_gb > ram_avail_gb:
        tier = "deficiente"
        tier_label = "Deficiente · Riesgo por no cumplir el mínimo"
        severity = "danger"
        summary = (
            f"El modelo requiere ~{est_ram_gb:.2f} GB en RAM del sistema, superando la memoria disponible segura "
            f"({usable_ram_gb:.2f} GB útiles de {ram_avail_gb:.2f} GB libres). Riesgo alto de paginación extrema, bloqueo o cierre inesperado."
        )
        recommendations.append("Seleccione un modelo más ligero (1B–1.5B) o cierre aplicaciones en segundo plano para liberar RAM.")
        recommendations.append(f"Reduzca la ventana de contexto a {min(2048, recommended_max_ctx):,} tokens.")
    elif ram_margin < 0.8 or vram_over_limit or ctx_size > recommended_max_ctx or (cfg["use_gpu"] and not has_gpu):
        tier = "problemas"
        tier_label = "Limitado · Con problemas"
        severity = "warn"
        summary = (
            f"El equipo puede cargar el modelo (~{total_required_gb:.2f} GB totales), pero opera con margen ajustado o parámetros "
            "por encima de lo óptimo, lo que puede causar latencia elevada o inestabilidad bajo carga."
        )
        if ctx_size > recommended_max_ctx:
            recommendations.append(f"Ajuste la ventana de contexto a {recommended_ctx:,} tokens (máx. recomendado {recommended_max_ctx:,}).")
        if has_gpu and not cfg["use_gpu"] and recommended_use_gpu:
            recommendations.append("Active la aceleración por GPU dedicada para mejorar notablemente la velocidad de respuesta.")
    elif (use_gpu and gpu_offload_pct >= 85 and ram_margin >= 2.0) or (not use_gpu and ram_margin >= 3.5 and phys_cores >= 6):
        tier = "sobrado"
        tier_label = "Óptimo · Sobrado"
        severity = "ok"
        summary = (
            f"Su equipo supera con holgura los requisitos del modelo (~{total_required_gb:.2f} GB requeridos). "
            + (
                f"La GPU puede alojar el {gpu_offload_pct}% de las capas ({gpu_layers_assigned}/{total_layers}) con respuesta fluida."
                if use_gpu and gpu_offload_pct > 0
                else f"La RAM disponible ({ram_avail_gb:.2f} GB) y los {phys_cores} núcleos físicos ofrecen un margen amplio."
            )
        )
        recommendations.append(f"Puede operar cómodamente hasta {recommended_max_ctx:,} tokens de contexto en este equipo.")
    else:
        tier = "justo"
        tier_label = "Suficiente · Justo"
        severity = "info"
        summary = (
            f"El equipo cumple los requisitos para ejecutar este modelo (~{total_required_gb:.2f} GB requeridos), "
            "con un margen moderado de memoria. Se recomienda mantener la configuración sugerida."
        )
        if recommended_use_gpu and not use_gpu:
            recommendations.append("Cuenta con GPU dedicada compatible; puede activarla para acelerar la generación de tokens.")

    if not recommendations:
        recommendations.append("Configuración equilibrada para estabilidad y rendimiento sostenido.")

    return {
        "tier": tier,
        "tier_label": tier_label,
        "severity": severity,
        "summary": summary,
        "risks": risks,
        "recommendations": recommendations,
        "weights_gb": round(weights_gb, 2),
        "kv_cache_gb": round(kv_cache_gb, 2),
        "compute_overhead_gb": round(compute_overhead_gb, 2),
        "total_required_gb": total_required_gb,
        "estimated_ram_usage_gb": est_ram_gb,
        "estimated_vram_usage_gb": est_vram_gb,
        "gpu_layers_assigned": gpu_layers_assigned,
        "total_layers": total_layers,
        "gpu_offload_pct": gpu_offload_pct,
        "assigned_vram_mb": assigned_vram_mb,
        "max_assignable_vram_mb": safe_vram_mb,
        "recommended_vram_mb": recommended_vram_mb,
        "recommended_ctx": recommended_ctx,
        "recommended_max_ctx": recommended_max_ctx,
        "model_max_ctx": model_max_ctx,
        "recommended_use_gpu": recommended_use_gpu,
        "recommended_threads": recommended_threads,
        "effective_config": {
            **cfg,
            "ctx_size": ctx_size,
            "use_gpu": use_gpu,
            "threads_effective": cfg["threads"] if cfg["threads"] > 0 else recommended_threads,
        },
    }
