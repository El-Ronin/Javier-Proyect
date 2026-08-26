from flask import Flask, jsonify, request, render_template, redirect, url_for, session
from functools import wraps
import json
import os

from plugins.launcher import ejecutar_aplicacion
from plugins.system import apagar_equipo

app = Flask(__name__)
app.secret_key = "clave_secreta_javier_local"

def cargar_configuracion():
    ruta_config = os.path.join("config", "settings.json")
    with open(ruta_config, "r", encoding="utf-8") as archivo:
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
            
        if request.path.startswith('/ejecutar') or request.path.startswith('/sistema'):
            return jsonify({"error": "Acceso denegado. Autenticacion requerida."}), 401
            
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
    apps = list(config.get("aplicaciones", {}).keys())
    return render_template("index.html", apps=apps)

@app.route('/ejecutar/<comando>')
@requerir_login
def ruta_ejecutar(comando):
    config = cargar_configuracion()
    apps = config.get("aplicaciones", {})
    args = config.get("argumentos", {})

    if comando not in apps:
        return jsonify({"error": f"Comando '{comando}' no encontrado."}), 404

    exito, mensaje = ejecutar_aplicacion(apps[comando], args.get(comando, ""))
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), codigo_http

@app.route('/sistema/apagar')
@requerir_login
def ruta_apagar():
    exito, mensaje = apagar_equipo()
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), codigo_http

if __name__ == '__main__':
    config = cargar_configuracion()
    app.run(
        host=config["servidor"]["host"],
        port=config["servidor"]["puerto"],
        debug=True
    )