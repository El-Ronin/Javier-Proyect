import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from plugins.ai_local import (
    DEFAULT_LOCAL_MODEL_ID,
    LOCAL_MODELS,
    LocalLLMManager,
    is_valid_custom_model_id,
)
from plugins.local_hardware import sanitize_local_model_config
from runtime_paths import DEFAULT_API_PROVIDER
from version import GITHUB_REPO_URL
from plugins.files import DEFAULT_MAX_DOWNLOAD_MB, FileShareStore, buscar_archivos
from plugins.media import ajustar_volumen, alternar_reproduccion, cambiar_pista
from plugins.processes import (
    buscar_procesos_por_nombre,
    obtener_top_procesos,
    terminar_proceso_por_nombre,
)
from plugins.system import (
    apagar_equipo,
    bloquear_sesion,
    calcular_segundos_hasta_hora,
    cancelar_apagado_programado,
    mostrar_escritorio,
    obtener_apagado_programado,
    programar_apagado,
    reiniciar_equipo,
    suspender_equipo,
)
from plugins.telemetry import obtener_estado_sistema

GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"
GEMINI_GENERATE_CONTENT_URL_TMPL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

API_PROVIDERS: dict[str, dict] = {
    "gemini": {
        "id": "gemini",
        "short_name": "Gemini",
        "name": "Google Gemini (Gratis — Google AI Studio)",
        "key_url": "https://aistudio.google.com/apikey",
        "models_endpoint": "https://generativelanguage.googleapis.com/v1beta/models",
        "default_model": "gemini-3.8-flash",
        "models": [
            {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash (Recomendado · Gratis)"},
            {"id": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen (Rápido · Gratis)"},
            {"id": "gemini-3.6-flash", "name": "Gemini 3.6 Flash (Estable · Gratis)"},
            {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash-Lite (Ultra ligero · Gratis)"},
            {"id": "gemini-3.1-flash-lite", "name": "Gemini 3.1 Flash-Lite (Ligero · Gratis)"},
            {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash (Estable · Gratis)"},
            {"id": "gemini-2.5-flash-lite", "name": "Gemini 2.5 Flash-Lite (Rápido · Gratis)"},
            {"id": "gemini-4-neon", "name": "Gemini 4 Neon (Avanzado · Plan de pago)"},
            {"id": "gemini-4-argon", "name": "Gemini 4 Argon (Razonamiento · Plan de pago)"},
            {"id": "gemini-4-carbon", "name": "Gemini 4 Carbon (Máximo · Plan de pago)"},
            {"id": "gemini-2.5-pro", "name": "Gemini 2.5 Pro"},
        ],
    },
    "groq": {
        "id": "groq",
        "short_name": "Groq",
        "name": "Groq (Gratis — Ultra rápido)",
        "key_url": "https://console.groq.com/keys",
        "endpoint": "https://api.groq.com/openai/v1/chat/completions",
        "models_endpoint": "https://api.groq.com/openai/v1/models",
        "default_model": "llama-3.3-70b-versatile",
        "models": [
            {"id": "llama-3.3-70b-versatile", "name": "Llama 3.3 70B Versatile"},
            {"id": "llama-3.1-8b-instant", "name": "Llama 3.1 8B Instant"},
            {"id": "qwen/qwen3-32b", "name": "Qwen 3 32B"},
        ],
    },
    "openrouter": {
        "id": "openrouter",
        "short_name": "OpenRouter",
        "name": "OpenRouter (Modelos :free)",
        "key_url": "https://openrouter.ai/keys",
        "endpoint": "https://openrouter.ai/api/v1/chat/completions",
        "models_endpoint": "https://openrouter.ai/api/v1/models",
        "default_model": "openrouter/free",
        "models": [
            {"id": "openrouter/free", "name": "OpenRouter Free Router (Automático)"},
            {"id": "meta-llama/llama-3.3-70b-instruct:free", "name": "Llama 3.3 70B Instruct (:free)"},
            {"id": "qwen/qwen3-4b:free", "name": "Qwen 3 4B (:free)"},
        ],
    },
    "cerebras": {
        "id": "cerebras",
        "short_name": "Cerebras",
        "name": "Cerebras (Gratis — Ultra rápido)",
        "key_url": "https://cloud.cerebras.ai/",
        "endpoint": "https://api.cerebras.ai/v1/chat/completions",
        "models_endpoint": "https://api.cerebras.ai/v1/models",
        "default_model": "llama-3.3-70b",
        "models": [
            {"id": "llama-3.3-70b", "name": "Llama 3.3 70B"},
            {"id": "llama3.1-8b", "name": "Llama 3.1 8B"},
            {"id": "qwen-3-32b", "name": "Qwen 3 32B"},
        ],
    },
    "mistral": {
        "id": "mistral",
        "short_name": "Mistral",
        "name": "Mistral AI (Tier gratuito — La Plateforme)",
        "key_url": "https://console.mistral.ai/api-keys",
        "endpoint": "https://api.mistral.ai/v1/chat/completions",
        "models_endpoint": "https://api.mistral.ai/v1/models",
        "default_model": "mistral-small-latest",
        "models": [
            {"id": "mistral-small-latest", "name": "Mistral Small Latest"},
            {"id": "open-mistral-nemo", "name": "Open Mistral Nemo"},
            {"id": "mistral-medium-latest", "name": "Mistral Medium Latest"},
        ],
    },
    "github": {
        "id": "github",
        "short_name": "GitHub",
        "name": "GitHub Models (Gratis con cuenta GitHub)",
        "key_url": "https://github.com/settings/tokens",
        "endpoint": "https://models.inference.ai.azure.com/chat/completions",
        "default_model": "gpt-4o-mini",
        "models": [
            {"id": "gpt-4o-mini", "name": "GPT-4o mini (GitHub Models)"},
            {"id": "Meta-Llama-3.1-8B-Instruct", "name": "Llama 3.1 8B Instruct"},
            {"id": "Mistral-small", "name": "Mistral Small"},
        ],
    },
    "openai": {
        "id": "openai",
        "short_name": "OpenAI",
        "name": "OpenAI (ChatGPT API)",
        "key_url": "https://platform.openai.com/api-keys",
        "endpoint": "https://api.openai.com/v1/chat/completions",
        "models_endpoint": "https://api.openai.com/v1/models",
        "default_model": "gpt-4.1-mini",
        "models": [
            {"id": "gpt-4.1-mini", "name": "GPT-4.1 mini (Recomendado)"},
            {"id": "gpt-4o-mini", "name": "GPT-4o mini"},
            {"id": "gpt-4.1-nano", "name": "GPT-4.1 nano (Ultra rápido)"},
        ],
    },
    "deepseek": {
        "id": "deepseek",
        "short_name": "DeepSeek",
        "name": "DeepSeek API",
        "key_url": "https://platform.deepseek.com/api_keys",
        "endpoint": "https://api.deepseek.com/chat/completions",
        "models_endpoint": "https://api.deepseek.com/models",
        "default_model": "deepseek-chat",
        "models": [
            {"id": "deepseek-chat", "name": "DeepSeek Chat (V3)"},
            {"id": "deepseek-reasoner", "name": "DeepSeek Reasoner (R1)"},
        ],
    },
}

_SAFE_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{2,120}$")
_ALL_CURATED_MODEL_IDS = {m["id"] for p in API_PROVIDERS.values() for m in p["models"]}
_SKIP_MODEL_KEYWORDS = (
    "embedding",
    "whisper",
    "tts",
    "dall-e",
    "moderation",
    "imagen",
    "veo",
    "aqa",
    "lyria",
    "transcribe",
    "speech",
)
_GEMINI_SKIP_KEYWORDS = _SKIP_MODEL_KEYWORDS + (
    "-image",
    "image-",
    "nano-banana",
    "-live",
    "live-",
    "audio",
    "computer-use",
    "robotics",
    "omni",
    "genie",
    "deep-research",
    "antigravity",
    "learnlm",
    "vision",
    "bisociate",
    "tuning",
)

VALID_MODES = ("local", "api")
VALID_IDLE_MINUTES = (0, 2, 5, 15)

SYSTEM_PROMPT = (
    "Eres J.A.V.I.E.R., el asistente personal inteligente del PC Windows del usuario. "
    "Responde siempre en español claro, directo y amable.\n"
    "Tienes herramientas reales para controlar el equipo y buscar archivos personales del usuario:\n"
    "- buscar_y_enviar_archivo: úsala cuando pidan enviar, pasar o buscar un archivo (ej. 'envíame el documento del escritorio'). "
    "Si se encuentran archivos, menciona sus nombres y dile al usuario que puede descargarlos con la tarjeta adjunta.\n"
    "- listar_procesos: úsala para ver qué apps consumen más RAM/CPU o comprobar el nombre exacto de una app.\n"
    "- cerrar_aplicacion: úsala para solicitar el cierre de una app por su nombre (ej. Chrome, Spotify, Word). Por seguridad, el usuario confirmará en un botón antes de cerrarla.\n"
    "- programar_apagado: úsala cuando pidan apagar, reiniciar o suspender en X minutos o a una hora HH:MM. "
    "Si piden apagar o reiniciar sin especificar tiempo, prográmalo a 1 minuto para que pueda cancelarse si fue un error.\n"
    "- cancelar_apagado: úsala cuando pidan cancelar o abortar un apagado o reinicio programado.\n"
    "- estado_sistema: úsala para consultar CPU, RAM, GPU y si hay un apagado programado.\n"
    "- control_multimedia: úsala para subir/bajar/mutear volumen o pausar/reanudar/cambiar pista.\n"
    "- accion_sistema: úsala para mostrar el escritorio o solicitar bloquear/suspender el equipo (bloquear y suspender requieren confirmación del usuario en pantalla).\n"
    "Reglas importantes:\n"
    "1. Nunca inventes resultados de archivos, procesos ni acciones; ejecuta siempre la herramienta correspondiente.\n"
    "2. Si necesitas ejecutar una herramienta y el entorno no soporta llamadas estructuradas, responde EXCLUSIVAMENTE un JSON así: "
    '{"tool": "nombre_herramienta", "arguments": {...}}.\n'
    "3. Sé conciso (máximo 3-4 frases salvo que enumeres resultados)."
)

TOOL_SCHEMAS: list[dict] = [
    {
        "name": "buscar_y_enviar_archivo",
        "description": "Busca archivos en Escritorio, Documentos, Descargas, Imágenes, Música o Videos y genera enlaces seguros de descarga en el chat.",
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Palabras clave del nombre o descripción del archivo (ej. 'informe mensual', 'contrato', 'presentacion proyecto').",
                },
                "carpeta": {
                    "type": "string",
                    "description": "Carpeta donde buscar: escritorio, documentos, descargas, imagenes, musica, videos o todas.",
                },
                "tipo": {
                    "type": "string",
                    "description": "Tipo o extensión opcional: ppt, pdf, word, excel, imagen, video, audio, zip, txt.",
                },
            },
            "required": ["consulta"],
        },
    },
    {
        "name": "listar_procesos",
        "description": "Lista las aplicaciones activas en el PC ordenadas por RAM o CPU, o filtradas por nombre.",
        "parameters": {
            "type": "object",
            "properties": {
                "ordenar": {
                    "type": "string",
                    "enum": ["ram", "cpu"],
                    "description": "Criterio de ordenamiento.",
                },
                "limite": {
                    "type": "integer",
                    "description": "Cantidad máxima de procesos (1 a 15).",
                },
                "filtro": {
                    "type": "string",
                    "description": "Texto opcional para filtrar procesos por nombre.",
                },
            },
        },
    },
    {
        "name": "cerrar_aplicacion",
        "description": "Cierra o finaliza una aplicación abierta en Windows por su nombre común o de proceso (ej. Chrome, Spotify, notepad.exe).",
        "parameters": {
            "type": "object",
            "properties": {
                "nombre": {
                    "type": "string",
                    "description": "Nombre de la aplicación o proceso a cerrar.",
                },
            },
            "required": ["nombre"],
        },
    },
    {
        "name": "programar_apagado",
        "description": "Programa el apagado, reinicio o suspensión del PC después de N minutos o a una hora HH:MM (24h).",
        "parameters": {
            "type": "object",
            "properties": {
                "minutos": {
                    "type": "number",
                    "description": "Minutos hasta ejecutar la acción (ej. 30 para media hora).",
                },
                "hora": {
                    "type": "string",
                    "description": "Hora objetivo en formato 24h HH:MM (ej. '23:30').",
                },
                "accion": {
                    "type": "string",
                    "enum": ["apagar", "reiniciar", "suspender"],
                    "description": "Acción de energía a programar.",
                },
            },
        },
    },
    {
        "name": "cancelar_apagado",
        "description": "Cancela un apagado, reinicio o suspensión previamente programado.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "estado_sistema",
        "description": "Obtiene CPU, RAM, GPU y estado actual de cualquier apagado programado.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "control_multimedia",
        "description": "Controla volumen o reproducción multimedia en Windows.",
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["subir", "bajar", "mutear", "play_pause", "siguiente", "anterior"],
                },
                "pasos": {
                    "type": "integer",
                    "description": "Veces a repetir subir/bajar volumen (1 a 10).",
                },
            },
            "required": ["accion"],
        },
    },
    {
        "name": "accion_sistema",
        "description": "Ejecuta una acción inmediata de sesión o escritorio: bloquear, suspender o escritorio.",
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["bloquear", "suspender", "escritorio"],
                },
            },
            "required": ["accion"],
        },
    },
]

_GEMINI_TOOLS = [{"type": "function", **t} for t in TOOL_SCHEMAS]
_OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["parameters"],
        },
    }
    for t in TOOL_SCHEMAS
]
_VALID_TOOL_NAMES = {t["name"] for t in TOOL_SCHEMAS}


def mask_api_key(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "•" * len(clean)
    return f"{clean[:4]}••••{clean[-4:]}"


def _es_modelo_valido_para_proveedor(prov: str, model_id: str) -> bool:
    if prov not in API_PROVIDERS:
        return False
    clean = str(model_id or "").strip()
    if not clean or not _SAFE_MODEL_ID_RE.match(clean):
        return False
    valid_models = {m["id"] for m in API_PROVIDERS[prov]["models"]}
    other_provider_models = _ALL_CURATED_MODEL_IDS - valid_models
    return clean not in other_provider_models


def sanitizar_config_asistente(
    raw: dict | None,
    existing_key: str = "",
    existing_keys: dict | None = None,
    existing_models: dict | None = None,
    existing_local_configs: dict | None = None,
) -> dict:
    raw = raw if isinstance(raw, dict) else {}

    modo = str(raw.get("modo", "local") or "local").strip().lower()
    if modo not in VALID_MODES:
        modo = "local"

    modelo_local = str(raw.get("modelo_local", DEFAULT_LOCAL_MODEL_ID) or DEFAULT_LOCAL_MODEL_ID).strip()
    if modelo_local not in LOCAL_MODELS and not is_valid_custom_model_id(modelo_local):
        modelo_local = DEFAULT_LOCAL_MODEL_ID

    sanitized_local_configs: dict[str, dict] = {}
    for source in (existing_local_configs, raw.get("local_model_configs")):
        if isinstance(source, dict):
            for k, v in source.items():
                if isinstance(k, str) and (k in LOCAL_MODELS or is_valid_custom_model_id(k)) and isinstance(v, dict):
                    sanitized_local_configs[k] = sanitize_local_model_config(v)

    try:
        inactividad = int(raw.get("inactividad_min", 5))
    except (TypeError, ValueError):
        inactividad = 5
    if inactividad not in VALID_IDLE_MINUTES:
        inactividad = 5

    proveedor = str(raw.get("proveedor_api", DEFAULT_API_PROVIDER) or DEFAULT_API_PROVIDER).strip().lower()
    if proveedor not in API_PROVIDERS:
        proveedor = DEFAULT_API_PROVIDER

    sanitized_models: dict[str, str] = {}
    for source in (existing_models, raw.get("api_models")):
        if isinstance(source, dict):
            for k, v in source.items():
                if k in API_PROVIDERS and isinstance(v, str) and _es_modelo_valido_para_proveedor(k, v):
                    sanitized_models[k] = v.strip()

    provider_info = API_PROVIDERS[proveedor]
    raw_modelo = str(raw.get("modelo_api", "") or "").strip()
    if _es_modelo_valido_para_proveedor(proveedor, raw_modelo):
        modelo_api = raw_modelo
    else:
        modelo_api = sanitized_models.get(proveedor) or provider_info["default_model"]
    sanitized_models[proveedor] = modelo_api

    sanitized_keys: dict[str, str] = {}
    if isinstance(existing_keys, dict):
        for k, v in existing_keys.items():
            if k in API_PROVIDERS and isinstance(v, str) and v.strip():
                sanitized_keys[k] = v.strip()

    raw_keys = raw.get("api_keys")
    if isinstance(raw_keys, dict):
        for k, v in raw_keys.items():
            if k in API_PROVIDERS and isinstance(v, str):
                clean_v = v.strip()
                if clean_v:
                    sanitized_keys[k] = clean_v
                else:
                    sanitized_keys.pop(k, None)

    if existing_keys is None:
        fallback_for_provider = sanitized_keys.get(proveedor) or (existing_key or "").strip()
    else:
        fallback_for_provider = sanitized_keys.get(proveedor, "")

    if raw.get("clear_api_key"):
        api_key = ""
        sanitized_keys.pop(proveedor, None)
    elif "api_key" in raw and str(raw.get("api_key") or "").strip():
        api_key = str(raw.get("api_key")).strip()
        sanitized_keys[proveedor] = api_key
    elif "api_key" in raw and not fallback_for_provider:
        api_key = ""
    else:
        api_key = fallback_for_provider
        if api_key:
            sanitized_keys[proveedor] = api_key

    try:
        max_archivo_mb = int(raw.get("max_archivo_mb", DEFAULT_MAX_DOWNLOAD_MB))
    except (TypeError, ValueError):
        max_archivo_mb = DEFAULT_MAX_DOWNLOAD_MB
    max_archivo_mb = max(10, min(500, max_archivo_mb))

    return {
        "activo": bool(raw.get("activo", True)),
        "modo": modo,
        "modelo_local": modelo_local,
        "inactividad_min": inactividad,
        "proveedor_api": proveedor,
        "modelo_api": modelo_api,
        "api_key": api_key,
        "api_keys": sanitized_keys,
        "api_models": sanitized_models,
        "max_archivo_mb": max_archivo_mb,
        "local_model_configs": sanitized_local_configs,
    }


class PendingActionStore:
    """Almacén temporal de confirmaciones de acciones destructivas (un solo uso, ligado a sesión)."""

    def __init__(self, ttl_seconds: int = 120, max_entries: int = 100):
        self.ttl_seconds = int(ttl_seconds)
        self.max_entries = int(max_entries)
        self._lock = threading.Lock()
        self._entries: dict[str, dict] = {}

    def _prune_locked(self, now: float) -> int:
        expired = [k for k, v in self._entries.items() if v["expires_at"] <= now]
        for k in expired:
            self._entries.pop(k, None)
        removed = len(expired)
        while len(self._entries) >= self.max_entries:
            oldest_key = min(self._entries, key=lambda k: self._entries[k]["created_at"])
            self._entries.pop(oldest_key, None)
            removed += 1
        return removed

    def prune(self) -> int:
        now = time.monotonic()
        with self._lock:
            return self._prune_locked(now)

    def register(
        self,
        session_id: str,
        kind: str,
        payload: dict,
        title: str,
        detail: str = "",
    ) -> dict:
        now = time.monotonic()
        token = secrets.token_urlsafe(20)
        entry = {
            "session_id": str(session_id or ""),
            "kind": kind,
            "payload": dict(payload or {}),
            "created_at": now,
            "expires_at": now + self.ttl_seconds,
        }
        with self._lock:
            self._prune_locked(now)
            self._entries[token] = entry

        return {
            "type": "confirm_action",
            "token": token,
            "title": title,
            "detail": detail,
            "confirm_label": "Confirmar",
            "cancel_label": "Cancelar",
        }

    def consume(self, token: str, session_id: str) -> dict | None:
        if not token or not isinstance(token, str):
            return None
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.get(token)
            if not entry:
                return None
            if not secrets.compare_digest(entry["session_id"], str(session_id or "")):
                return None
            return self._entries.pop(token, None)


def _extract_inline_tool_call(text: str) -> tuple[str, dict] | None:
    """Extrae {"tool": ..., "arguments": ...} cuando un modelo pequeño lo devuelve en texto."""
    if not text or not isinstance(text, str):
        return None
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL | re.IGNORECASE)
    candidate = fence.group(1) if fence else stripped
    if "{" not in candidate or "}" not in candidate:
        return None

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end <= start:
        return None
    snippet = candidate[start : end + 1]
    try:
        obj = json.loads(snippet)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None

    tool_name = obj.get("tool") or obj.get("name")
    if not isinstance(tool_name, str) or tool_name not in _VALID_TOOL_NAMES:
        return None
    args = obj.get("arguments")
    if args is None:
        args = obj.get("params") or {}
    if not isinstance(args, dict):
        args = {}
    return tool_name, args


def _execute_tool(
    name: str,
    args: dict | None,
    file_store: FileShareStore,
    pending_actions: PendingActionStore | None = None,
    session_id: str = "",
    max_file_bytes: int | None = None,
) -> tuple[dict, list[dict], list[dict]]:
    """Ejecuta una herramienta del asistente y devuelve (resultado_json, attachments, ui_actions)."""
    args = args if isinstance(args, dict) else {}
    attachments: list[dict] = []
    actions: list[dict] = []

    if name == "buscar_y_enviar_archivo":
        consulta = str(args.get("consulta", "") or "").strip()
        carpeta = str(args.get("carpeta", "todas") or "todas").strip()
        tipo = str(args.get("tipo", "") or "").strip()
        if not consulta and not tipo:
            return {"ok": False, "error": "Indica al menos un nombre o tipo de archivo."}, [], []

        encontrados = buscar_archivos(
            consulta=consulta,
            carpeta=carpeta,
            tipo=tipo,
            limite=5,
            max_bytes=max_file_bytes,
        )
        if not encontrados:
            return {
                "ok": True,
                "encontrados": 0,
                "mensaje": "No se encontraron archivos que coincidan en las carpetas personales.",
            }, [], []

        public_list = []
        oversized_list = []
        for item in encontrados:
            if item.get("demasiado_grande"):
                oversized_list.append(
                    {
                        "nombre": item["nombre"],
                        "carpeta": item["carpeta"],
                        "tamano": item["tamano_texto"],
                    }
                )
                continue
            shared = file_store.register(item)
            attachments.append(shared)
            public_list.append(
                {
                    "nombre": shared["nombre"],
                    "carpeta": shared["carpeta"],
                    "tamano": shared["tamano_texto"],
                    "ruta_relativa": item.get("ruta_relativa", shared["nombre"]),
                }
            )
        limit_mb = int((max_file_bytes or (DEFAULT_MAX_DOWNLOAD_MB * 1024 * 1024)) // (1024 * 1024))
        return {
            "ok": True,
            "encontrados": len(public_list),
            "archivos": public_list,
            "omitidos_por_tamano": oversized_list,
            "limite_mb": limit_mb,
        }, attachments, actions

    if name == "listar_procesos":
        filtro = str(args.get("filtro", "") or "").strip()
        ordenar = str(args.get("ordenar", "ram") or "ram").strip().lower()
        try:
            limite = max(1, min(15, int(args.get("limite", 8) or 8)))
        except (TypeError, ValueError):
            limite = 8
        if filtro:
            matches = buscar_procesos_por_nombre(filtro, limite=limite)
            return {"ok": True, "procesos": matches}, [], []
        ok, res = obtener_top_procesos(ordenar_por=ordenar, limite=limite)
        return {"ok": ok, "procesos": res if ok else [], "detalle": "" if ok else str(res)}, [], []

    if name == "cerrar_aplicacion":
        nombre = str(args.get("nombre", "") or "").strip()
        if not nombre:
            return {"ok": False, "error": "Falta el nombre de la aplicación."}, [], []

        matches = buscar_procesos_por_nombre(nombre, limite=5)
        if not matches:
            return {
                "ok": False,
                "mensaje": f"No encontré ninguna aplicación activa llamada '{nombre}'.",
            }, [], []

        top = matches[0]
        if len(matches) > 1 and top["puntaje"] < 90.0 and (top["puntaje"] - matches[1]["puntaje"]) < 10.0:
            return {
                "ok": False,
                "ambiguo": True,
                "candidatos": [m["nombre"] for m in matches],
                "mensaje": "Hay varias aplicaciones parecidas activas. Confirma cuál cerrar.",
            }, [], []

        if pending_actions is not None:
            confirm_act = pending_actions.register(
                session_id=session_id,
                kind="close_app",
                payload={"nombre": top["nombre"]},
                title=f"¿Cerrar {top['nombre']}?",
                detail=f"{top['instancias']} proceso(s) · {top['ram_mb']} MB RAM",
            )
            actions.append(confirm_act)
            return {
                "ok": True,
                "requiere_confirmacion": True,
                "aplicacion": top["nombre"],
                "mensaje": f"Se solicita confirmación en pantalla para cerrar '{top['nombre']}'.",
            }, [], actions

        ok, msg = terminar_proceso_por_nombre(top["nombre"])
        return {"ok": ok, "aplicacion": top["nombre"], "mensaje": msg}, [], []

    if name == "programar_apagado":
        accion = str(args.get("accion", "apagar") or "apagar").strip().lower()
        minutos = args.get("minutos")
        hora = args.get("hora")

        segundos = None
        if hora:
            segundos = calcular_segundos_hasta_hora(str(hora))
            if segundos is None:
                return {"ok": False, "mensaje": f"La hora '{hora}' no es válida. Usa formato HH:MM (24h)."}, [], []
        elif minutos is not None:
            try:
                segundos = int(round(float(minutos) * 60))
            except (TypeError, ValueError):
                return {"ok": False, "mensaje": "La cantidad de minutos no es válida."}, [], []
        else:
            return {"ok": False, "mensaje": "Indica los minutos o una hora HH:MM."}, [], []

        ok, msg, estado = programar_apagado(segundos, accion=accion)
        if ok:
            actions.append({"type": "cancel_shutdown", "label": "Cancelar apagado"})
        return {"ok": ok, "mensaje": msg, "estado": estado}, [], actions

    if name == "cancelar_apagado":
        ok, msg = cancelar_apagado_programado()
        return {"ok": ok, "mensaje": msg, "estado": obtener_apagado_programado()}, [], []

    if name == "estado_sistema":
        ok, datos = obtener_estado_sistema()
        return {
            "ok": ok,
            "telemetria": datos if ok else {},
            "apagado_programado": obtener_apagado_programado(),
        }, [], []

    if name == "control_multimedia":
        accion = str(args.get("accion", "") or "").strip().lower()
        try:
            pasos = max(1, min(10, int(args.get("pasos", 1) or 1)))
        except (TypeError, ValueError):
            pasos = 1

        if accion in ("subir", "bajar"):
            ok, msg = True, ""
            for _ in range(pasos):
                ok, msg = ajustar_volumen(accion)
            return {"ok": ok, "mensaje": msg}, [], []
        if accion == "mutear":
            ok, msg = ajustar_volumen("mutear")
            return {"ok": ok, "mensaje": msg}, [], []
        if accion == "play_pause":
            ok, msg = alternar_reproduccion()
            return {"ok": ok, "mensaje": msg}, [], []
        if accion == "siguiente":
            ok, msg = cambiar_pista(siguiente=True)
            return {"ok": ok, "mensaje": msg}, [], []
        if accion == "anterior":
            ok, msg = cambiar_pista(siguiente=False)
            return {"ok": ok, "mensaje": msg}, [], []
        return {"ok": False, "mensaje": "Acción multimedia no válida."}, [], []

    if name == "accion_sistema":
        accion = str(args.get("accion", "") or "").strip().lower()
        if accion == "escritorio":
            ok, msg = mostrar_escritorio()
            return {"ok": ok, "mensaje": msg}, [], []
        if accion in ("bloquear", "suspender", "apagar", "reiniciar"):
            etiquetas = {
                "bloquear": "bloquear la sesión",
                "suspender": "suspender el PC",
                "apagar": "apagar el PC",
                "reiniciar": "reiniciar el PC",
            }
            if pending_actions is not None:
                confirm_act = pending_actions.register(
                    session_id=session_id,
                    kind="system_action",
                    payload={"accion": accion},
                    title=f"¿Confirmar {etiquetas[accion]}?",
                    detail="Acción del sistema — requiere tu confirmación explícita.",
                )
                actions.append(confirm_act)
                return {
                    "ok": True,
                    "requiere_confirmacion": True,
                    "accion": accion,
                    "mensaje": f"Se solicita confirmación en pantalla para {etiquetas[accion]}.",
                }, [], actions
            mapa = {
                "bloquear": bloquear_sesion,
                "suspender": suspender_equipo,
                "apagar": apagar_equipo,
                "reiniciar": reiniciar_equipo,
            }
            ok, msg = mapa[accion]()
            return {"ok": ok, "mensaje": msg}, [], []
        return {"ok": False, "mensaje": "Acción de sistema no válida."}, [], []

    return {"ok": False, "error": f"Herramienta desconocida: {name}"}, [], []


def _read_http_error_detail(exc: urllib.error.HTTPError) -> str:
    cached = getattr(exc, "_javier_detail", None)
    if cached is not None:
        return cached
    detail = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            err_obj = parsed.get("error")
            if isinstance(err_obj, dict):
                detail = str(err_obj.get("message") or "")
            elif isinstance(err_obj, str):
                detail = err_obj
        if not detail and raw.strip():
            detail = raw.strip()[:260]
    except Exception:
        pass
    try:
        setattr(exc, "_javier_detail", detail)
    except Exception:
        pass
    return detail


def _format_http_error(provider: str, exc: urllib.error.HTTPError, model: str = "") -> str:
    code = exc.code
    detail = _read_http_error_detail(exc)

    if code in (401, 403):
        return f"API key inválida o sin permisos en {provider}. Revisa la clave en Ajustes → Asistente IA."
    if code == 404:
        target = f" '{model}'" if model else ""
        return (
            f"El modelo{target} no está disponible o fue retirado en {provider} (404). "
            "Pulsa 'Cargar de la API' para elegir un modelo vigente."
        )
    if code == 429:
        low_d = detail.lower()
        if "limit: 0" in low_d or "free_tier" in low_d or "quota" in low_d:
            target = f" '{model}'" if model else ""
            return (
                f"El modelo{target} en {provider} no tiene cuota gratuita disponible o superó el límite (429). "
                "Prueba con Gemini 3.8 Flash o Gemini 2.5 Flash."
            )
        return f"Límite gratuito temporal alcanzado en {provider} (429). Intenta en unos segundos."
    if code == 503:
        target = f" en {model}" if model else ""
        return (
            f"{provider} reporta alta demanda temporal (503){target}. "
            "Reintenta en unos segundos o cambia a otro modelo (ej. Gemini 3.8 Flash o Gemini 2.5 Flash)."
        )
    if code == 400 and detail:
        return f"Solicitud rechazada por {provider}: {detail}"
    return f"Error HTTP {code} de {provider}{': ' + detail if detail else ''}"


def _gemini_post(api_key: str, body: dict, timeout: int = 45) -> dict:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        GEMINI_INTERACTIONS_URL,
        data=data,
        method="POST",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _gemini_post_with_retry(api_key: str, body: dict, timeout: int = 45) -> dict:
    for attempt in range(3):
        try:
            return _gemini_post(api_key, body, timeout=timeout)
        except urllib.error.HTTPError as exc:
            _read_http_error_detail(exc)
            if exc.code in (502, 503, 504) and attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise
    raise RuntimeError("No se pudo completar la solicitud con Gemini.")


def _should_fallback_to_generate_content(exc: Exception) -> bool:
    if not isinstance(exc, urllib.error.HTTPError):
        return False
    _read_http_error_detail(exc)
    return exc.code in (400, 404, 501)


def _gemini_generate_content_post(api_key: str, model: str, body: dict, timeout: int = 45) -> dict:
    safe_model = urllib.parse.quote((model or "").strip(), safe="._-")
    url = GEMINI_GENERATE_CONTENT_URL_TMPL.format(model=safe_model)
    data = json.dumps(body).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            _read_http_error_detail(exc)
            if exc.code in (502, 503, 504) and attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise
    raise RuntimeError("No se pudo completar la solicitud con Gemini.")


def _extract_generate_content_text(parts: list[dict]) -> str:
    chunks: list[str] = []
    for part in parts or []:
        if not isinstance(part, dict):
            continue
        if part.get("thought"):
            continue
        txt = part.get("text")
        if isinstance(txt, str) and txt:
            chunks.append(txt)
    return "\n".join(chunks).strip()


def _gemini_model_sort_key(model_id: str) -> tuple:
    low = model_id.lower()
    if low.startswith("gemini-4"):
        gen_rank = 0
    elif low.startswith("gemini-3.8"):
        gen_rank = 1
    elif low.startswith("gemini-3.6"):
        gen_rank = 2
    elif low.startswith("gemini-3.5"):
        gen_rank = 3
    elif low.startswith("gemini-3.1"):
        gen_rank = 4
    elif low.startswith("gemini-3"):
        gen_rank = 5
    elif low.startswith("gemini-2.5"):
        gen_rank = 6
    elif low.startswith("gemini-2.0") or low.startswith("gemini-2"):
        gen_rank = 7
    elif low.startswith("gemma-4"):
        gen_rank = 8
    elif low.startswith("gemma-3"):
        gen_rank = 9
    else:
        gen_rank = 10

    tier_rank = 2
    if "hydrogen" in low or "flash-lite" in low:
        tier_rank = 0
    elif "flash" in low or "argon" in low:
        tier_rank = 1
    elif "neon" in low or "pro" in low or "carbon" in low:
        tier_rank = 3

    return (gen_rank, tier_rank, low)


def _extract_gemini_text(steps: list[dict]) -> str:
    chunks: list[str] = []
    for step in reversed(steps or []):
        if step.get("type") == "model_output":
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                    chunks.append(part["text"])
            if chunks:
                break
        elif step.get("type") not in ("thought",):
            break
    chunks.reverse()
    return "\n".join(chunks).strip()


def _openai_post(endpoint: str, api_key: str, body: dict, provider_id: str, timeout: int = 45) -> dict:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if provider_id == "openrouter":
        headers["HTTP-Referer"] = GITHUB_REPO_URL
        headers["X-Title"] = "J.A.V.I.E.R."

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class AssistantManager:
    """Orquesta el chat del Asistente J.A.V.I.E.R. entre modelo local 1B-3B y APIs gratuitas."""

    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger("javier.assistant")
        self.local_llm = LocalLLMManager(self.logger)
        self.file_store = FileShareStore()
        self.pending_actions = PendingActionStore()
        self._sessions_lock = threading.Lock()
        self._sessions: dict[str, list[dict]] = {}

    def resolve_pending_action(self, session_id: str, token: str, decision: str) -> dict:
        entry = self.pending_actions.consume(token, session_id)
        if not entry:
            return {"status": "error", "detalle": "Confirmación expirada o no válida."}

        clean_decision = str(decision or "").strip().lower()
        if clean_decision != "confirm":
            return {"status": "ok", "cancelled": True, "detalle": "Acción cancelada."}

        kind = entry.get("kind")
        payload = entry.get("payload") or {}
        if kind == "close_app":
            nombre = str(payload.get("nombre") or "")
            ok, msg = terminar_proceso_por_nombre(nombre)
            return {
                "status": "ok" if ok else "error",
                "executed": True,
                "kind": kind,
                "detalle": msg,
            }
        if kind == "system_action":
            accion = str(payload.get("accion") or "").lower()
            mapa = {
                "bloquear": bloquear_sesion,
                "suspender": suspender_equipo,
                "apagar": apagar_equipo,
                "reiniciar": reiniciar_equipo,
            }
            fn = mapa.get(accion)
            if not fn:
                return {"status": "error", "detalle": "Acción de sistema no válida."}
            ok, msg = fn()
            return {
                "status": "ok" if ok else "error",
                "executed": True,
                "kind": kind,
                "detalle": msg,
            }
        return {"status": "error", "detalle": "Tipo de acción desconocido."}

    def clear_session(self, session_id: str | None) -> None:
        if not session_id:
            return
        with self._sessions_lock:
            self._sessions.pop(session_id, None)

    def _get_history(self, session_id: str) -> list[dict]:
        with self._sessions_lock:
            return list(self._sessions.get(session_id, []))

    def _save_turn(self, session_id: str, user_msg: str, reply_msg: str) -> None:
        with self._sessions_lock:
            hist = self._sessions.setdefault(session_id, [])
            hist.append({"role": "user", "content": user_msg})
            hist.append({"role": "assistant", "content": reply_msg})
            if len(hist) > 24:
                self._sessions[session_id] = hist[-24:]

    def get_public_status(
        self, raw_cfg: dict | None, include_local_paths: bool = False
    ) -> dict:
        self.file_store.prune()
        self.pending_actions.prune()
        raw_dict = raw_cfg if isinstance(raw_cfg, dict) else {}
        cfg = sanitizar_config_asistente(
            raw_dict,
            existing_key=str(raw_dict.get("api_key", "") or ""),
            existing_keys=raw_dict.get("api_keys") if isinstance(raw_dict.get("api_keys"), dict) else None,
            existing_models=raw_dict.get("api_models") if isinstance(raw_dict.get("api_models"), dict) else None,
            existing_local_configs=raw_dict.get("local_model_configs") if isinstance(raw_dict.get("local_model_configs"), dict) else None,
        )
        local_state = self.local_llm.get_state(
            cfg["modelo_local"],
            model_configs=cfg["local_model_configs"],
            include_local_paths=include_local_paths,
        )
        provider_info = API_PROVIDERS[cfg["proveedor_api"]]
        has_key = bool(cfg["api_key"])
        api_keys = cfg.get("api_keys") or {}
        api_models = cfg.get("api_models") or {}

        if not cfg["activo"]:
            engine_label = "Desactivado"
            ready = False
        elif cfg["modo"] == "local":
            if cfg["modelo_local"] in LOCAL_MODELS:
                model_meta = LOCAL_MODELS[cfg["modelo_local"]]
                engine_label = f"Local · {model_meta.get('id', cfg['modelo_local'])}"
            else:
                short_custom = cfg["modelo_local"].split(":", 1)[-1]
                engine_label = f"Local · {short_custom}"
            ready = bool(local_state.get("selected_ready"))
        else:
            engine_label = f"API · {provider_info.get('short_name', provider_info['id'].capitalize())} ({cfg['modelo_api']})"
            ready = has_key

        providers_public = []
        for p in API_PROVIDERS.values():
            pkey = api_keys.get(p["id"], "")
            if not pkey and p["id"] == cfg["proveedor_api"]:
                pkey = cfg["api_key"]
            saved_model = api_models.get(p["id"]) or (
                cfg["modelo_api"] if p["id"] == cfg["proveedor_api"] else p["default_model"]
            )
            providers_public.append(
                {
                    "id": p["id"],
                    "short_name": p.get("short_name", p["id"].capitalize()),
                    "name": p["name"],
                    "key_url": p["key_url"],
                    "default_model": p["default_model"],
                    "saved_model": saved_model,
                    "models": p["models"],
                    "has_key": bool(pkey),
                    "key_masked": mask_api_key(pkey),
                }
            )

        return {
            "activo": cfg["activo"],
            "modo": cfg["modo"],
            "modelo_local": cfg["modelo_local"],
            "inactividad_min": cfg["inactividad_min"],
            "proveedor_api": cfg["proveedor_api"],
            "modelo_api": cfg["modelo_api"],
            "has_api_key": has_key,
            "api_key_masked": mask_api_key(cfg["api_key"]),
            "saved_providers": [p["id"] for p in providers_public if p["has_key"]],
            "max_archivo_mb": cfg["max_archivo_mb"],
            "local_model_configs": cfg["local_model_configs"],
            "default_local_model": DEFAULT_LOCAL_MODEL_ID,
            "default_api_provider": DEFAULT_API_PROVIDER,
            "ready": ready,
            "engine_label": engine_label,
            "local": local_state,
            "providers": providers_public,
            "apagado_programado": obtener_apagado_programado(),
        }

    def fetch_provider_models(self, provider: str, api_key: str) -> dict:
        prov = (provider or DEFAULT_API_PROVIDER).strip().lower()
        if prov not in API_PROVIDERS:
            return {"ok": False, "live": False, "models": [], "message": "Proveedor de API no válido."}
        prov_info = API_PROVIDERS[prov]
        base_models = [dict(m) for m in prov_info["models"]]
        key = (api_key or "").strip()
        if not key:
            return {
                "ok": False,
                "live": False,
                "models": base_models,
                "default_model": prov_info["default_model"],
                "message": "Ingresa tu API key primero.",
            }

        models_url = prov_info.get("models_endpoint")
        if not models_url:
            return {
                "ok": True,
                "live": False,
                "models": base_models,
                "default_model": prov_info["default_model"],
                "message": "Lista recomendada cargada.",
            }

        headers = {"Accept": "application/json"}
        if prov == "gemini":
            headers["x-goog-api-key"] = key
        else:
            headers["Authorization"] = f"Bearer {key}"
            if prov == "openrouter":
                headers["HTTP-Referer"] = GITHUB_REPO_URL
                headers["X-Title"] = "J.A.V.I.E.R."

        try:
            req = urllib.request.Request(models_url, method="GET", headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "live": False,
                "models": base_models,
                "default_model": prov_info["default_model"],
                "message": _format_http_error(prov_info["name"], exc),
            }
        except Exception as exc:
            return {
                "ok": False,
                "live": False,
                "models": base_models,
                "default_model": prov_info["default_model"],
                "message": f"No se pudo consultar modelos de {prov_info['name']}: {exc}",
            }

        discovered: list[str] = []
        if prov == "gemini":
            for item in payload.get("models") or []:
                methods = item.get("supportedGenerationMethods") or []
                if methods and "generateContent" not in methods:
                    continue
                raw_name = str(item.get("name") or "")
                mid = raw_name.split("/", 1)[1] if raw_name.startswith("models/") else raw_name
                if mid:
                    discovered.append(mid)
        else:
            for item in payload.get("data") or []:
                if isinstance(item, dict) and item.get("id"):
                    discovered.append(str(item["id"]).strip())

        curated_ids = {m["id"] for m in base_models}
        skip_keywords = _GEMINI_SKIP_KEYWORDS if prov == "gemini" else _SKIP_MODEL_KEYWORDS
        extras: list[str] = []
        seen = set(curated_ids)
        for mid in discovered:
            if not mid or mid in seen or not _SAFE_MODEL_ID_RE.match(mid):
                continue
            low = mid.lower()
            if any(skip in low for skip in skip_keywords):
                continue
            seen.add(mid)
            extras.append(mid)

        if prov == "openrouter":
            extras.sort(key=lambda x: (0 if x.endswith(":free") else 1, x))
            extra_limit = 30
        elif prov == "gemini":
            extras.sort(key=_gemini_model_sort_key)
            extra_limit = 40
        else:
            extras.sort()
            extra_limit = 25

        merged = list(base_models)
        for mid in extras[:extra_limit]:
            merged.append({"id": mid, "name": mid})

        return {
            "ok": True,
            "live": True,
            "models": merged,
            "default_model": prov_info["default_model"],
            "message": f"Se cargaron {len(merged)} modelos disponibles.",
        }

    def test_api_connection(self, provider: str, api_key: str, model: str) -> dict:
        prov = (provider or DEFAULT_API_PROVIDER).strip().lower()
        if prov not in API_PROVIDERS:
            return {"ok": False, "message": "Proveedor de API no válido."}
        key = (api_key or "").strip()
        if not key:
            return {"ok": False, "message": "Ingresa tu API key primero."}

        prov_info = API_PROVIDERS[prov]
        selected_model = (model or "").strip()
        if not selected_model or not _SAFE_MODEL_ID_RE.match(selected_model):
            selected_model = prov_info["default_model"]

        try:
            if prov == "gemini":
                try:
                    resp = _gemini_post_with_retry(
                        key,
                        {
                            "model": selected_model,
                            "store": False,
                            "input": "Responde únicamente: OK",
                        },
                        timeout=20,
                    )
                    txt = _extract_gemini_text(resp.get("steps") or [])
                    if not txt and not resp.get("id"):
                        return {"ok": False, "message": "Gemini respondió sin contenido válido."}
                    return {"ok": True, "message": f"Conexión verificada con {selected_model}."}
                except urllib.error.HTTPError as exc:
                    if not _should_fallback_to_generate_content(exc):
                        raise
                    gc_resp = _gemini_generate_content_post(
                        key,
                        selected_model,
                        {
                            "contents": [{"role": "user", "parts": [{"text": "Responde únicamente: OK"}]}],
                            "generationConfig": {"maxOutputTokens": 24, "temperature": 0},
                        },
                        timeout=20,
                    )
                    cands = gc_resp.get("candidates") or []
                    if not cands:
                        return {"ok": False, "message": "Gemini respondió sin contenido válido."}
                    return {"ok": True, "message": f"Conexión verificada con {selected_model}."}

            resp = _openai_post(
                prov_info["endpoint"],
                key,
                {
                    "model": selected_model,
                    "messages": [{"role": "user", "content": "Responde únicamente: OK"}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
                provider_id=prov,
                timeout=20,
            )
            choices = resp.get("choices") or []
            if not choices:
                return {"ok": False, "message": f"{prov_info['name']} no devolvió respuesta."}
            return {"ok": True, "message": f"Conexión verificada con {selected_model}."}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "message": _format_http_error(prov_info["name"], exc, model=selected_model)}
        except Exception as exc:
            return {"ok": False, "message": f"No se pudo conectar con {prov_info['name']}: {exc}"}

    def _run_gemini_generate_content(
        self,
        api_key: str,
        model: str,
        history: list[dict],
        user_message: str,
        session_id: str = "",
        max_file_bytes: int | None = None,
    ) -> tuple[str, list[dict], list[dict], list[str]]:
        contents: list[dict] = []
        for msg in history:
            role = "user" if msg["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})
        contents.append({"role": "user", "parts": [{"text": user_message}]})

        attachments: list[dict] = []
        actions: list[dict] = []
        tools_used: list[str] = []
        use_system_and_tools = True

        for _ in range(4):
            if use_system_and_tools:
                req_body: dict = {
                    "contents": list(contents),
                    "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "tools": [{"functionDeclarations": TOOL_SCHEMAS}],
                }
            else:
                inline_contents = json.loads(json.dumps(contents))
                if inline_contents and inline_contents[0].get("role") == "user":
                    first_parts = inline_contents[0].get("parts") or []
                    if first_parts and isinstance(first_parts[0], dict) and "text" in first_parts[0]:
                        first_parts[0]["text"] = f"{SYSTEM_PROMPT}\n\nUsuario: {first_parts[0]['text']}"
                req_body = {"contents": inline_contents}

            try:
                resp = _gemini_generate_content_post(api_key, model, req_body, timeout=50)
            except urllib.error.HTTPError as exc:
                _read_http_error_detail(exc)
                if use_system_and_tools and exc.code == 400:
                    use_system_and_tools = False
                    inline_contents = json.loads(json.dumps(contents))
                    if inline_contents and inline_contents[0].get("role") == "user":
                        first_parts = inline_contents[0].get("parts") or []
                        if first_parts and isinstance(first_parts[0], dict) and "text" in first_parts[0]:
                            first_parts[0]["text"] = f"{SYSTEM_PROMPT}\n\nUsuario: {first_parts[0]['text']}"
                    resp = _gemini_generate_content_post(
                        api_key,
                        model,
                        {"contents": inline_contents},
                        timeout=50,
                    )
                else:
                    raise

            candidates = resp.get("candidates") or []
            if not candidates:
                return "No obtuve respuesta del modelo.", attachments, actions, tools_used

            model_content = candidates[0].get("content") or {}
            parts = model_content.get("parts") or []
            fn_calls = [p.get("functionCall") for p in parts if isinstance(p, dict) and p.get("functionCall")]

            if fn_calls:
                contents.append({"role": "model", "parts": parts})
                response_parts: list[dict] = []
                for fc in fn_calls:
                    tname = str(fc.get("name") or "")
                    targs = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    tools_used.append(tname)
                    result, new_atts, new_acts = _execute_tool(
                        tname,
                        targs,
                        self.file_store,
                        pending_actions=self.pending_actions,
                        session_id=session_id,
                        max_file_bytes=max_file_bytes,
                    )
                    attachments.extend(new_atts)
                    actions.extend(new_acts)
                    response_parts.append(
                        {
                            "functionResponse": {
                                "name": tname,
                                "response": {"result": result},
                            }
                        }
                    )
                contents.append({"role": "user", "parts": response_parts})
                continue

            reply_text = _extract_generate_content_text(parts)
            inline = _extract_inline_tool_call(reply_text)
            if inline:
                tname, targs = inline
                tools_used.append(tname)
                result, new_atts, new_acts = _execute_tool(
                    tname,
                    targs,
                    self.file_store,
                    pending_actions=self.pending_actions,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
                attachments.extend(new_atts)
                actions.extend(new_acts)
                contents.append({"role": "model", "parts": [{"text": reply_text}]})
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "text": (
                                    f"Resultado de la herramienta '{tname}': "
                                    f"{json.dumps(result, ensure_ascii=False)}. "
                                    "Ahora responde al usuario de forma breve y clara en español."
                                )
                            }
                        ],
                    }
                )
                continue

            return reply_text or "Listo.", attachments, actions, tools_used

        return "Completé las acciones solicitadas.", attachments, actions, tools_used

    def _run_gemini(
        self,
        api_key: str,
        model: str,
        history: list[dict],
        user_message: str,
        session_id: str = "",
        max_file_bytes: int | None = None,
    ) -> tuple[str, list[dict], list[dict], list[str]]:
        steps_history: list[dict] = []
        for msg in history:
            step_type = "user_input" if msg["role"] == "user" else "model_output"
            steps_history.append(
                {
                    "type": step_type,
                    "content": [{"type": "text", "text": msg["content"]}],
                }
            )
        steps_history.append(
            {
                "type": "user_input",
                "content": [{"type": "text", "text": user_message}],
            }
        )

        attachments: list[dict] = []
        actions: list[dict] = []
        tools_used: list[str] = []

        for round_idx in range(4):
            try:
                resp = _gemini_post_with_retry(
                    api_key,
                    {
                        "model": model,
                        "store": False,
                        "system_instruction": SYSTEM_PROMPT,
                        "input": list(steps_history),
                        "tools": _GEMINI_TOOLS,
                    },
                    timeout=50,
                )
            except urllib.error.HTTPError as exc:
                if round_idx == 0 and _should_fallback_to_generate_content(exc):
                    return self._run_gemini_generate_content(
                        api_key,
                        model,
                        history,
                        user_message,
                        session_id=session_id,
                        max_file_bytes=max_file_bytes,
                    )
                raise

            returned_steps = resp.get("steps") or []
            steps_history.extend(returned_steps)

            fn_calls = [s for s in returned_steps if s.get("type") == "function_call"]
            if not fn_calls:
                reply = _extract_gemini_text(returned_steps) or "Listo."
                return reply, attachments, actions, tools_used

            for fc in fn_calls:
                tname = fc.get("name", "")
                targs = fc.get("arguments") if isinstance(fc.get("arguments"), dict) else {}
                tools_used.append(tname)
                result, new_atts, new_acts = _execute_tool(
                    tname,
                    targs,
                    self.file_store,
                    pending_actions=self.pending_actions,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
                attachments.extend(new_atts)
                actions.extend(new_acts)
                steps_history.append(
                    {
                        "type": "function_result",
                        "name": tname,
                        "call_id": fc.get("id", ""),
                        "result": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    }
                )

        return "Completé las acciones solicitadas.", attachments, actions, tools_used

    def _run_openai_style(
        self,
        call_fn,
        history: list[dict],
        user_message: str,
        session_id: str = "",
        max_file_bytes: int | None = None,
    ) -> tuple[str, list[dict], list[dict], list[str]]:
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for msg in history:
            messages.append({"role": msg["role"], "content": msg["content"]})
        messages.append({"role": "user", "content": user_message})

        attachments: list[dict] = []
        actions: list[dict] = []
        tools_used: list[str] = []

        for _ in range(4):
            resp = call_fn(messages, _OPENAI_TOOLS)
            choices = resp.get("choices") or []
            if not choices:
                return "No obtuve respuesta del modelo.", attachments, actions, tools_used

            msg_obj = choices[0].get("message") or {}
            tool_calls = msg_obj.get("tool_calls") or []

            if tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg_obj.get("content") or "",
                        "tool_calls": tool_calls,
                    }
                )
                for tc in tool_calls:
                    fn_info = tc.get("function") or {}
                    tname = fn_info.get("name", "")
                    raw_args = fn_info.get("arguments", "{}")
                    if isinstance(raw_args, str):
                        try:
                            targs = json.loads(raw_args) if raw_args.strip() else {}
                        except json.JSONDecodeError:
                            targs = {}
                    elif isinstance(raw_args, dict):
                        targs = raw_args
                    else:
                        targs = {}

                    tools_used.append(tname)
                    result, new_atts, new_acts = _execute_tool(
                        tname,
                        targs,
                        self.file_store,
                        pending_actions=self.pending_actions,
                        session_id=session_id,
                        max_file_bytes=max_file_bytes,
                    )
                    attachments.extend(new_atts)
                    actions.extend(new_acts)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id", tname),
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
                continue

            content = str(msg_obj.get("content") or "").strip()
            inline = _extract_inline_tool_call(content)
            if inline:
                tname, targs = inline
                tools_used.append(tname)
                result, new_atts, new_acts = _execute_tool(
                    tname,
                    targs,
                    self.file_store,
                    pending_actions=self.pending_actions,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
                attachments.extend(new_atts)
                actions.extend(new_acts)
                messages.append({"role": "assistant", "content": content})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Resultado de la herramienta '{tname}': "
                            f"{json.dumps(result, ensure_ascii=False)}. "
                            "Ahora responde al usuario de forma breve y clara en español."
                        ),
                    }
                )
                continue

            return content or "Listo.", attachments, actions, tools_used

        return "Completé las acciones solicitadas.", attachments, actions, tools_used

    def chat(self, session_id: str, user_message: str, raw_cfg: dict | None) -> dict:
        raw_dict = raw_cfg if isinstance(raw_cfg, dict) else {}
        cfg = sanitizar_config_asistente(
            raw_dict,
            existing_key=str(raw_dict.get("api_key", "") or ""),
            existing_keys=raw_dict.get("api_keys") if isinstance(raw_dict.get("api_keys"), dict) else None,
            existing_models=raw_dict.get("api_models") if isinstance(raw_dict.get("api_models"), dict) else None,
            existing_local_configs=raw_dict.get("local_model_configs") if isinstance(raw_dict.get("local_model_configs"), dict) else None,
        )
        if not cfg["activo"]:
            return {
                "status": "error",
                "reply": "El Asistente J.A.V.I.E.R. está desactivado. Actívalo desde Ajustes → Asistente IA en este panel web.",
                "attachments": [],
                "actions": [],
                "tools_used": [],
                "engine": "off",
                "apagado_programado": obtener_apagado_programado(),
            }

        history = self._get_history(session_id)
        max_file_bytes = cfg["max_archivo_mb"] * 1024 * 1024

        if cfg["modo"] == "local":
            model_id = cfg["modelo_local"]
            state = self.local_llm.get_state(model_id)
            if not state["selected_ready"]:
                return {
                    "status": "error",
                    "reply": (
                        "El modelo local aún no está descargado. "
                        "Abre Ajustes → Asistente IA aquí mismo en el panel web y pulsa 'Descargar' "
                        "(o elige una API gratuita como Gemini)."
                    ),
                    "attachments": [],
                    "actions": [],
                    "tools_used": [],
                    "engine": f"local:{model_id}",
                    "apagado_programado": obtener_apagado_programado(),
                }

            try:
                model_cfg = cfg["local_model_configs"].get(model_id)
                reply, attachments, actions, tools_used = self._run_openai_style(
                    lambda msgs, tls: self.local_llm.chat_completion(
                        model_id,
                        msgs,
                        tools=tls,
                        idle_timeout_min=cfg["inactividad_min"],
                        model_config=model_cfg,
                    ),
                    history,
                    user_message,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
            except Exception as exc:
                self.logger.exception("Error en chat local: %s", exc)
                return {
                    "status": "error",
                    "reply": f"No pude procesar la solicitud con el modelo local: {exc}",
                    "attachments": [],
                    "actions": [],
                    "tools_used": [],
                    "engine": f"local:{model_id}",
                    "apagado_programado": obtener_apagado_programado(),
                }

            self._save_turn(session_id, user_message, reply)
            return {
                "status": "ok",
                "reply": reply,
                "attachments": attachments,
                "actions": actions,
                "tools_used": tools_used,
                "engine": f"local:{model_id}",
                "apagado_programado": obtener_apagado_programado(),
            }

        # Modo API externa gratuita
        prov = cfg["proveedor_api"]
        prov_info = API_PROVIDERS[prov]
        api_key = cfg["api_key"]
        model = cfg["modelo_api"]

        if not api_key:
            return {
                "status": "error",
                "reply": (
                    f"Falta tu API key de {prov_info['name']}. "
                    "Pégala desde Ajustes → Asistente IA en este panel web o cambia a Modelo Local."
                ),
                "attachments": [],
                "actions": [],
                "tools_used": [],
                "engine": f"api:{prov}",
                "apagado_programado": obtener_apagado_programado(),
            }

        try:
            if prov == "gemini":
                reply, attachments, actions, tools_used = self._run_gemini(
                    api_key,
                    model,
                    history,
                    user_message,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
            else:
                reply, attachments, actions, tools_used = self._run_openai_style(
                    lambda msgs, tls: _openai_post(
                        prov_info["endpoint"],
                        api_key,
                        {
                            "model": model,
                            "messages": msgs,
                            "tools": tls,
                            "tool_choice": "auto",
                            "temperature": 0.2,
                            "max_tokens": 512,
                        },
                        provider_id=prov,
                        timeout=45,
                    ),
                    history,
                    user_message,
                    session_id=session_id,
                    max_file_bytes=max_file_bytes,
                )
        except urllib.error.HTTPError as exc:
            return {
                "status": "error",
                "reply": _format_http_error(prov_info["name"], exc, model=model),
                "attachments": [],
                "actions": [],
                "tools_used": [],
                "engine": f"api:{prov}",
                "apagado_programado": obtener_apagado_programado(),
            }
        except Exception as exc:
            self.logger.exception("Error en chat API (%s): %s", prov, exc)
            return {
                "status": "error",
                "reply": f"Error de conexión con {prov_info['name']}: {exc}",
                "attachments": [],
                "actions": [],
                "tools_used": [],
                "engine": f"api:{prov}",
                "apagado_programado": obtener_apagado_programado(),
            }

        self._save_turn(session_id, user_message, reply)
        return {
            "status": "ok",
            "reply": reply,
            "attachments": attachments,
            "actions": actions,
            "tools_used": tools_used,
            "engine": f"api:{prov}",
            "apagado_programado": obtener_apagado_programado(),
        }

    def shutdown(self):
        self.local_llm.shutdown()
