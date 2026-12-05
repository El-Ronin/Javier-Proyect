import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(REPO_ROOT, "version.py")
ICON_SCRIPT = os.path.join(REPO_ROOT, "scripts", "generate_icon.py")
ICON_FILE = os.path.join(REPO_ROOT, "assets", "javier.ico")
ISS_FILE = os.path.join(REPO_ROOT, "installer", "javier.iss")
DIST_DIR = os.path.join(REPO_ROOT, "dist")
RELEASE_DIR = os.path.join(DIST_DIR, "release")
BUILD_DIR = os.path.join(REPO_ROOT, "build")

BASE_HIDDEN_IMPORTS = [
    "pythoncom",
    "pywintypes",
    "wmi",
    "win32api",
    "win32com",
    "win32com.client",
    "win32con",
    "win32gui",
    "winerror",
    "plugins.processes",
    "plugins.system",
    "plugins.media",
    "plugins.telemetry",
    "plugins.tunnel",
    "plugins.portal",
    "plugins.secret_store",
    "cryptography.hazmat.primitives.ciphers.aead",
    "segno",
    "webview",
    "webview.platforms.edgechromium",
    "clr_loader",
    "pythonnet",
]

AI_MODULES = (
    "plugins.files",
    "plugins.local_hardware",
    "plugins.ai_local",
    "plugins.assistant",
)

VARIANT_SPECS: dict[str, dict] = {
    "standard": {
        "variant": "standard",
        "include_ai": False,
        "app_name": "J.A.V.I.E.R.",
        "exe_name": "JAVIER.exe",
        "onedir_name": "JAVIER",
        "portable_name": "JAVIER-Portable",
        "installer_base": "JAVIER-Setup",
        "default_dir": r"{autopf}\JAVIER",
        "startup_name": "JAVIER-App",
        "app_guid": "8E4C7D29-5B3A-4F1E-9A62-3D8F1C0E7B54",
        "other_app_guid": "A3F19C42-7E8B-4D91-B503-9C4D2E6F1A88",
        "hidden_imports": list(BASE_HIDDEN_IMPORTS),
        "exclude_modules": list(AI_MODULES),
    },
    "ai": {
        "variant": "ai",
        "include_ai": True,
        "app_name": "J.A.V.I.E.R. AI",
        "exe_name": "JAVIER-AI.exe",
        "onedir_name": "JAVIER-AI",
        "portable_name": "JAVIER-AI-Portable",
        "installer_base": "JAVIER-AI-Setup",
        "default_dir": r"{autopf}\JAVIER-AI",
        "startup_name": "JAVIER-App",
        "app_guid": "A3F19C42-7E8B-4D91-B503-9C4D2E6F1A88",
        "other_app_guid": "8E4C7D29-5B3A-4F1E-9A62-3D8F1C0E7B54",
        "hidden_imports": list(BASE_HIDDEN_IMPORTS) + list(AI_MODULES),
        "exclude_modules": [],
    },
}

RELEASE_ASSET_ORDER = (
    "JAVIER-Setup.exe",
    "JAVIER-Portable.exe",
    "JAVIER-AI-Setup.exe",
    "JAVIER-AI-Portable.exe",
)


def read_version() -> str:
    with open(VERSION_FILE, "r", encoding="utf-8") as f:
        text = f.read()
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else "1.0.0"


def write_version(ver: str) -> None:
    clean = ver.strip().lstrip("vV")
    with open(VERSION_FILE, "r", encoding="utf-8") as f:
        text = f.read()
    updated = re.sub(
        r'(APP_VERSION\s*=\s*")[^"]+(")',
        rf"\g<1>{clean}\g<2>",
        text,
        count=1,
    )
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        f.write(updated)


def find_iscc() -> str | None:
    on_path = shutil.which("ISCC") or shutil.which("iscc")
    if on_path:
        return on_path
    candidates = [
        os.path.join(
            os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"
        ),
        os.path.join(
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            "Inno Setup 6",
            "ISCC.exe",
        ),
        os.path.join(
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            "Inno Setup 6",
            "ISCC.exe",
        ),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def write_edition_manifest(variant: str) -> str:
    spec = VARIANT_SPECS[variant]
    manifest_dir = os.path.join(BUILD_DIR, f"variant_{variant}")
    os.makedirs(manifest_dir, exist_ok=True)
    manifest_path = os.path.join(manifest_dir, "edition.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(
            {"variant": spec["variant"], "has_assistant": spec["include_ai"]},
            f,
            indent=2,
        )
    return manifest_path


def run_pyinstaller(
    onefile: bool,
    name: str,
    distpath: str,
    spec: dict,
    edition_manifest: str,
) -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--onefile" if onefile else "--onedir",
        "--name",
        name,
        "--icon",
        ICON_FILE,
        "--distpath",
        distpath,
        "--workpath",
        os.path.join(BUILD_DIR, name),
        "--specpath",
        BUILD_DIR,
        "--add-data",
        f"{os.path.join(REPO_ROOT, 'templates')}{os.pathsep}templates",
        "--add-data",
        f"{os.path.join(REPO_ROOT, 'static')}{os.pathsep}static",
        "--add-data",
        f"{os.path.join(REPO_ROOT, 'config', 'settings.example.json')}{os.pathsep}config",
        "--add-data",
        f"{ICON_FILE}{os.pathsep}assets",
        "--add-data",
        f"{edition_manifest}{os.pathsep}.",
        "--collect-all",
        "webview",
        "--collect-all",
        "clr_loader",
        "--collect-all",
        "pythonnet",
    ]
    if spec["include_ai"]:
        bundles_dir = os.path.join(REPO_ROOT, "ai_bundles")
        if os.path.isdir(bundles_dir):
            has_bundles = any(
                f.lower().endswith((".zip", ".tar.gz", ".tgz", ".gz", ".gguf"))
                for f in os.listdir(bundles_dir)
                if os.path.isfile(os.path.join(bundles_dir, f))
            )
            if has_bundles:
                cmd.extend(["--add-data", f"{bundles_dir}{os.pathsep}ai_bundles"])
    for mod in spec["hidden_imports"]:
        cmd.extend(["--hidden-import", mod])
    for mod in spec["exclude_modules"]:
        cmd.extend(["--exclude-module", mod])
    cmd.append(os.path.join(REPO_ROOT, "desktop_app.py"))

    print(f"[BUILD] Ejecutando PyInstaller para {name} ({spec['variant']})...")
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)


def compute_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def build_variant(variant: str, ver: str, skip_installer: bool, iscc: str | None) -> None:
    spec = VARIANT_SPECS[variant]
    edition_manifest = write_edition_manifest(variant)

    # 1. Versión Portable (--onefile)
    run_pyinstaller(
        onefile=True,
        name=spec["portable_name"],
        distpath=RELEASE_DIR,
        spec=spec,
        edition_manifest=edition_manifest,
    )

    # 2. Versión Instalable (--onedir + marcador installed.mode)
    onedir_out = os.path.join(DIST_DIR, spec["onedir_name"])
    if os.path.exists(onedir_out):
        shutil.rmtree(onedir_out)
    run_pyinstaller(
        onefile=False,
        name=spec["onedir_name"],
        distpath=DIST_DIR,
        spec=spec,
        edition_manifest=edition_manifest,
    )
    with open(os.path.join(onedir_out, "installed.mode"), "w", encoding="utf-8") as f:
        f.write("installed\n")

    # 3. Empaquetado con Inno Setup
    if not skip_installer:
        assert iscc is not None
        print(f"[BUILD] Compilando instalador {spec['installer_base']}.exe con {iscc}...")
        subprocess.run(
            [
                iscc,
                f"/DMyAppVersion={ver}",
                f"/DMyAppName={spec['app_name']}",
                f"/DMyAppExeName={spec['exe_name']}",
                f"/DMyOutputBase={spec['installer_base']}",
                f"/DMySourceDir=..\\dist\\{spec['onedir_name']}",
                f"/DMyDefaultDir={spec['default_dir']}",
                f"/DMyStartupName={spec['startup_name']}",
                f"/DMyAppGuid={spec['app_guid']}",
                f"/DMyOtherAppGuid={spec['other_app_guid']}",
                ISS_FILE,
            ],
            cwd=REPO_ROOT,
            check=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compila ediciones Estándar (sin IA) y AI (con Asistente) de J.A.V.I.E.R."
    )
    parser.add_argument("--version", help="Sobrescribe APP_VERSION en version.py antes de compilar")
    parser.add_argument(
        "--variant",
        choices=["all", "standard", "ai"],
        default="all",
        help="Edición a compilar (all, standard, ai)",
    )
    parser.add_argument("--skip-installer", action="store_true", help="Omite la compilación con Inno Setup")
    args = parser.parse_args()

    if args.version:
        write_version(args.version)

    ver = read_version()
    variants = ["standard", "ai"] if args.variant == "all" else [args.variant]
    print(f"[BUILD] Compilando J.A.V.I.E.R. v{ver} ({', '.join(variants)})...")

    iscc = None
    if not args.skip_installer:
        iscc = find_iscc()
        if not iscc:
            print("[ERROR] No se encontró Inno Setup 6 (ISCC.exe).")
            return 1

    if not os.path.exists(ICON_FILE):
        subprocess.run([sys.executable, ICON_SCRIPT], check=True)

    os.makedirs(RELEASE_DIR, exist_ok=True)
    os.makedirs(BUILD_DIR, exist_ok=True)

    for variant in variants:
        build_variant(variant, ver, args.skip_installer, iscc)

    # Generar SHA256SUMS.txt consolidado para todas las ediciones presentes
    sums = []
    for fname in RELEASE_ASSET_ORDER:
        fpath = os.path.join(RELEASE_DIR, fname)
        if os.path.isfile(fpath):
            sums.append(f"{compute_sha256(fpath)}  {fname}\n")
    sums_path = os.path.join(RELEASE_DIR, "SHA256SUMS.txt")
    with open(sums_path, "w", encoding="utf-8") as f:
        f.writelines(sums)

    print("[OK] Artefactos generados en:", RELEASE_DIR)
    for line in sums:
        print("     ", line.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
