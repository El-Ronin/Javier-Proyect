from flask import Flask, jsonify
import subprocess
import json
import os

app = Flask(__name__)

def cargar_config():
    with open("config.json", "r", encoding="utf-8") as f:
        return json.load(f)

# Ejecutor generico de aplicaciones
@app.route('/app/<nombre>')
def lanzar_app(nombre):
    config = cargar_config()
    apps = config.get("apps", {})
    
    if nombre not in apps:
        return jsonify({"status": "error", "mensaje": f"App '{nombre}' no configurada."}), 404
        
    app_info = apps[nombre]
    ruta = app_info["path"]
    argumentos = app_info.get("args", "")
    
    if not os.path.exists(ruta):
        return jsonify({"status": "error", "mensaje": "Ruta no encontrada en disco."}), 404
        
    try:
        comando = f'"{ruta}" {argumentos}'.strip()
        subprocess.Popen(comando, shell=True)
        return jsonify({"status": "ok", "mensaje": f"Protocolo {nombre} ejecutado."}), 200
    except Exception as e:
        return jsonify({"status": "error", "detalle": str(e)}), 500

# Control de Sistema
@app.route('/sistema/apagar')
def apagar_pc():
    try:
        os.system('shutdown /s /t 0')
        return jsonify({"status": "ok", "mensaje": "Apagando sistema..."}), 200
    except Exception as e:
        return jsonify({"status": "error", "detalle": str(e)}), 500

if __name__ == '__main__':
    config_servidor = cargar_config().get("server", {"host": "0.0.0.0", "port": 5000})
    app.run(host=config_servidor["host"], port=config_servidor["port"])