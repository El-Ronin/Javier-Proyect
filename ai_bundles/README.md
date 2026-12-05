# Paquetes Locales Offline (`ai_bundles/`)

Esta carpeta permite incluir o depositar paquetes comprimidos opcionales para instalar el motor local `llama.cpp` y modelos GGUF mediante **descompresión local**, sin depender de conexión a internet.

## Estructura y nombres reconocidos

1. **Motor `llama.cpp` (Windows x64)**:
   - `llama-cpp-win-cpu.zip` (o cualquier `.zip` / `.tar.gz` cuyo nombre incluya `llama` y `win`, por ejemplo `llama-bXXXX-bin-win-cpu-x64.zip` o `llama-bXXXX-bin-win-vulkan-x64.zip`).
   - Al instalar el motor desde J.A.V.I.E.R., el archivo se descomprime automáticamente en `ai/bin/`.

2. **Modelos cuantizados GGUF**:
   - Para modelos del catálogo oficial:
     - `qwen2.5-3b-instruct-q4_k_m.gguf.zip` / `.gguf.gz` / `.gguf`
     - `qwen2.5-1.5b-instruct-q4_k_m.gguf.zip` / `.gguf.gz` / `.gguf`
     - `Llama-3.2-1B-Instruct-Q4_K_M.gguf.zip` / `.gguf.gz` / `.gguf`
   - También puedes copiar cualquier archivo `.gguf` propio directamente en `ai/models/` o importarlo desde la pestaña **Modelos IA** de la aplicación de escritorio.

## Nota sobre el repositorio Git y GitHub Releases

- GitHub rechaza archivos individuales mayores a **100 MB** en el historial Git (`GH001`), y los modelos GGUF cuantizados útiles (1B–3B, 0.8–1.9 GB) no reducen su tamaño de forma significativa al comprimirse (< 4%).
- Por esta razón, los archivos `.gguf` y `.zip` de modelos grandes no se versionan en Git; si deseas distribuir un paquete offline preinstalado junto con el instalador de J.A.V.I.E.R. AI, coloca los archivos comprimidos en `ai_bundles/` antes de ejecutar `scripts/build_packages.py --variant ai` (el script los incluirá automáticamente en el empaquetado).
