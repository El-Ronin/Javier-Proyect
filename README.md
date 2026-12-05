# Proyecto J.A.V.I.E.R.
> **Just A Very Ingenious Execution Routine**

Servidor local para automatización de tareas, control multimedia y gestión remota del sistema operativo Windows mediante peticiones HTTP.

## Descarga e Instalación (Windows)

Puedes usar **J.A.V.I.E.R.** sin necesidad de instalar Python mediante cualquiera de sus dos ediciones oficiales (ambas comparten tu configuración en `%APPDATA%\JAVIER\`):

| Edición | Descarga Directa | Ideal para... | Dónde guarda su configuración |
| :--- | :--- | :--- | :--- |
| **J.A.V.I.E.R. AI — Instalador** | [**Descargar `JAVIER-AI-Setup.exe`**](https://github.com/El-Ronin/Javier-Proyect/releases/latest/download/JAVIER-AI-Setup.exe) | Incluye el **Asistente IA** (chat web, archivos por lenguaje natural, cierre de apps y apagado programado, local 1B–3B o API gratuita). | `%APPDATA%\JAVIER\` |
| **J.A.V.I.E.R. AI — Portable** | [**Descargar `JAVIER-AI-Portable.exe`**](https://github.com/El-Ronin/Javier-Proyect/releases/latest/download/JAVIER-AI-Portable.exe) | Edición completa con **Asistente IA** en un solo `.exe` sin instalación. | Junto al `.exe` (`config/`, `logs/`, `ai/`) |
| **J.A.V.I.E.R. Estándar — Instalador (Sin IA)** | [**Descargar `JAVIER-Setup.exe`**](https://github.com/El-Ronin/Javier-Proyect/releases/latest/download/JAVIER-Setup.exe) | Paquete ligero clásico sin módulos de IA (telemetría, multimedia, procesos, energía, túnel y portal). | `%APPDATA%\JAVIER\` |
| **J.A.V.I.E.R. Estándar — Portable (Sin IA)** | [**Descargar `JAVIER-Portable.exe`**](https://github.com/El-Ronin/Javier-Proyect/releases/latest/download/JAVIER-Portable.exe) | Paquete ligero clásico sin instalación. | Junto al `.exe` (`config/` y `logs/`) |
| **Código Fuente (Desarrollo)** | `git clone https://github.com/El-Ronin/Javier-Proyect.git` | Desarrollar y probar cambios en vivo mediante `javier.bat` / `service.py` (usa `JAVIER_EDITION=standard` para simular la edición sin IA). | Carpeta del repositorio |

> **Configuración local (`settings.json`):** `config/settings.json` está excluido de Git (`.gitignore`). Se crea automáticamente durante la instalación en Windows (`%APPDATA%\JAVIER\config\settings.json`), en el primer arranque portable/desarrollo, o manualmente ejecutando `python scripts/init_settings.py` sin sobrescribir configuraciones previas.

> **Nota sobre Windows SmartScreen:** Al ser un proyecto de código abierto sin certificado comercial de pago, la primera vez que abras un `.exe` descargado, Windows puede mostrar una advertencia. Haz clic en **"Más información"** → **"Ejecutar de todas formas"**.

### Bandeja del Sistema, Acceso Global, PIN Inicial y Auto-Actualización
- **Link Permanente Global (portal en GitHub Pages):** El link de Cloudflare cambia cada vez que se reinicia el túnel; por eso J.A.V.I.E.R. te da un link que **nunca cambia**: `https://el-ronin.github.io/Javier-Proyect/#<llave>`. Al arrancar (y cada vez que el túnel obtiene una URL nueva) la app publica la dirección actual **cifrada con AES-256-GCM**; el portal la descifra en tu navegador, muestra una **pantalla de espera en vivo** si tu PC aún no está lista y te redirige al panel en cuanto responde. Cópialo o escanea su **código QR** desde la ventana de estado o el menú de la bandeja (*Copiar Link Permanente*).
  - **Privacidad:** la llave (128 bits, generada al azar en tu PC y guardada en `config["portal"]["llave"]`) va en el fragmento `#`, que los navegadores nunca envían a ningún servidor. El relay (`ntfy.sh`, tema anónimo derivado de la llave) y GitHub Pages solo ven texto cifrado. Aun así, quien tenga el link llega a la pantalla de login, así que trátalo como una dirección privada; si se filtra, usa *Avanzado → Regenerar llave*.
  - **Activar el portal (una sola vez, dueño del repo):** en GitHub → *Settings → Pages → Build and deployment → Source: **GitHub Actions***. El workflow `.github/workflows/pages.yml` publica la carpeta `docs/` en cada push a `main`.
- **Acceso Global fuera de la red local (Cloudflare HTTPS):** Al configurar tu contraseña inicial, J.A.V.I.E.R. descarga automáticamente el motor oficial de Cloudflare Tunnel (`cloudflared`) y crea un túnel HTTPS cifrado sin necesidad de abrir puertos en el router ni lidiar con CGNAT. Desde la ventana de estado o el icono de la bandeja puedes copiar, abrir o regenerar tu link público (`https://*.trycloudflare.com`).
- **Seguridad para exposición en Internet:** El asistente inicial `/setup` bloquea peticiones externas provenientes del túnel (`403`) para que solo se configure localmente, y el formulario `/login` incluye bloqueo temporal por fuerza bruta (máximo 5 intentos fallidos por IP cada 5 minutos).
- **Icono en la bandeja del sistema (junto al reloj):** Permite abrir el panel web, copiar la URL global HTTPS o LAN para conectar tu móvil, activar o desactivar el acceso global y el inicio con Windows, revisar logs y buscar actualizaciones.
- **PIN de configuración inicial:** En el primer arranque sin contraseña configurada, se abre automáticamente la ventana de estado mostrando tu PIN temporal y el acceso directo a `/setup`.
- **Actualizaciones automáticas con confirmación:** Tanto la edición instalada como la portable comprueban automáticamente si existe una versión más nueva en [GitHub Releases](https://github.com/El-Ronin/Javier-Proyect/releases/latest). Si hay una actualización disponible, te notifican y preguntan si deseas descargarla y aplicarla al instante sin perder tu configuración.

## Características
- **Asistente J.A.V.I.E.R. en el panel web:** Burbuja flotante de chat en el panel remoto para pedir y descargar archivos personales de tu PC (ej. *"envíame el documento del escritorio"*), cerrar aplicaciones por nombre, consultar el estado del hardware, liberar la memoria RAM del modelo manualmente y programar o cancelar apagados/reinicios.
- **IA híbrida configurable visualmente (Local bajo demanda o API externa):** En la pestaña dedicada *Modelos IA* y en *Avanzado → Asistente J.A.V.I.E.R.* de la app de escritorio puedes descargar modelos **1B–3B** (`Qwen 2.5 3B` / `1.5B` o `Llama 3.2 1B`), incorporar modelos propios `.gguf` (archivo, URL o paquete offline en `ai_bundles/`), ajustar ventana de contexto y modo CPU/GPU con diagnóstico de hardware, o usar API externa (**Google Gemini**, **Groq**, **OpenRouter**, **Cerebras**, **Mistral AI**, **GitHub Models**, **OpenAI** o **DeepSeek**).
- Ejecución desacoplada de comandos, protocolos y herramientas de sistema sin dependencias de rutas fijas.
- Módulo multimedia nativo para control de volumen y reproducción mediante llamadas directas a la API de Windows.
- Gestión de energía y seguridad del SO (apagar, reiniciar, suspender, bloqueo de sesión).
- Dashboard web modular, fluido y altamente personalizable (temas oscuro/claro/automático con transición circular, paletas de acento, densidad, efecto cristal, columnas y tarjetas ocultables) con sincronización automática.
- Autenticación mediante sesiones, protección contra fuerza bruta en login y endpoints protegidos.
- Acceso remoto global mediante túnel HTTPS integrado de Cloudflare (`plugins/tunnel.py`), sin apertura de puertos.
- Ejecución silenciosa en segundo plano con inicio automático en Windows y auto-recarga resiliente durante el desarrollo.
- Empaquetado autónomo (`.exe` instalador y portable), interfaz en bandeja del sistema y auto-actualizador conectado a GitHub Releases.

## Tecnologías
- Python 3
- Flask / Werkzeug
- Windows Win32 API (`ctypes` / `pywin32`) & `pywebview` (Edge WebView2)
- PyInstaller / Inno Setup 6
- HTML5 / CSS3

## Empaquetado y Publicación de Releases
- **Compilación local** (requiere `pyinstaller` en el entorno virtual e Inno Setup 6):
  ```powershell
  .\build_release.ps1                  # Compila ambas ediciones (standard + ai)
  .\build_release.ps1 -Variant ai      # Solo J.A.V.I.E.R. AI
  .\build_release.ps1 -Variant standard # Solo J.A.V.I.E.R. Estándar (sin IA)
  ```
  Genera en `dist\release\`: `JAVIER-Setup.exe`, `JAVIER-Portable.exe`, `JAVIER-AI-Setup.exe`, `JAVIER-AI-Portable.exe` y `SHA256SUMS.txt`.
- **Publicación automática en GitHub:** Al subir un tag con formato `v*` (por ejemplo `git tag v1.0.0 && git push --tags`), el workflow `.github/workflows/release.yml` compila ambas ediciones (Estándar y AI) en Windows y publica el Release con los 4 ejecutables listos para descargar.

## Control del Servicio en Desarrollo (`javier.bat`)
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

### v1.0.3
- **Descarga resiliente y paquetes locales offline (`plugins/ai_local.py`, `ai_bundles/`, `scripts/build_packages.py`)**: Respaldo web sin API de GitHub (`releases/latest` + `expanded_assets`) para evitar límites de tasa al obtener `llama.cpp`, descargas reanudables HTTP `Range` (`206 Partial Content`) con espejos de respaldo en Hugging Face, soporte automático para paquetes comprimidos offline en `ai_bundles/` / `ai/bundles/`, y diagnóstico legible desde `llama-server.log`.
- **Pestaña dedicada *Modelos IA* y modelos propios `.gguf` (`templates/desktop.html`, `static/css/desktop.css`, `static/js/desktop.js`, `desktop_app.py`, `static/js/dashboard.js`)**: Nueva vista dedicada con recursos del equipo en vivo, ubicación exacta de `ai/models` con botones de acceso rápido, origen de descarga de cada modelo y flujo completo para importar archivos `.gguf`/`.zip`, descargar desde URLs confiables o detectar modelos añadidos manualmente.
- **Inspector GGUF y ventana de configuración con comparativa de hardware (`plugins/local_hardware.py`, `plugins/assistant.py`, `main.py`)**: Lectura directa de metadatos binarios GGUF, perfilador de CPU/RAM/GPU/VRAM en Windows y modal interactivo para configurar ventana de contexto en tokens, modo Solo CPU / GPU Dedicada, límite de VRAM e hilos, con clasificación de viabilidad en 4 niveles (*Óptimo · Sobrado*, *Suficiente · Justo*, *Limitado · Con problemas* y *Deficiente · Riesgo por no cumplir el mínimo*).
- **Centralización de constantes y eliminación de hardcodes (`version.py`, `runtime_paths.py`, `service.py`, `javier.bat`, `plugins/`, `templates/`, `static/js/`)**: Unificación de puertos, modelos y proveedores por defecto, URLs del proyecto y rutas del sistema en fuentes únicas de verdad.
- **Cifrado de secretos en reposo con Windows DPAPI (`plugins/secret_store.py`, `main.py`, `scripts/build_packages.py`)**: Protección transparente en `settings.json` para API keys (`asistente.api_key`, `asistente.api_keys`) y token de Cloudflare Tunnel (`tunel.token`), con migración automática de configuraciones previas en texto plano.

### v1.0.2
- **Ajustes remotos y memoria persistente de APIs (`main.py`, `templates/index.html`, `static/js/dashboard.js`, `plugins/assistant.py`)**: Modal de ajustes remotos en el panel web con gestión de modelos locales, memoria independiente de claves y modelos por proveedor API, cambio rápido de motor desde el chat y compatibilidad ampliada con `llama.cpp` y Gemini.

### v1.0.1
- **Asistente flotante con lista de capacidades y liberación manual de RAM (`templates/index.html`, `static/css/styles.css`, `static/js/dashboard.js`)**: El asistente IA ahora vive como una burbuja flotante profesional en la esquina inferior derecha del panel web con saludo claro de capacidades, controles manuales para descargar el modelo local de la memoria RAM tanto en el chat como en la barra superior, y banner de apagado programado siempre visible.
- **8 proveedores de API y selector progresivo con carga en vivo (`plugins/assistant.py`, `desktop_app.py`, `templates/desktop.html`, `static/js/desktop.js`)**: Soporte para **Google Gemini**, **Groq**, **OpenRouter**, **Cerebras**, **Mistral AI**, **GitHub Models**, **OpenAI** y **DeepSeek**; la caja de modelo aparece al ingresar tu API key y permite consultar los modelos reales disponibles desde la API.
- **Acceso Global + QR unificados (`templates/desktop.html`, `static/js/desktop.js`, `desktop_app.py`)**: Una sola tarjeta combinada para Link Permanente, código QR ampliable y Cloudflare HTTPS, y un único interruptor en *General* junto a *Iniciar automáticamente con Windows*.
- **Ventana visual de configuración (`main.py`, `desktop_app.py`, `templates/desktop.html`)**: Nuevo botón *Configurar ajustes (Visual)* en *Avanzado* para modificar red/puerto, dominio fijo y token de Cloudflare, límite de archivos por chat y contraseña del panel web sin editar `settings.json` manualmente, manteniendo el acceso directo dinámico a su carpeta.

### v1.0.0
- **Asistente J.A.V.I.E.R. en el panel web (`templates/index.html`, `static/js/dashboard.js`, `plugins/assistant.py`)**: Nueva burbuja flotante de chat conversacional en el panel remoto capaz de buscar y enviar archivos personales con enlace de descarga seguro (*"envíame el documento del escritorio"*), listar/cerrar aplicaciones por nombre, liberar memoria RAM manualmente, consultar telemetría, controlar multimedia y programar o cancelar apagados (`POST /api/sistema/programar-apagado` y `POST /api/sistema/cancelar-apagado`).
- **Búsqueda segura de archivos y tokens temporales (`plugins/files.py`)**: Resolución nativa de carpetas personales de Windows (Escritorio, Documentos, Descargas, Imágenes, Música, Videos incluyendo rutas OneDrive), coincidencia difusa por nombre/tipo/carpeta, bloqueo de traversal, enlaces simbólicos y archivos sensibles (`.env`, `.key`, `settings.json`, `.ssh`), y descargas con token efímero (`/api/asistente/archivo/<token>`).
- **Motor local 1B–3B bajo demanda (`plugins/ai_local.py`)**: Integración con `llama.cpp` (`llama-server.exe` en `127.0.0.1`) y catálogo de modelos GGUF 1B–3B (`Qwen 2.5 3B`, `Qwen 2.5 1.5B`, `Llama 3.2 1B`). Consume **0 MB de RAM cuando está en reposo**, arranca solo al chatear y se libera automáticamente tras inactividad o con *Dormir IA*.
- **Soporte para APIs gratuitas y configuración visual en *Avanzado* (`desktop_app.py`, `templates/desktop.html`, `static/js/desktop.js`)**: Nueva tarjeta *Asistente J.A.V.I.E.R. (IA)* en la pestaña *Avanzado* de la app de escritorio para elegir visualmente entre **Local 1B–3B (Bajo demanda)** o **API Gratuita** (**Google Gemini** vía Interactions API v1, **Groq** u **OpenRouter** `:free`), descargar/eliminar modelos locales y probar la API key al instante.
- **Ediciones diferenciadas desde un único código base (`scripts/build_packages.py`, `installer/javier.iss`, `updater.py`, `runtime_paths.py`)**: Empaquetado independiente para **J.A.V.I.E.R. Estándar (Sin IA)** (`JAVIER-Setup.exe` / `JAVIER-Portable.exe`, excluyendo los módulos de IA) y **J.A.V.I.E.R. AI** (`JAVIER-AI-Setup.exe` / `JAVIER-AI-Portable.exe`), con auto-actualizador consciente de la edición y configuración compartida en `%APPDATA%\JAVIER\`.
- **Resiliencia de Link Permanente tras reinicios e inicialización de configuración (`plugins/portal.py`, `plugins/tunnel.py`, `docs/portal.js`, `scripts/init_settings.py`, `installer/javier.iss`)**: Reintentos automáticos del túnel si Windows inicia antes que la red, espera de registro antes de publicar URL, acoplamiento inteligente entre Link Permanente y Cloudflare HTTPS, modal ampliado de QR con zona de silencio estándar, historial preservado en el portal (`location.assign` + recuperación automática), escritura atómica y creación automática/no destructiva de `settings.json` durante la instalación y primer arranque.

### v0.8.8
- **Protección CSRF y endpoints destructivos solo por `POST` (`main.py`, `templates/`, `static/js/dashboard.js`)**: Tokens CSRF por sesión, validación de mismo origen (`Origin`, `Referer`, `Sec-Fetch-Site`), rotación de sesión en `/login` y `/setup`, y restricción a `POST` en `/logout`, `/api/sistema/*` y `/api/media/*`.
- **Integridad criptográfica y actualización segura (`updater.py`, `plugins/tunnel.py`)**: Validación estricta de URLs, versiones y nombres de release; verificación obligatoria `SHA256SUMS.txt` en actualizaciones; descarga de `cloudflared.exe` validada por SHA-256 y firma Authenticode de `Cloudflare, Inc.`; y scripts `.cmd` estáticos sin interpolación de rutas o PIDs.
- **Gestión segura de procesos (`plugins/processes.py`)**: Reemplazo de `taskkill` por terminación exacta vía `psutil`, bloqueando comodines, modificadores y procesos críticos adicionales (`winlogon.exe`, `lsaiso.exe`).
- **Endurecimiento de CI y configuración (`config/settings.json`, `.github/workflows/release.yml`)**: Desvinculación de `config/settings.json` del índice de Git, mitigación de inyección en el workflow de release mediante variables de entorno y nueva suite de pruebas de regresión (`tests/test_security_fixes.py`).

### v0.8.7
- **Link Permanente Global (Opción A)**: Nuevo portal estático en GitHub Pages (`docs/`, `https://el-ronin.github.io/Javier-Proyect/#<llave>`) que descifra en el navegador la URL actual del túnel y redirige al panel solo cuando `/api/ping` confirma que tu PC responde.
- **Actualización cifrada automática del túnel (`plugins/portal.py`)**: Al arrancar y ante cada URL nueva de Cloudflare, J.A.V.I.E.R. publica la dirección cifrada (AES-256-GCM, llave de 128 bits local) en un tema anónimo del relay; incluye reintentos con espera creciente, latido cada 20 min, aviso de "PC offline" al cerrar y regeneración de llave.
- **Pantalla de espera en vivo**: El portal usa Server-Sent Events (con respaldo por polling), muestra la última señal de tu PC y se actualiza solo hasta que el túnel esté listo.
- **Código QR y controles en la ventana de estado**: Nueva tarjeta *Link Permanente* con QR, copiar/abrir, interruptor de activación, estado de publicación en *Avanzado*, regenerar llave con doble confirmación y opción *Copiar Link Permanente* en la bandeja.
- **Seguridad**: `/api/ping` admite CORS solo desde el origen del portal; el portal solo acepta destinos `https://` sin credenciales y usa una política CSP estricta. Nuevas dependencias: `cryptography` y `segno`. Pruebas de interoperabilidad Python ↔ WebCrypto en `tests/`.

### v0.8.6
- **Cambio de Tema con Transición Radial Circular (`View Transitions API`)**: Al alternar entre Modo Oscuro, Modo Claro o Automático (en panel, login y setup), el nuevo tema se expande suavemente desde el botón pulsado, con ícono SVG Sol/Luna animado, fondo ambiental con orbes dinámicos y *cross-fade* fluido de respaldo.
- **Panel de Personalización en Vivo (`templates/index.html`, `static/css/styles.css`, `static/js/dashboard.js`, `main.py`)**: Nuevo panel deslizante (lateral en PC/tablet y *bottom sheet* en celular) para ajustar modo de tema (Oscuro / Claro / Auto), 5 paletas de acento (Azul, Violeta, Verde, Ámbar, Rosa), densidad de interfaz, intensidad de cristal (*glassmorphism*), columnas en escritorio (`Auto`, `1`, `2`, `3`), nivel de animaciones y visibilidad individual de tarjetas, persistido en `localStorage` y `/api/ui-prefs`.
- **Interfaz Web Más Fluida y Responsiva**: Reordenamiento de tarjetas con animación **FLIP**, acordeón suave al contraer/expandir, actualización *in-place* sin parpadeo en la lista de procesos, barras de telemetría con cambio de color según carga, íconos SVG consistentes, barra superior *sticky* y notificaciones flotantes (*toast*).

### v0.8.5
- **Interfaz de Escritorio Fluida a 60 FPS (`pywebview` / Edge WebView2)**: Migración desde CustomTkinter a **Edge WebView2** nativo de Windows 11 con ventana *frameless* personalizada, esquinas redondeadas DWM y transiciones aceleradas por GPU (`cubic-bezier`).
- **Cambio de Tema Sin Parpadeo**: Alternancia instantánea entre Modo Oscuro y Modo Claro mediante *cross-fade* CSS suave (`280ms`), eliminando por completo el cierre y reapertura de la ventana al cambiar de tema.
- **Micro-Animaciones y UX Pulida (`templates/desktop.html`, `static/css/desktop.css`, `static/js/desktop.js`)**: Pestañas con píldora deslizante animada (`General` / `Avanzado`), barras de telemetría en vivo fluidas, interruptores suaves, notificaciones *toast* al copiar enlaces, modales de ayuda `(?)` y diálogo de actualización con desenfoque de fondo (*backdrop blur*).

### v0.8.4
- **Rediseño Completo de la App de Escritorio (`desktop_app.py`)**: Nueva interfaz moderna construida con **CustomTkinter** (tarjetas redondeadas, interruptores `CTkSwitch`, botones con hover y diálogo de actualización renovado con barra de progreso).
- **Pestañas General y Avanzado + Pop-ups de Ayuda `(?)`**: Vista **General** limpia con mini telemetría en vivo (CPU/RAM/GPU mientras la ventana está abierta), tarjeta de Acceso Global y switches principales; pestaña **Avanzado** con datos de red local/puerto, modo de túnel, acceso directo a carpeta de datos y logs; además de botones `(?)` con explicaciones claras.
- **Modo Claro y Oscuro Sincronizado**: Botón `☀️ / 🌙` en la cabecera de la app de escritorio sincronizado con la preferencia de tema del panel web (`config["ui"]["theme"]`).

### v0.8.3
- **Rediseño Visual Responsivo y Temas Claro / Oscuro "Tech" (`static/css/styles.css`)**: Nueva interfaz adaptable para celulares, tablets y monitores de gran tamaño con alternancia instantánea entre modo oscuro y claro manteniendo la estética glassmorphism tecnológica en dashboard, login y setup.
- **Tarjetas Interactivas, Ordenables y Fijables con Memoria (`templates/index.html`, `static/js/dashboard.js`, `main.py`)**: Arrastrar y soltar compatible con mouse y pantallas táctiles (`⋮⋮`), controles rápidos (`↑`/`↓`, `📌` fijar arriba, `▾` contraer), modal de ayuda rápida (`?`), y persistencia automática en navegador (`localStorage`) + servidor (`/api/ui-prefs`).
- **Limpieza del Panel**: Eliminación de la sección *Acciones de Entorno* (`plugins/launcher.py` y `/api/ejecutar/<id>`) para dejar el panel enfocado en telemetría, multimedia, procesos y energía.

### v0.8.2
- **Enlace Exclusivo de Puerto y Fallback Automático (`desktop_app.py`)**: Reemplazo del socket de Werkzeug con `SO_EXCLUSIVEADDRUSE` en Windows (`_ExclusiveWSGIServer`) para impedir colisiones silenciosas con otras apps en el puerto `5001` (`ERR_INVALID_HTTP_RESPONSE`) y selección automática de un puerto libre (`5001..5026`) si el predeterminado está ocupado.
- **Endpoint de Identidad (`main.py`)**: Nuevo endpoint `/api/ping` (`{"app": "JAVIER", "status": "ok", "version": "..."}`) y mejora visual en la tarjeta de Acceso Global de la ventana de estado.

### v0.8.1
- **Fix Auto-Actualización Silenciosa (`installer/javier.iss`, `updater.py`, `desktop_app.py`)**: Corrección de la condición de carrera con `AppMutex` en actualizaciones silenciosas (`/VERYSILENT`), sincronización previa de cierre de proceso en `PrepareToInstall` y en script auxiliar `.cmd`, liberación explícita del mutex al cerrar y apertura automática de la ventana de estado al finalizar la actualización.

### v0.8.0
- **Acceso Global HTTPS Integrado (`plugins/tunnel.py`)**: Nuevo gestor de Cloudflare Tunnel que descarga automáticamente `cloudflared` en `DATA_DIR/bin/` al primer uso, expone el servidor de forma segura mediante HTTPS (`https://*.trycloudflare.com`) sin abrir puertos ni depender de IP pública, y se reconecta automáticamente ante caídas de red (con soporte opcional de token/dominio fijo en `config["tunel"]`).
- **Controles de Acceso Global en UI y Bandeja (`desktop_app.py`)**: Tarjeta en vivo en la ventana de estado para ver, copiar, abrir o regenerar el link global y activar/desactivar el túnel desde la ventana o el menú de la bandeja del sistema; incluye detección amigable si el puerto local ya está en uso.
- **Endurecimiento de Seguridad para Internet (`main.py`)**: Bloqueo remoto (`403`) del asistente `/setup` cuando se accede a través del túnel y límite anti fuerza bruta en `POST /login` (máximo 5 intentos fallidos cada 5 minutos por IP real, respetando `Cf-Connecting-Ip` únicamente desde loopback local).

### v0.7.0
- **Ediciones Instalable y Portable (`.exe`)**: Empaquetado autónomo sin necesidad de Python mediante PyInstaller e Inno Setup 6 (`JAVIER-Setup.exe` con instalación sin permisos de administrador y `JAVIER-Portable.exe` en un solo archivo).
- **Resolución Inteligente de Rutas (`runtime_paths.py`)**: Separación automática de almacenamiento para modo desarrollo, edición instalada (`%APPDATA%\JAVIER`) y edición portable (junto al ejecutable), protegiendo credenciales y configuración al actualizar.
- **Interfaz Ligera y Bandeja del Sistema (`desktop_app.py`)**: Icono nativo en la bandeja de Windows con menú rápido y ventana de estado oscura que muestra URLs local/LAN, el **PIN inicial** en el primer arranque y toggle de inicio con Windows.
- **Auto-Actualizador con Confirmación (`updater.py`)**: Comprobación automática frente a GitHub Releases tanto en la edición instalada como en la portable, con notificación, barra de descarga, verificación de integridad (`MZ` y tamaño) y actualización automática tras confirmar.
- **CI/CD de Releases y Assets**: Ícono multi-resolución (`assets/javier.ico`), plantilla base `config/settings.example.json`, script `build_release.ps1` y workflow `.github/workflows/release.yml` para publicación automática al etiquetar versiones.
- **Estabilidad en Ejecutables `--noconsole`**: Telemetría GPU directa vía `nvidia-smi` sin parpadeo de consola ni dependencia de `distutils`, inicialización COM por hilo para WMI y lanzamiento silencioso de comandos en `plugins/launcher.py`.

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