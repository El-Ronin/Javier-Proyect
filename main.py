from flask import Flask, jsonify
import subprocess
import json
import os

app = Flask(__name__)

def cargar_configuracion():
    # Lee el archivo JSON dinámicamente
    ruta_config = os.path.join("config", "settings.json")
    with open(ruta_config, "r", encoding="utf-8") as archivo:
        return json.load(archivo)

# Enrutador Maestro Dinámico
@app.route('/ejecutar/<comando>')
def ejecutar_accion(comando):
    try:
        config = cargar_configuracion()
        apps = config.get("aplicaciones", {})
        args = config.get("argumentos", {})

        # 1. Verifica si el comando existe en el JSON
        if comando not in apps:
            return jsonify({"error": f"Comando '{comando}' no configurado en settings.json"}), 404

        ruta_app = apps[comando]
        argumento_app = args.get(comando, "")

        # 2. Verifica si el archivo realmente existe en el PC del usuario
        if not os.path.exists(ruta_app):
            return jsonify({"error": f"La ruta no existe en este equipo: {ruta_app}"}), 404

        # 3. Ejecuta la aplicación
        comando_final = f'"{ruta_app}" {argumento_app}'.strip()
        subprocess.Popen(comando_final, shell=True)
        
        return jsonify({"status": "Éxito", "mensaje": f"Ejecutando: {comando}"}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# Acción de sistema independiente
@app.route('/sistema/apagar')
def apagar_pc():
    os.system('shutdown /s /t 0')
    return jsonify({"status": "Éxito", "mensaje": "Apagando el sistema..."}), 200

if __name__ == '__main__':
    # Arranca el servidor con los datos del JSON
    config = cargar_configuracion()
    app.run(
        host=config["servidor"]["host"], 
        port=config["servidor"]["puerto"]
    )