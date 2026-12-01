# Proyecto J.A.V.I.E.R.
> **Just A Very Ingenious Execution Routine**

Servidor local para automatización de tareas, control multimedia y gestión remota del sistema operativo Windows mediante peticiones HTTP.

## Características
- Ejecución desacoplada de comandos, protocolos y herramientas de sistema sin dependencias de rutas fijas.
- Módulo multimedia nativo para control de volumen y reproducción mediante llamadas directas a la API de Windows.
- Gestión de energía y seguridad del SO (apagar, reiniciar, suspender, bloqueo de sesión).
- Dashboard web modular y categorizado para control desde dispositivos móviles.
- Autenticación mediante sesiones y endpoints protegidos.
- Ejecución silenciosa en segundo plano con inicio automático en Windows y auto-recarga resiliente durante el desarrollo.

## Tecnologías
- Python 3
- Flask
- Windows Win32 API (`ctypes` / `pywin32`)
- HTML5 / CSS3

## Control del Servicio (`javier.bat`)
Puedes abrir `javier.bat` con doble clic para usar el menú interactivo o ejecutarlo por consola:
```powershell
.\javier.bat start              # Inicia el supervisor en segundo plano
.\javier.bat status             # Muestra estado, PIDs y URLs de acceso local/LAN
.\javier.bat restart            # Reinicia el servidor manualmente
.\javier.bat stop               # Detiene el supervisor y el servidor
.\javier.bat logs               # Muestra las últimas líneas de logs/javier.log
.\javier.bat install-startup    # Activa el inicio automático con Windows
.\javier.bat uninstall-startup  # Desactiva el inicio automático con Windows
```

## Changelog

### v0.6.0
- Supervisor en Segundo Plano: Nuevo módulo `service.py` para ejecución invisible (`pythonw`), control de instancia única por mutex de Windows, recuperación ante fallos y logs rotativos en `logs/javier.log`.
- Auto-Recarga Resiliente en Vivo: Vigilancia automática de archivos `.py` con validación previa de sintaxis (`ast.parse`) que conserva activa la versión funcional si se guarda código con errores mientras se desarrolla.
- Sincronización Dinámica sin Corte: Recarga en caliente de `config/settings.json`, plantillas HTML y archivos estáticos en `main.py`, junto con rutas absolutas desacopladas del directorio de arranque.
- Auto-Inicio en Windows y Gestor Rápido: Registro automático en el inicio de sesión de Windows (`Startup\JAVIER.lnk`) y herramienta `javier.bat` con menú interactivo y comandos CLI.
- Arranque Temprano Seguro en Telemetría: Inicialización diferida de `wmi` en `plugins/telemetry.py` para evitar errores cuando los servicios de Windows aún están cargando al encender el PC.

### v0.5.0
- Gestor de Procesos en Tiempo Real: Nuevo módulo `plugins/processes.py` para monitoreo y administración activa de aplicaciones del sistema.
- Agrupación Inteligente y Métricas Agregadas: Consolidación de subprocesos/instancias bajo el proceso padre con cálculo unificado de RAM, CPU e I/O.
- Filtrado y Ordenamiento Dinámico: Capacidad de ordenar en vivo por uso de RAM, CPU o I/O desde el frontend.
- Vista Colapsable / Expandible: Panel responsivo con visualización compacta (Top 3) y modo extendido de inspección (Top 10).
- Terminación Segura de Procesos: Endpoint `/api/procesos/matar/<nombre>` con ejecución forzada en árbol (`taskkill /F /T`) y lista de exclusión para procesos críticos del sistema operativo.

### v0.4.5
- Implementación de eguridad en Setup (PIN Efímero) Generación de código temporal único en consola local para impedir secuestros remotos del asistente `/setup`.
- Desacople Frontend Creación de `static/js/auth.js` eliminando scripts embebidos en plantillas HTML.
- Unificación Visual Estandarización de componentes de entrada (`.pin-input` y `.password-wrapper`) en `styles.css`.

### v0.4.4
- Implementación de la vista `/setup` para inicialización visual del sistema sin manipulación manual de archivos.
- Seguridad criptográfica Implementación de hashing automático de credenciales con `scrypt` (`werkzeug.security`) y protección de cookies de sesión (`HttpOnly`, `SameSite=Lax`).
- Implementación de soporte multidispositivo gestión concurrente de sesiones autenticadas sin requerir dependencias externas.  

### v0.4.3
- Mejora de UX en Autenticación: Incorporación del toggle de visibilidad (mostrar/ocultar) para el campo de contraseña/token en la vista de login.
- Ajustes de UI: Nuevo componente `.password-wrapper` en `static/css/styles.css` para el posicionamiento responsivo del botón de alternancia.

### v0.4.2
- Fix: Restauración del dispatcher de eventos `enviar()` en `static/js/dashboard.js` para controles de sistema y medios. 

### v0.4.1
- Desacople completo de la capa de presentación en `static/css/styles.css`.
- Rediseño visual del dashboard y login con estética glassmorphism, micro-animaciones táctiles y transiciones fluidas en barras de estado.
- Optimización de espaciados, feedback de interacción y manejo de errores visuales.

### v0.4.0
- Módulo de telemetría de hardware en tiempo real (`plugins/telemetry.py`).
- Monitorización de porcentaje de CPU, uso/capacidad de memoria RAM y carga/temperatura de GPU.
- Desacople del cliente frontend en `static/js/dashboard.js` con polling asíncrono.

### v0.3.0
- Módulo multimedia nativo para control de volumen y reproducción mediante la API de Windows.
- Gestión de energía y accesos del sistema (bloqueo, suspensión, escritorio, reinicio y apagado).
- Rediseño modular del panel táctil web con separación por categorías funcionales.
- Eliminación de dependencias de rutas fijas y creación de `settings.example.json`.

### v0.2.1
- Formulario de autenticación web y gestión de acceso mediante sesiones.
- Corrección en la protección de endpoints y eliminación de tokens expuestos en la interfaz.

### v0.2.0
- Interfaz web táctil para control remoto desde dispositivos externos.
- Carga dinámica de botones basada en configuración.

### v0.1.2
- Modularización de funciones en el directorio `plugins/`.
- Implementación de decorador de autenticación para reutilizar la validación de tokens.

### v0.1.1
- Se añadió autenticación por token en las peticiones.
- Se actualizó el lector de configuración para soportar rutas dinámicas.

### v0.1.0
- Estructura base del servidor y desacople de rutas.