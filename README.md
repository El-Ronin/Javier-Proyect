# Proyecto J.A.V.I.E.R.
> **Just A Very Ingenious Execution Routine**

Un motor modular de automatización local y ejecución de acciones en segundo plano desarrollado con **Python** y **C++**.

## Características
- **Arquitectura desacoplada:** Configuración centralizada mediante `config.json`.
- **Ejecución dinámica:** Despacho de aplicaciones y comandos de sistema mediante peticiones locales.
- **Rendimiento e interoperabilidad:** Integración prevista con módulos nativos de bajo nivel.

## Herramientas
- **Python 3.x** (Flask, Subprocess, JSON)
- **C++** (Próximamente: Listener global de sistema)

## Historial de Versiones (Changelog)

### v0.1.1 - Parche de Seguridad (Actual)
* **Seguridad:** Implementación de tokens de autenticación para bloquear accesos no autorizados en red local.
* **Core:** Enrutador dinámico funcional mediante `settings.json`.

### v0.1.0 - Prototipo Base
* Refactorización inicial y separación del archivo de configuración.