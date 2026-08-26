from plugins.system import apagar_equipo, reiniciar_equipo, suspender_equipo, bloquear_sesion, mostrar_escritorio
from flask import Flask, jsonify, request, render_template, redirect, url_for, session
from functools import wraps
import json
import os

from plugins.launcher import ejecutar_comando
from plugins.system import apagar_equipo, reiniciar_equipo, suspender_equipo, bloquear_sesion
from plugins.media import ajustar_volumen, alternar_reproduccion, cambiar_pista

app = Flask(__name__)
app.secret_key = "clave_secreta_javier_local"

def cargar_configuracion():
    # Carga settings.json local si existe, de lo contrario settings.example.json
    ruta_local = os.path.join("config", "settings.json")
    ruta_ejemplo = os.path.join("config", "settings.example.json")
    
    ruta_final = ruta_local if os.path.exists(ruta_local) else ruta_ejemplo
    with open(ruta_final, "r", encoding="utf-8") as archivo:
        return json.load(archivo)

def requerir_login(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        if session.get("autenticado"):
            return f(*args, **kwargs)
            
        config = cargar_configuracion()
        token_servidor = config.get("seguridad", {}).get("token", "")
        token_recibido = request.args.get("token")
        
        if token_recibido and token_recibido == token_servidor:
            return f(*args, **kwargs)
            
        if request.path.startswith('/api/'):
            return jsonify({"error": "Acceso denegado. Autenticación requerida."}), 401
            
        return redirect(url_for('login'))
    return decorada

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get("autenticado"):
        return redirect(url_for('panel_control'))

    error = None
    if request.method == 'POST':
        config = cargar_configuracion()
        token_servidor = config.get("seguridad", {}).get("token", "")
        clave_ingresada = request.form.get("password")
        
        if clave_ingresada == token_servidor:
            session["autenticado"] = True
            return redirect(url_for('panel_control'))
        else:
            error = "Token incorrecto"

    return render_template("login.html", error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@requerir_login
def panel_control():
    config = cargar_configuracion()
    acciones = config.get("acciones", {})
    return render_template("index.html", acciones=acciones)

# --- API ENDPOINTS ---

@app.route('/api/ejecutar/<id_accion>')
@requerir_login
def ruta_ejecutar(id_accion):
    config = cargar_configuracion()
    acciones = config.get("acciones", {})

    if id_accion not in acciones:
        return jsonify({"error": f"Acción '{id_accion}' no registrada."}), 404

    comando = acciones[id_accion].get("comando", "")
    exito, mensaje = ejecutar_comando(comando)
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)

@app.route('/api/sistema/<accion>')
@requerir_login
def ruta_sistema(accion):
    mapa = {
        "apagar": apagar_equipo,
        "reiniciar": reiniciar_equipo,
        "suspender": suspender_equipo,
        "bloquear": bloquear_sesion
    }
    
    if accion not in mapa:
        return jsonify({"error": "Acción de sistema no válida."}), 400

    exito, mensaje = mapa[accion]()
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)

@app.route('/api/media/<accion>')
@requerir_login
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
        return jsonify({"error": "Acción multimedia no válida."}), 400

    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)

if __name__ == '__main__':
    config = cargar_configuracion()
    app.run(
        host=config.get("servidor", {}).get("host", "0.0.0.0"),
        port=config.get("servidor", {}).get("puerto", 5001),
        debug=True
    )

@app.route('/api/sistema/<accion>')
@requerir_login
def ruta_sistema(accion):
    mapa = {
        "apagar": apagar_equipo,
        "reiniciar": reiniciar_equipo,
        "suspender": suspender_equipo,
        "bloquear": bloquear_sesion,
        "escritorio": mostrar_escritorio
    }
    
    if accion not in mapa:
        return jsonify({"error": "Acción de sistema no válida."}), 400

    exito, mensaje = mapa[accion]()
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), (200 if exito else 500)