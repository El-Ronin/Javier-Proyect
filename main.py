import json
import os
import re
import secrets
import signal
import threading
import time
from functools import wraps
from urllib.parse import urlparse
from flask import Flask, jsonify, request, render_template, redirect, url_for, session, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from plugins.processes import obtener_top_procesos, terminar_proceso_por_nombre
from plugins.system import (
    apagar_equipo,
    reiniciar_equipo,
    suspender_equipo,
    bloquear_sesion,
    mostrar_escritorio,
    programar_apagado,
    cancelar_apagado_programado,
    obtener_apagado_programado,
    calcular_segundos_hasta_hora,
)
from plugins.media import ajustar_volumen, alternar_reproduccion, cambiar_pista
from plugins.telemetry import obtener_estado_sistema
from runtime_paths import (
    DEFAULT_API_PROVIDER,
    DEFAULT_MAX_FILE_MB,
    DEFAULT_SERVER_HOST,
    DEFAULT_SERVER_PORT,
    ensure_settings_file,
    get_bundle_dir,
    get_config_file,
    get_edition_variant,
    get_example_config_file,
    has_ai_assistant,
)
from plugins.portal import generate_key, is_valid_key
from plugins.secret_store import cifrar_config, descifrar_config
from version import APP_VERSION, PORTAL_DISPLAY_HOST, PORTAL_ORIGIN

try:
    from plugins.assistant import (
        API_PROVIDERS,
        AssistantManager,
        LOCAL_MODELS,
        is_valid_custom_model_id,
        sanitizar_config_asistente,
    )
except ImportError:
    API_PROVIDERS = {}
    AssistantManager = None
    LOCAL_MODELS = {}
    is_valid_custom_model_id = lambda _mid: False
    sanitizar_config_asistente = None

BUNDLE_DIR = get_bundle_dir()
RUTA_CONFIG = get_config_file()
RUTA_EJEMPLO = get_example_config_file()

_config_mtime = None
_config_lock = threading.RLock()

def cargar_configuracion():
    ruta_final = RUTA_CONFIG if os.path.exists(RUTA_CONFIG) else RUTA_EJEMPLO
    if not os.path.exists(ruta_final):
        return {}
    with open(ruta_final, "r", encoding="utf-8") as archivo:
        crudo = json.load(archivo)
    descifrado, hay_texto_plano = descifrar_config(crudo)
    if hay_texto_plano and os.path.abspath(ruta_final) == os.path.abspath(RUTA_CONFIG):
        try:
            guardar_configuracion(descifrado)
        except OSError:
            pass
    return descifrado

def guardar_configuracion(datos):
    global _config_mtime
    with _config_lock:
        cfg_dir = os.path.dirname(RUTA_CONFIG)
        if cfg_dir:
            os.makedirs(cfg_dir, exist_ok=True)
        datos_cifrados = cifrar_config(datos)
        tmp_path = f"{RUTA_CONFIG}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as archivo:
                json.dump(datos_cifrados, archivo, indent=4)
                archivo.flush()
                os.fsync(archivo.fileno())
            os.replace(tmp_path, RUTA_CONFIG)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise
        if os.path.exists(RUTA_CONFIG):
            _config_mtime = os.path.getmtime(RUTA_CONFIG)

try:
    ensure_settings_file(RUTA_CONFIG, RUTA_EJEMPLO)
except OSError:
    pass

config = cargar_configuracion()
_ruta_inicial = RUTA_CONFIG if os.path.exists(RUTA_CONFIG) else RUTA_EJEMPLO
if os.path.exists(_ruta_inicial):
    _config_mtime = os.path.getmtime(_ruta_inicial)

# Si no hay token configurado, creamos un PIN de verificación temporal en consola
PIN_SETUP_TEMPORAL = None
if not config.get("seguridad", {}).get("token_hash"):
    PIN_SETUP_TEMPORAL = secrets.token_hex(3).upper()  # Ej: "9B2F1A"
    print("\n" + "=" * 50)
    print(f" [J.A.V.I.E.R.] PIN DE CONFIGURACIÓN INICIAL: {PIN_SETUP_TEMPORAL}")
    print(" Ingresa este PIN en la web para definir tu contraseña.")
    print("=" * 50 + "\n")

app = Flask(
    __name__,
    template_folder=os.path.join(BUNDLE_DIR, "templates"),
    static_folder=os.path.join(BUNDLE_DIR, "static"),
)
assistant_manager = AssistantManager() if (has_ai_assistant() and AssistantManager is not None) else None


def asistente_disponible() -> bool:
    global assistant_manager
    if not has_ai_assistant() or AssistantManager is None:
        return False
    if assistant_manager is None:
        assistant_manager = AssistantManager()
    return True

# Asegura que siempre exista una secret_key válida en memoria
clave_secreta = config.get("seguridad", {}).get("secret_key")
app.secret_key = clave_secreta if clave_secreta else secrets.token_hex(32)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    TEMPLATES_AUTO_RELOAD=True,
    SEND_FILE_MAX_AGE_DEFAULT=0
)

def _obtener_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]

@app.context_processor
def inyectar_csrf_token():
    return {"csrf_token": _obtener_csrf_token}

def _validar_csrf() -> bool:
    expected = session.get("csrf_token")
    provided = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
    return bool(
        expected
        and provided
        and secrets.compare_digest(str(expected), str(provided))
    )

def _validar_mismo_origen() -> bool:
    sec_fetch_site = request.headers.get("Sec-Fetch-Site")
    if sec_fetch_site is not None and sec_fetch_site.strip().lower() not in ("same-origin", "none"):
        return False

    origin = request.headers.get("Origin")
    if origin is not None:
        parsed = urlparse(origin)
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.netloc)
            and parsed.netloc.lower() == request.host.lower()
        )

    referer = request.headers.get("Referer")
    if referer is not None:
        parsed = urlparse(referer)
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.netloc)
            and parsed.netloc.lower() == request.host.lower()
        )

    return True

@app.before_request
def sincronizar_configuracion():
    global config, _config_mtime
    with _config_lock:
        ruta_activa = RUTA_CONFIG if os.path.exists(RUTA_CONFIG) else RUTA_EJEMPLO
        if not os.path.exists(ruta_activa):
            return
        try:
            mtime_actual = os.path.getmtime(ruta_activa)
            if _config_mtime is None or mtime_actual != _config_mtime:
                nuevos_datos = cargar_configuracion()
                if nuevos_datos:
                    config = nuevos_datos
                    nueva_secret = config.get("seguridad", {}).get("secret_key")
                    if nueva_secret:
                        app.secret_key = nueva_secret
                _config_mtime = os.path.getmtime(ruta_activa)
        except (OSError, json.JSONDecodeError):
            # Conserva la última configuración válida si el JSON se está editando
            pass

def sistema_configurado():
    return bool(config.get("seguridad", {}).get("token_hash"))

def obtener_pin_setup():
    return PIN_SETUP_TEMPORAL

def obtener_host_puerto():
    servidor_cfg = config.get("servidor", {})
    host = servidor_cfg.get("host", DEFAULT_SERVER_HOST)
    puerto = int(servidor_cfg.get("puerto", DEFAULT_SERVER_PORT))
    return host, puerto

def obtener_config_tunel():
    with _config_lock:
        tunel_cfg = config.get("tunel")
        if not isinstance(tunel_cfg, dict):
            return {"activo": True, "token": "", "dominio_fijo": ""}
        return {
            "activo": bool(tunel_cfg.get("activo", True)),
            "token": str(tunel_cfg.get("token", "") or ""),
            "dominio_fijo": str(tunel_cfg.get("dominio_fijo", "") or ""),
        }

def actualizar_config_tunel(activo):
    global config
    with _config_lock:
        if not isinstance(config.get("tunel"), dict):
            config["tunel"] = {"activo": True, "token": "", "dominio_fijo": ""}
        config["tunel"]["activo"] = bool(activo)
        guardar_configuracion(config)

def obtener_config_portal():
    """Devuelve {'activo', 'llave'}; genera y persiste la llave la primera vez."""
    global config
    with _config_lock:
        portal_cfg = config.get("portal")
        if not isinstance(portal_cfg, dict):
            portal_cfg = {}
        llave = portal_cfg.get("llave")
        if not is_valid_key(llave):
            llave = generate_key()
            config["portal"] = {"activo": bool(portal_cfg.get("activo", True)), "llave": llave}
            guardar_configuracion(config)
        return {"activo": bool(portal_cfg.get("activo", True)), "llave": llave}

def actualizar_config_portal(activo):
    global config
    with _config_lock:
        actual = obtener_config_portal()
        config["portal"] = {"activo": bool(activo), "llave": actual["llave"]}
        guardar_configuracion(config)

def regenerar_llave_portal():
    global config
    with _config_lock:
        actual = obtener_config_portal()
        nueva = generate_key()
        config["portal"] = {"activo": actual["activo"], "llave": nueva}
        guardar_configuracion(config)
        return nueva

def obtener_tema_ui():
    ui_cfg = config.get("ui")
    if isinstance(ui_cfg, dict) and ui_cfg.get("theme") in ("dark", "light"):
        return ui_cfg["theme"]
    return "dark"

def actualizar_tema_ui(theme):
    global config
    clean = "light" if theme == "light" else "dark"
    prefs = _sanitizar_ui_prefs(config.get("ui"))
    prefs["theme"] = clean
    config["ui"] = prefs
    guardar_configuracion(config)

def _normalizar_estado_asistente(raw_dict: dict) -> tuple[str, dict, dict]:
    existing_key = str(raw_dict.get("api_key", "") or "").strip()
    existing_keys: dict[str, str] = {}
    raw_keys = raw_dict.get("api_keys")
    if isinstance(raw_keys, dict):
        for k, v in raw_keys.items():
            if isinstance(v, str) and v.strip():
                existing_keys[k] = v.strip()
    old_prov = str(raw_dict.get("proveedor_api", "gemini") or "gemini").strip().lower()
    if existing_key and old_prov and not existing_keys.get(old_prov):
        existing_keys[old_prov] = existing_key

    existing_models: dict[str, str] = {}
    raw_models = raw_dict.get("api_models")
    if isinstance(raw_models, dict):
        for k, v in raw_models.items():
            if isinstance(v, str) and v.strip():
                existing_models[k] = v.strip()
    old_model = str(raw_dict.get("modelo_api", "") or "").strip()
    if old_model and old_prov and not existing_models.get(old_prov):
        existing_models[old_prov] = old_model

    existing_local_configs: dict[str, dict] = {}
    raw_local_cfgs = raw_dict.get("local_model_configs")
    if isinstance(raw_local_cfgs, dict):
        for k, v in raw_local_cfgs.items():
            if isinstance(k, str) and isinstance(v, dict):
                existing_local_configs[k] = dict(v)

    return existing_key, existing_keys, existing_models, existing_local_configs

def obtener_config_asistente():
    if sanitizar_config_asistente is None:
        return {"activo": False}
    with _config_lock:
        raw = config.get("asistente")
        raw_dict = raw if isinstance(raw, dict) else {}
        existing_key, existing_keys, existing_models, existing_local_configs = _normalizar_estado_asistente(raw_dict)
        return sanitizar_config_asistente(
            raw_dict,
            existing_key=existing_key,
            existing_keys=existing_keys,
            existing_models=existing_models,
            existing_local_configs=existing_local_configs,
        )

def actualizar_config_asistente(parcial):
    global config
    if sanitizar_config_asistente is None:
        return {"activo": False}
    with _config_lock:
        actual = config.get("asistente") if isinstance(config.get("asistente"), dict) else {}
        existing_key, existing_keys, existing_models, existing_local_configs = _normalizar_estado_asistente(actual)
        combinado = dict(actual)
        if isinstance(parcial, dict):
            old_prov = str(actual.get("proveedor_api", "gemini") or "gemini").strip().lower()
            new_prov = str(parcial.get("proveedor_api", old_prov) or old_prov).strip().lower()
            old_model = str(actual.get("modelo_api", "") or "").strip()
            new_model = str(parcial.get("modelo_api", "") or "").strip()
            combinado.update(parcial)
            if new_prov != old_prov:
                if not str(parcial.get("api_key") or "").strip():
                    combinado.pop("api_key", None)
                if not new_model or new_model == old_model:
                    combinado.pop("modelo_api", None)
        sanitizado = sanitizar_config_asistente(
            combinado,
            existing_key=existing_key,
            existing_keys=existing_keys,
            existing_models=existing_models,
            existing_local_configs=existing_local_configs,
        )
        config["asistente"] = sanitizado
        guardar_configuracion(config)
        return sanitizado

def _aplicar_cambio_config_asistente(parcial):
    prev = obtener_config_asistente()
    saved = actualizar_config_asistente(parcial if isinstance(parcial, dict) else {})
    if asistente_disponible() and assistant_manager is not None:
        sel_model = saved.get("modelo_local")
        prev_m_cfg = (prev.get("local_model_configs") or {}).get(sel_model)
        new_m_cfg = (saved.get("local_model_configs") or {}).get(sel_model)
        if (
            not saved.get("activo")
            or saved.get("modo") != "local"
            or sel_model != prev.get("modelo_local")
            or new_m_cfg != prev_m_cfg
        ):
            assistant_manager.local_llm.unload()
        if sel_model != prev.get("modelo_local"):
            assistant_manager.local_llm.clear_error()
    return saved

_DOMINIO_TUNEL_RE = re.compile(r"^[A-Za-z0-9.-]{3,253}$")


def _enmascarar_secreto(valor: str) -> str:
    clean = str(valor or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "•" * len(clean)
    return f"{clean[:4]}••••{clean[-4:]}"


def obtener_ajustes_visuales() -> dict:
    with _config_lock:
        srv = config.get("servidor") if isinstance(config.get("servidor"), dict) else {}
        host_raw = str(srv.get("host", DEFAULT_SERVER_HOST) or DEFAULT_SERVER_HOST).strip()
        host = "127.0.0.1" if host_raw == "127.0.0.1" else DEFAULT_SERVER_HOST
        try:
            puerto = int(srv.get("puerto", DEFAULT_SERVER_PORT) or DEFAULT_SERVER_PORT)
        except (TypeError, ValueError):
            puerto = DEFAULT_SERVER_PORT

        tun = obtener_config_tunel()
        token = tun.get("token", "")
        max_mb = DEFAULT_MAX_FILE_MB
        if asistente_disponible():
            max_mb = int(obtener_config_asistente().get("max_archivo_mb", DEFAULT_MAX_FILE_MB))

        return {
            "host": host,
            "puerto": puerto,
            "dominio_fijo": tun.get("dominio_fijo", ""),
            "has_tunnel_token": bool(token),
            "tunnel_token_masked": _enmascarar_secreto(token),
            "max_archivo_mb": max_mb,
            "has_password": sistema_configurado(),
        }


def actualizar_ajustes_visuales(datos: dict) -> dict:
    global config, PIN_SETUP_TEMPORAL
    if not isinstance(datos, dict):
        return {"ok": False, "message": "Datos de configuración no válidos."}

    with _config_lock:
        srv_actual = config.get("servidor") if isinstance(config.get("servidor"), dict) else {}
        old_host = "127.0.0.1" if str(srv_actual.get("host", DEFAULT_SERVER_HOST)) == "127.0.0.1" else DEFAULT_SERVER_HOST
        try:
            old_port = int(srv_actual.get("puerto", DEFAULT_SERVER_PORT) or DEFAULT_SERVER_PORT)
        except (TypeError, ValueError):
            old_port = DEFAULT_SERVER_PORT

        host = str(datos.get("host", old_host) or old_host).strip()
        if host not in (DEFAULT_SERVER_HOST, "127.0.0.1"):
            return {"ok": False, "message": "Modo de red no válido."}

        try:
            puerto = int(datos.get("puerto", old_port))
        except (TypeError, ValueError):
            return {"ok": False, "message": "El puerto debe ser un número entero."}
        if puerto < 1024 or puerto > 65535:
            return {"ok": False, "message": "El puerto debe estar entre 1024 y 65535."}

        tun_actual = obtener_config_tunel()
        dom_raw = str(datos.get("dominio_fijo", tun_actual.get("dominio_fijo", "")) or "").strip()
        for prefix in ("https://", "http://"):
            if dom_raw.lower().startswith(prefix):
                dom_raw = dom_raw[len(prefix):]
        dom_raw = dom_raw.strip("/")
        if dom_raw and (".." in dom_raw or "." not in dom_raw or not _DOMINIO_TUNEL_RE.match(dom_raw)):
            return {
                "ok": False,
                "message": "El dominio fijo no es válido (usa por ejemplo: pc.tudominio.com).",
            }

        old_token = tun_actual.get("token", "")
        if datos.get("clear_tunnel_token"):
            new_token = ""
        elif "tunnel_token" in datos and str(datos.get("tunnel_token") or "").strip():
            cand_token = str(datos.get("tunnel_token")).strip()
            if any(bad in cand_token for bad in ("\r", "\n", "\x00")):
                return {"ok": False, "message": "El token del túnel contiene caracteres inválidos."}
            new_token = cand_token
        else:
            new_token = old_token

        new_password = datos.get("new_password")
        password_changed = False
        if isinstance(new_password, str) and new_password.strip():
            clean_pwd = new_password.strip()
            if len(clean_pwd) < 4:
                return {"ok": False, "message": "La contraseña debe tener al menos 4 caracteres."}
            if not isinstance(config.get("seguridad"), dict):
                config["seguridad"] = {}
            nueva_secret = secrets.token_hex(32)
            config["seguridad"]["token_hash"] = generate_password_hash(clean_pwd, method="scrypt")
            config["seguridad"]["secret_key"] = nueva_secret
            config["seguridad"].pop("token", None)
            app.secret_key = nueva_secret
            PIN_SETUP_TEMPORAL = None
            password_changed = True

        if asistente_disponible() and "max_archivo_mb" in datos and datos.get("max_archivo_mb") is not None:
            try:
                max_mb = int(datos.get("max_archivo_mb"))
            except (TypeError, ValueError):
                return {"ok": False, "message": "El límite de archivo (MB) debe ser un número entero."}
            if max_mb < 10 or max_mb > 500:
                return {"ok": False, "message": "El límite de archivo debe estar entre 10 y 500 MB."}
            actual_asst = config.get("asistente") if isinstance(config.get("asistente"), dict) else {}
            combinado = dict(actual_asst)
            combinado["max_archivo_mb"] = max_mb
            config["asistente"] = sanitizar_config_asistente(
                combinado,
                existing_key=str(actual_asst.get("api_key", "") or ""),
            )

        config["servidor"] = {"host": host, "puerto": puerto}
        config["tunel"] = {
            "activo": bool(tun_actual.get("activo", True)),
            "token": new_token,
            "dominio_fijo": dom_raw,
        }
        guardar_configuracion(config)

        restart_required = (host != old_host) or (puerto != old_port)
        tunnel_changed = (dom_raw != tun_actual.get("dominio_fijo", "")) or (new_token != old_token)

        return {
            "ok": True,
            "restart_required": restart_required,
            "tunnel_changed": tunnel_changed,
            "password_changed": password_changed,
            "settings": obtener_ajustes_visuales(),
        }

_login_fallos = {}
_login_lock = threading.Lock()
_LOGIN_MAX_INTENTOS = 5
_LOGIN_VENTANA_SEG = 300

def obtener_ip_cliente():
    remote = request.environ.get("REMOTE_ADDR", "")
    if remote in ("127.0.0.1", "::1"):
        cf_ip = request.headers.get("Cf-Connecting-Ip")
        if cf_ip:
            return cf_ip.strip()
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip()
    return remote or "unknown"

def es_peticion_tunel():
    remote = request.environ.get("REMOTE_ADDR", "")
    if remote not in ("127.0.0.1", "::1"):
        return False
    return bool(request.headers.get("Cf-Connecting-Ip") or request.headers.get("X-Forwarded-For"))

def requerir_login(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        if not sistema_configurado():
            if request.path.startswith('/api/'):
                return jsonify({"error": "Sistema no configurado."}), 401
            return redirect(url_for('setup'))

        if session.get("autenticado"):
            return f(*args, **kwargs)
            
        if request.path.startswith('/api/'):
            return jsonify({"error": "Acceso denegado. Autenticación requerida."}), 401
            
        return redirect(url_for('login'))
    return decorada

def requerir_csrf(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        if not (_validar_mismo_origen() and _validar_csrf()):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Token CSRF inválido o solicitud de origen no permitido."}), 403
            return ("Solicitud CSRF no válida.", 403)
        return f(*args, **kwargs)
    return decorada

# --- VISTAS DE AUTENTICACIÓN Y SETUP ---

@app.route('/setup', methods=['GET', 'POST'])
def setup():
    global PIN_SETUP_TEMPORAL, config
    if es_peticion_tunel():
        return (
            "Por seguridad, la configuración inicial (/setup) solo puede realizarse desde tu PC o red local.",
            403,
        )
    if sistema_configurado():
        return redirect(url_for('login'))

    error = None
    if request.method == 'POST':
        if not (_validar_mismo_origen() and _validar_csrf()):
            return (
                render_template(
                    "setup.html",
                    error="Solicitud de seguridad inválida (CSRF). Recarga la página e inténtalo de nuevo.",
                ),
                403,
            )

        pin_ingresado = request.form.get("setup_pin", "").strip().upper()
        clave_elegida = request.form.get("password", "").strip()

        if pin_ingresado != PIN_SETUP_TEMPORAL:
            error = "El PIN de verificación de consola es incorrecto."
        elif len(clave_elegida) < 4:
            error = "La contraseña debe tener al menos 4 caracteres."
        else:
            if "seguridad" not in config:
                config["seguridad"] = {}
            if "servidor" not in config:
                config["servidor"] = {"host": DEFAULT_SERVER_HOST, "puerto": DEFAULT_SERVER_PORT}

            nueva_secret_key = secrets.token_hex(32)
            config["seguridad"]["token_hash"] = generate_password_hash(clave_elegida, method="scrypt")
            config["seguridad"]["secret_key"] = nueva_secret_key
            config["seguridad"].pop("token", None)

            guardar_configuracion(config)
            
            # Asignación de la secret key generada en caliente a Flask
            app.secret_key = nueva_secret_key
            PIN_SETUP_TEMPORAL = None  # Se destruye el PIN temporal
            session.clear()
            session["autenticado"] = True
            session["csrf_token"] = secrets.token_urlsafe(32)
            return redirect(url_for('panel_control'))

    return render_template("setup.html", error=error)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if not sistema_configurado():
        return redirect(url_for('setup'))

    if session.get("autenticado"):
        return redirect(url_for('panel_control'))

    error = None
    if request.method == 'POST':
        if not (_validar_mismo_origen() and _validar_csrf()):
            return (
                render_template(
                    "login.html",
                    error="Solicitud de seguridad inválida (CSRF). Recarga la página e inténtalo de nuevo.",
                ),
                403,
            )

        ip_cliente = obtener_ip_cliente()
        ahora = time.monotonic()

        with _login_lock:
            intentos = [
                t for t in _login_fallos.get(ip_cliente, [])
                if ahora - t < _LOGIN_VENTANA_SEG
            ]
            _login_fallos[ip_cliente] = intentos
            bloqueado = len(intentos) >= _LOGIN_MAX_INTENTOS

        if bloqueado:
            return (
                render_template(
                    "login.html",
                    error="Demasiados intentos fallidos. Espera 5 minutos.",
                ),
                429,
            )

        hash_guardado = config.get("seguridad", {}).get("token_hash", "")
        clave_ingresada = request.form.get("password", "").strip()

        if hash_guardado and check_password_hash(hash_guardado, clave_ingresada):
            with _login_lock:
                _login_fallos.pop(ip_cliente, None)
            session.clear()
            session["autenticado"] = True
            session["csrf_token"] = secrets.token_urlsafe(32)
            return redirect(url_for('panel_control'))
        else:
            with _login_lock:
                _login_fallos.setdefault(ip_cliente, []).append(ahora)
            error = "Contraseña no válida."

    return render_template("login.html", error=error)

@app.route('/logout', methods=['POST'])
@requerir_csrf
def logout():
    tiene_header_csrf = bool(request.headers.get("X-CSRF-Token"))
    if assistant_manager is not None:
        assistant_manager.clear_session(session.get("chat_sid"))
    session.clear()
    if tiene_header_csrf:
        return jsonify({"status": "ok"}), 200
    return redirect(url_for('login'))

VALID_UI_CARDS = ("telemetry", "media", "processes", "system")
VALID_UI_CARDS_STANDARD = ("telemetry", "media", "processes", "system")

def _valid_ui_cards():
    return VALID_UI_CARDS if asistente_disponible() else VALID_UI_CARDS_STANDARD
VALID_UI_THEMES = ("dark", "light", "system")
VALID_UI_ACCENTS = ("cyan", "violet", "emerald", "amber", "rose")
VALID_UI_DENSITIES = ("compact", "comfortable", "spacious")
VALID_UI_GLASS = ("subtle", "balanced", "vivid")
VALID_UI_COLUMNS = ("auto", "1", "2", "3")
VALID_UI_MOTION = ("smooth", "reduced")

def _sanitizar_ui_prefs(raw):
    raw = raw if isinstance(raw, dict) else {}
    theme = raw.get("theme", "dark")
    if theme not in VALID_UI_THEMES:
        theme = "dark"

    accent = raw.get("accent", "cyan")
    if accent not in VALID_UI_ACCENTS:
        accent = "cyan"

    density = raw.get("density", "comfortable")
    if density not in VALID_UI_DENSITIES:
        density = "comfortable"

    glass = raw.get("glass", "balanced")
    if glass not in VALID_UI_GLASS:
        glass = "balanced"

    columns = str(raw.get("columns", "auto"))
    if columns not in VALID_UI_COLUMNS:
        columns = "auto"

    motion = raw.get("motion", "smooth")
    if motion not in VALID_UI_MOTION:
        motion = "smooth"

    valid_cards = _valid_ui_cards()

    def _limpiar_lista(val, completar=False):
        out = []
        if isinstance(val, list):
            for item in val:
                if item in valid_cards and item not in out:
                    out.append(item)
        if completar:
            for c in valid_cards:
                if c not in out:
                    out.append(c)
        return out

    return {
        "theme": theme,
        "accent": accent,
        "density": density,
        "glass": glass,
        "columns": columns,
        "motion": motion,
        "order": _limpiar_lista(raw.get("order"), completar=True),
        "pinned": _limpiar_lista(raw.get("pinned"), completar=False),
        "collapsed": _limpiar_lista(raw.get("collapsed"), completar=False),
        "hidden": _limpiar_lista(raw.get("hidden"), completar=False),
    }

DESKTOP_UI_TOKEN = secrets.token_urlsafe(24)

@app.route('/desktop')
def desktop_ui():
    remote = request.environ.get("REMOTE_ADDR", "")
    token = request.args.get("k", "")
    if (
        remote not in ("127.0.0.1", "::1")
        or es_peticion_tunel()
        or not secrets.compare_digest(token, DESKTOP_UI_TOKEN)
    ):
        return "Acceso denegado.", 403
    has_asst = asistente_disponible()
    return render_template(
        "desktop.html",
        version=APP_VERSION,
        theme=obtener_tema_ui(),
        has_assistant=has_asst,
        variant=get_edition_variant(),
        default_port=DEFAULT_SERVER_PORT,
        portal_display_url=PORTAL_DISPLAY_HOST,
        local_models=list(LOCAL_MODELS.values()) if has_asst else [],
        api_providers=[{"id": p["id"], "name": p["name"]} for p in API_PROVIDERS.values()] if has_asst else [],
    )

@app.route('/')
@requerir_login
def panel_control():
    has_asst = asistente_disponible()
    default_key_url = (
        API_PROVIDERS.get(DEFAULT_API_PROVIDER, {}).get("key_url", "")
        if has_asst
        else ""
    )
    return render_template(
        "index.html",
        version=APP_VERSION,
        has_assistant=has_asst,
        variant=get_edition_variant(),
        default_api_key_url=default_key_url,
    )

# --- API ENDPOINTS ---

@app.route('/api/ping')
def ruta_ping():
    return jsonify({
        "app": "JAVIER",
        "status": "ok",
        "version": APP_VERSION,
        "variant": get_edition_variant(),
        "has_assistant": asistente_disponible(),
    })

@app.after_request
def cors_ping_portal(respuesta):
    # Solo /api/ping (sin datos sensibles) es legible desde el portal de GitHub Pages,
    # para que verifique que el túnel realmente responde antes de redirigir.
    if request.path == "/api/ping" and request.headers.get("Origin") == PORTAL_ORIGIN:
        respuesta.headers["Access-Control-Allow-Origin"] = PORTAL_ORIGIN
        respuesta.headers["Vary"] = "Origin"
        respuesta.headers["Cache-Control"] = "no-store"
    return respuesta

@app.route('/api/ui-prefs', methods=['GET', 'POST'])
@requerir_login
def ruta_ui_prefs():
    global config
    if request.method == 'POST':
        if not (_validar_mismo_origen() and _validar_csrf()):
            return jsonify({"error": "Token CSRF inválido o solicitud de origen no permitido."}), 403
        datos = request.get_json(silent=True) or {}
        prefs = _sanitizar_ui_prefs(datos)
        config["ui"] = prefs
        guardar_configuracion(config)
        return jsonify({"status": "ok", "prefs": prefs}), 200

    prefs = _sanitizar_ui_prefs(config.get("ui"))
    return jsonify({"status": "ok", "prefs": prefs}), 200

@app.route('/api/telemetria')
@requerir_login
def ruta_telemetria():
    exito, resultado = obtener_estado_sistema()
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "datos": resultado}), codigo_http

@app.route('/api/sistema/<accion>', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_sistema(accion):
    mapa = {
        "apagar": apagar_equipo,
        "reiniciar": reiniciar_equipo,
        "suspender": suspender_equipo,
        "bloquear": bloquear_sesion,
        "escritorio": mostrar_escritorio
    }
    if accion not in mapa:
        return jsonify({"error": "Acción no válida."}), 400
    exito, mensaje = mapa[accion]()
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)

@app.route('/api/media/<accion>', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_media(accion):
    if accion in ["subir", "bajar", "mutear"]:
        exito, mensaje = ajustar_volumen(accion)
    elif accion == "play_pause":
        exito, mensaje = alternar_reproduccion()
    elif accion == "siguiente":
        exito, mensaje = cambiar_pista(siguiente=True)
    elif accion == "anterior":
        exito, mensaje = cambiar_pista(siguiente=False)
    else:
        return jsonify({"error": "Acción no válida."}), 400
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)

@app.route('/api/procesos')
@requerir_login
def ruta_procesos():
    criterio = request.args.get('ordenar', 'ram')
    limite = request.args.get('limite', default=3, type=int)
    exito, resultado = obtener_top_procesos(ordenar_por=criterio, limite=limite)
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "criterio": criterio, "procesos": resultado}), codigo_http

@app.route('/api/procesos/matar/<nombre>', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_matar_proceso(nombre):
    exito, mensaje = terminar_proceso_por_nombre(nombre)
    codigo_http = 200 if exito else 400
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), codigo_http

@app.route('/api/sistema/programar-apagado', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_programar_apagado():
    datos = request.get_json(silent=True) or {}
    accion = str(datos.get("accion", "apagar") or "apagar").strip().lower()
    hora = datos.get("hora")
    minutos = datos.get("minutos")
    segundos_raw = datos.get("segundos")

    segundos = None
    if hora:
        segundos = calcular_segundos_hasta_hora(str(hora))
        if segundos is None:
            return jsonify({"status": "error", "detalle": "Hora inválida. Usa formato HH:MM."}), 400
    elif minutos is not None:
        try:
            segundos = int(round(float(minutos) * 60))
        except (TypeError, ValueError):
            return jsonify({"status": "error", "detalle": "Cantidad de minutos inválida."}), 400
    elif segundos_raw is not None:
        try:
            segundos = int(segundos_raw)
        except (TypeError, ValueError):
            return jsonify({"status": "error", "detalle": "Segundos inválidos."}), 400
    else:
        return jsonify({"status": "error", "detalle": "Indica minutos o una hora HH:MM."}), 400

    exito, mensaje, estado = programar_apagado(segundos, accion=accion)
    return jsonify({
        "status": "ok" if exito else "error",
        "detalle": mensaje,
        "apagado_programado": estado,
    }), (200 if exito else 400)

@app.route('/api/sistema/cancelar-apagado', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_cancelar_apagado():
    exito, mensaje = cancelar_apagado_programado()
    return jsonify({
        "status": "ok" if exito else "error",
        "detalle": mensaje,
        "apagado_programado": obtener_apagado_programado(),
    }), (200 if exito else 400)

@app.route('/api/sistema/apagado-estado')
@requerir_login
def ruta_apagado_estado():
    return jsonify({"status": "ok", "apagado_programado": obtener_apagado_programado()}), 200

def _respuesta_asistente_no_disponible():
    return jsonify({
        "status": "error",
        "error": "El Asistente IA no está incluido en esta edición de J.A.V.I.E.R.",
    }), 404

@app.route('/api/asistente/estado')
@requerir_login
def ruta_asistente_estado():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    estado = assistant_manager.get_public_status(obtener_config_asistente())
    return jsonify({"status": "ok", "asistente": estado}), 200

@app.route('/api/asistente/chat', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_chat():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    mensaje = datos.get("mensaje")
    if not isinstance(mensaje, str):
        return jsonify({"status": "error", "reply": "Mensaje no válido."}), 400
    mensaje = mensaje.strip()
    if not mensaje:
        return jsonify({"status": "error", "reply": "Escribe un mensaje para el asistente."}), 400
    if len(mensaje) > 2000:
        return jsonify({"status": "error", "reply": "El mensaje es demasiado largo (máximo 2000 caracteres)."}), 400

    if "chat_sid" not in session:
        session["chat_sid"] = secrets.token_hex(12)

    res = assistant_manager.chat(session["chat_sid"], mensaje, obtener_config_asistente())
    return jsonify(res), 200

@app.route('/api/asistente/limpiar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_limpiar():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    assistant_manager.clear_session(session.get("chat_sid"))
    return jsonify({"status": "ok"}), 200

@app.route('/api/asistente/dormir', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_dormir():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    exito, mensaje = assistant_manager.local_llm.unload()
    return jsonify({
        "status": "ok" if exito else "error",
        "detalle": mensaje,
        "asistente": assistant_manager.get_public_status(obtener_config_asistente()),
    }), 200

@app.route('/api/asistente/config', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_config():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    if not isinstance(datos, dict):
        return jsonify({"status": "error", "detalle": "Datos de configuración no válidos."}), 400
    campos_permitidos = (
        "activo",
        "modo",
        "modelo_local",
        "inactividad_min",
        "proveedor_api",
        "modelo_api",
        "api_key",
        "clear_api_key",
        "max_archivo_mb",
        "local_model_configs",
    )
    parcial = {k: datos[k] for k in campos_permitidos if k in datos}
    saved = _aplicar_cambio_config_asistente(parcial)
    return jsonify({
        "status": "ok",
        "asistente": assistant_manager.get_public_status(saved),
    }), 200

@app.route('/api/asistente/modelos/descargar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_descargar_modelo():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    target = str(datos.get("modelo_local") or "").strip() if isinstance(datos, dict) else ""
    if target:
        if target not in LOCAL_MODELS and not is_valid_custom_model_id(target):
            return jsonify({"status": "error", "detalle": "Modelo local no válido."}), 400
        _aplicar_cambio_config_asistente({"modelo_local": target})
    else:
        target = obtener_config_asistente().get("modelo_local")
    res = assistant_manager.local_llm.start_prepare_async(target)
    estado = assistant_manager.get_public_status(obtener_config_asistente())
    return jsonify({
        "status": "ok" if res.get("ok") else "error",
        "detalle": res.get("message", ""),
        "asistente": estado,
    }), (200 if res.get("ok") else 409)

@app.route('/api/asistente/modelos/cancelar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_cancelar_descarga():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    res = assistant_manager.local_llm.cancel_download()
    return jsonify({
        "status": "ok",
        "detalle": res.get("message", ""),
        "asistente": assistant_manager.get_public_status(obtener_config_asistente()),
    }), 200

@app.route('/api/asistente/modelos/eliminar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_eliminar_modelo():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    target = str(datos.get("modelo_local") or "").strip() if isinstance(datos, dict) else ""
    if not target:
        target = obtener_config_asistente().get("modelo_local", "")
    exito, mensaje = assistant_manager.local_llm.delete_model(target)
    return jsonify({
        "status": "ok" if exito else "error",
        "detalle": mensaje,
        "asistente": assistant_manager.get_public_status(obtener_config_asistente()),
    }), (200 if exito else 400)

@app.route('/api/asistente/api/probar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_probar_api():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    if not isinstance(datos, dict):
        return jsonify({"status": "error", "ok": False, "detalle": "Solicitud no válida."}), 400
    prov = str(datos.get("proveedor_api") or "").strip().lower()
    typed_key = str(datos.get("api_key") or "").strip()
    model = str(datos.get("modelo_api") or "").strip()
    guardar = bool(datos.get("guardar", True))

    if guardar:
        parcial = {}
        if prov:
            parcial["proveedor_api"] = prov
        if model:
            parcial["modelo_api"] = model
        if typed_key:
            parcial["api_key"] = typed_key
        if datos.get("activar_modo_api"):
            parcial["modo"] = "api"
        if parcial:
            _aplicar_cambio_config_asistente(parcial)

    cfg = obtener_config_asistente()
    prov_eff = prov or cfg.get("proveedor_api", "gemini")
    key_eff = typed_key or (cfg.get("api_keys") or {}).get(prov_eff, "") or (
        cfg.get("api_key", "") if prov_eff == cfg.get("proveedor_api") else ""
    )
    model_eff = model or (cfg.get("api_models") or {}).get(prov_eff, "") or cfg.get("modelo_api", "")
    res = assistant_manager.test_api_connection(prov_eff, key_eff, model_eff)
    return jsonify({
        "status": "ok" if res.get("ok") else "error",
        "ok": bool(res.get("ok")),
        "detalle": res.get("message", ""),
        "asistente": assistant_manager.get_public_status(obtener_config_asistente()),
    }), (200 if res.get("ok") else 400)

@app.route('/api/asistente/api/modelos', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_modelos_api():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    if not isinstance(datos, dict):
        return jsonify({"status": "error", "ok": False, "models": [], "detalle": "Solicitud no válida."}), 400
    prov = str(datos.get("proveedor_api") or "").strip().lower()
    typed_key = str(datos.get("api_key") or "").strip()
    cfg = obtener_config_asistente()
    prov_eff = prov or cfg.get("proveedor_api", "gemini")
    key_eff = typed_key or (cfg.get("api_keys") or {}).get(prov_eff, "") or (
        cfg.get("api_key", "") if prov_eff == cfg.get("proveedor_api") else ""
    )
    res = assistant_manager.fetch_provider_models(prov_eff, key_eff)
    return jsonify({
        "status": "ok" if res.get("ok") else "error",
        "ok": bool(res.get("ok")),
        "live": bool(res.get("live")),
        "models": res.get("models", []),
        "default_model": res.get("default_model", ""),
        "detalle": res.get("message", ""),
    }), 200

@app.route('/api/ajustes', methods=['GET', 'POST'])
@requerir_login
def ruta_ajustes_web():
    if request.method == 'GET':
        return jsonify({
            "status": "ok",
            "ajustes": obtener_ajustes_visuales(),
            "version": APP_VERSION,
            "variant": get_edition_variant(),
            "has_assistant": asistente_disponible(),
        }), 200

    if not (_validar_mismo_origen() and _validar_csrf()):
        return jsonify({"error": "Token CSRF inválido o solicitud de origen no permitido."}), 403

    datos = request.get_json(silent=True) or {}
    if not isinstance(datos, dict):
        return jsonify({"status": "error", "detalle": "Datos no válidos."}), 400

    payload = {}
    if asistente_disponible() and "max_archivo_mb" in datos and datos.get("max_archivo_mb") is not None:
        payload["max_archivo_mb"] = datos.get("max_archivo_mb")

    new_pass = datos.get("new_password")
    if isinstance(new_pass, str) and new_pass.strip():
        cur_pass = str(datos.get("current_password") or "").strip()
        hash_guardado = config.get("seguridad", {}).get("token_hash", "")
        if not hash_guardado or not check_password_hash(hash_guardado, cur_pass):
            return jsonify({"status": "error", "detalle": "La contraseña actual no es correcta."}), 400
        payload["new_password"] = new_pass.strip()

    if not payload:
        return jsonify({
            "status": "ok",
            "ajustes": obtener_ajustes_visuales(),
            "password_changed": False,
            "relogin_required": False,
        }), 200

    res = actualizar_ajustes_visuales(payload)
    if not res.get("ok"):
        return jsonify({"status": "error", "detalle": res.get("message", "No se pudo guardar.")}), 400

    pwd_changed = bool(res.get("password_changed"))
    if pwd_changed:
        if assistant_manager is not None:
            assistant_manager.clear_session(session.get("chat_sid"))
        session.clear()

    return jsonify({
        "status": "ok",
        "ajustes": res.get("settings", obtener_ajustes_visuales()),
        "password_changed": pwd_changed,
        "relogin_required": pwd_changed,
    }), 200

@app.route('/api/asistente/confirmar', methods=['POST'])
@requerir_login
@requerir_csrf
def ruta_asistente_confirmar():
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    datos = request.get_json(silent=True) or {}
    token = str(datos.get("token") or "").strip()
    decision = str(datos.get("decision") or "").strip().lower()
    if decision not in ("confirm", "cancel"):
        return jsonify({"status": "error", "detalle": "Decisión no válida."}), 400
    res = assistant_manager.resolve_pending_action(
        session.get("chat_sid", ""), token, decision
    )
    return jsonify(res), (200 if res.get("status") == "ok" else 400)

@app.route('/api/asistente/archivo/<token>')
@requerir_login
def ruta_asistente_archivo(token):
    if not asistente_disponible():
        return _respuesta_asistente_no_disponible()
    cfg = obtener_config_asistente()
    max_bytes = int(cfg.get("max_archivo_mb", DEFAULT_MAX_FILE_MB) or DEFAULT_MAX_FILE_MB) * 1024 * 1024
    path, nombre = assistant_manager.file_store.resolve(token, max_bytes=max_bytes)
    if not path or not nombre:
        return jsonify({"error": "Archivo no encontrado o enlace expirado."}), 404
    resp = send_file(path, as_attachment=True, download_name=nombre, conditional=True)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp

if __name__ == '__main__':
    def _shutdown_handler(signum, frame):
        if assistant_manager is not None:
            assistant_manager.shutdown()
        raise SystemExit(0)

    for _sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if _sig is not None:
            try:
                signal.signal(_sig, _shutdown_handler)
            except (ValueError, OSError):
                pass

    host, puerto = obtener_host_puerto()
    try:
        app.run(host=host, port=puerto, debug=False, threaded=True)
    finally:
        if assistant_manager is not None:
            assistant_manager.shutdown()