from flask import Flask, jsonify, request
from functools import wraps
import json
import os

from plugins.launcher import ejecutar_aplicacion
from plugins.system import apagar_equipo

app = Flask(__name__)

def cargar_configuracion():
    ruta_config = os.path.join("config", "settings.json")
    with open(ruta_config, "r", encoding="utf-8") as archivo:
        return json.load(archivo)

# Decorador para validar el token en cualquier ruta
def requerir_token(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        config = cargar_configuracion()
        token_servidor = config.get("seguridad", {}).get("token", "")
        token_recibido = request.args.get("token")
        
        if not token_recibido or token_recibido != token_servidor:
            return jsonify({"error": "Acceso denegado. Token invalido o ausente."}), 401
        return f(*args, **kwargs)
    return decorada

@app.route('/ejecutar/<comando>')
@requerir_token
def ruta_ejecutar(comando):
    config = cargar_configuracion()
    apps = config.get("aplicaciones", {})
    args = config.get("argumentos", {})

    if comando not in apps:
        return jsonify({"error": f"Comando '{comando}' no encontrado en la configuracion."}), 404

    exito, mensaje = ejecutar_aplicacion(apps[comando], args.get(comando, ""))
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), codigo_http

@app.route('/sistema/apagar')
@requerir_token
def ruta_apagar():
    exito, mensaje = apagar_equipo()
    codigo_http = 200 if exito else 500
    return jsonify({"status": "ok" if exito else "error", "detalle": mensaje}), codigo_http

if __name__ == '__main__':
    config = cargar_configuracion()
    app.run(
        host=config["servidor"]["host"],
        port=config["servidor"]["puerto"]
    )