# Proyecto J.A.V.I.E.R.
> **Just A Very Ingenious Execution Routine**

Servidor local para automatización de tareas y ejecución de aplicaciones en Windows mediante peticiones HTTP.

## Características
- Configuración externa de rutas mediante archivos JSON.
- Ejecución modular de tareas mediante arquitectura de plugins.
- Interfaz web táctil responsive para control remoto desde dispositivos móviles.
- Autenticación mediante formulario de acceso y sesiones web seguras.

## Tecnologías
- Python 3
- Flask
- HTML5 / CSS3

## Changelog

### v0.2.1
- Formulario de autenticación web y gestión de acceso mediante sesiones.
- Corrección en la protección de endpoints y eliminación de tokens expuestos en la interfaz.

### v0.2.0
- Interfaz web táctil para control remoto desde dispositivos externos.
- Carga dinámica de botones basada en `settings.json`.

### v0.1.2
- Modularización de funciones en el directorio `plugins/`.
- Implementación de decorador de autenticación para reutilizar la validación de tokens.

### v0.1.1
- Se añadió autenticación por token en las peticiones.
- Se actualizó el lector de configuración para soportar rutas dinámicas.

### v0.1.0
- Estructura base del servidor y desacople de rutas.