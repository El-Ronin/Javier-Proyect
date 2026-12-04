import argparse
import hashlib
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

HIDDEN_IMPORTS = [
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
    "cryptography.hazmat.primitives.ciphers.aead",
    "segno",
    "webview",
    "webview.platforms.edgechromium",
    "clr_loader",
    "pythonnet",
]


def read_version() -> str:
    with open(VERSION_FILE, "r", encoding="utf-8") as f:
        text = f.read()
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else "0.7.0"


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
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def run_pyinstaller(onefile: bool, name: str, distpath: str) -> None:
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
        "--collect-all",
        "webview",
        "--collect-all",
        "clr_loader",
        "--collect-all",
        "pythonnet",
    ]
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(os.path.join(REPO_ROOT, "desktop_app.py"))

    print(f"[BUILD] Ejecutando PyInstaller para {name}...")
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila instalador y versión portable de J.A.V.I.E.R.")
    parser.add_argument("--version", help="Sobrescribe APP_VERSION en version.py antes de compilar")
    parser.add_argument("--skip-installer", action="store_true", help="Omite la compilación con Inno Setup")
    args = parser.parse_args()

    if args.version:
        write_version(args.version)

    ver = read_version()
    print(f"[BUILD] Compilando J.A.V.I.E.R. v{ver}...")

    if not os.path.exists(ICON_FILE):
        subprocess.run([sys.executable, ICON_SCRIPT], check=True)

    os.makedirs(RELEASE_DIR, exist_ok=True)
    os.makedirs(BUILD_DIR, exist_ok=True)

    # 1. Versión Portable (--onefile)
    run_pyinstaller(onefile=True, name="JAVIER-Portable", distpath=RELEASE_DIR)

    # 2. Versión Instalable (--onedir + marcador installed.mode)
    onedir_out = os.path.join(DIST_DIR, "JAVIER")
    if os.path.exists(onedir_out):
        shutil.rmtree(onedir_out)
    run_pyinstaller(onefile=False, name="JAVIER", distpath=DIST_DIR)
    with open(os.path.join(onedir_out, "installed.mode"), "w", encoding="utf-8") as f:
        f.write("installed\n")

    # 3. Empaquetado con Inno Setup -> JAVIER-Setup.exe
    if not args.skip_installer:
        iscc = find_iscc()
        if not iscc:
            print("[ERROR] No se encontró Inno Setup 6 (ISCC.exe).")
            return 1
        print(f"[BUILD] Compilando instalador con {iscc}...")
        subprocess.run(
            [iscc, f"/DMyAppVersion={ver}", ISS_FILE],
            cwd=REPO_ROOT,
            check=True,
        )

    # 4. Generar SHA256SUMS.txt
    sums = []
    for fname in ("JAVIER-Setup.exe", "JAVIER-Portable.exe"):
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
