from flask import Flask, jsonify, request  # <-- Añadimos 'request'
import subprocess
import json
import os

app = Flask(__name__)

def cargar_configuracion():
    ruta_config = os.path.join("config", "settings.json")
    with open(ruta_config, "r", encoding="utf-8") as archivo:
        return json.load(archivo)

@app.route('/ejecutar/<comando>')
def ejecutar_accion(comando):
    try:
        config = cargar_configuracion()
        
        # --- BARRERA DE SEGURIDAD ---
        token_servidor = config.get("seguridad", {}).get("token", "")
        token_recibido = request.args.get("token")
        
        if token_recibido != token_servidor:
            return jsonify({"error": "Acceso denegado. Credenciales inválidas."}), 401


        apps = config.get("aplicaciones", {})
        args = config.get("argumentos", {})

        if comando not in apps:
            return jsonify({"error": f"Comando '{comando}' no configurado"}), 404

        ruta_app = apps[comando]
        argumento_app = args.get(comando, "")

        if not os.path.exists(ruta_app):
            return jsonify({"error": "Ruta no encontrada"}), 404

        comando_final = f'"{ruta_app}" {argumento_app}'.strip()
        subprocess.Popen(comando_final, shell=True)
        
        return jsonify({"status": "Éxito", "mensaje": f"Ejecutando: {comando}"}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/sistema/apagar')
def apagar_pc():
    # Más adelante protegeremos esta ruta también
    os.system('shutdown /s /t 0')
    return jsonify({"status": "Éxito", "mensaje": "Apagando el sistema..."}), 200

if __name__ == '__main__':
    config = cargar_configuracion()
    app.run(
        host=config["servidor"]["host"], 
        port=config["servidor"]["puerto"]
    )