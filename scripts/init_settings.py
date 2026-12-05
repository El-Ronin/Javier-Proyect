"""Inicializa config/settings.json durante la instalación o primer arranque.

Nunca sobrescribe un settings.json existente salvo que se pase --force.
"""

import argparse
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from runtime_paths import ensure_settings_file, get_example_config_file  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Crea settings.json desde settings.example.json si no existe."
    )
    parser.add_argument(
        "--target",
        default=None,
        help="Ruta destino de settings.json (por defecto según el modo de ejecución).",
    )
    parser.add_argument(
        "--example",
        default=get_example_config_file(),
        help="Ruta de plantilla settings.example.json.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Sobrescribe settings.json si ya existe.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="No imprime mensajes informativos.",
    )
    args = parser.parse_args(argv)

    path, created = ensure_settings_file(
        config_path=args.target,
        example_path=args.example,
        force=args.force,
    )
    if not args.quiet:
        if created:
            print(f"[OK] settings.json creado en: {path}")
        else:
            print(f"[INFO] settings.json ya existe (sin cambios): {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
