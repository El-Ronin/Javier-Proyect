# Proyecto J.A.V.I.E.R.
> **Just A Very Ingenious Execution Routine**

Servidor local para automatización de tareas, control multimedia y gestión remota del sistema operativo Windows mediante peticiones HTTP.

## Características
- Ejecución desacoplada de comandos, protocolos y herramientas de sistema sin dependencias de rutas fijas.
- Módulo multimedia nativo para control de volumen y reproducción mediante llamadas directas a la API de Windows.
- Gestión de energía y seguridad del SO (apagar, reiniciar, suspender, bloqueo de sesión).
- Dashboard web modular y categorizado para control desde dispositivos móviles.
- Autenticación mediante sesiones y endpoints protegidos.

## Tecnologías
- Python 3
- Flask
- Windows Win32 API (`ctypes`)
- HTML5 / CSS3

## Changelog

### v0.3.0
- Integración de módulos nativos de Windows para control multimedia y gestión de energía.
- Rediseño del launcher para ejecución dinámica de comandos y aplicaciones del sistema.
- Dashboard web modular con categorías separadas de multimedia, entorno y sistema.
- Plantilla genérica `settings.example.json` para desacople de configuraciones locales.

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