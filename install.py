"""Install Spectra for this account, including a drop target on the desktop."""
from pathlib import Path
import shutil
import subprocess
import tempfile

HOME = Path.home()
ROOT = Path(__file__).resolve().parent
APP = HOME / ".local/share/spectra"
BIN = HOME / ".local/bin/spectra"
ENTRY = HOME / ".local/share/applications/spectra.desktop"
FILES = ("spectra.py", "controls.py", "viewer.py", "audio.py", "plot.py", "_spectrum.so", "spectra.svg")


def install_file(path, contents, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Safe even when an older process still has the native library mapped.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(contents)
    tmp = Path(f.name)
    tmp.chmod(mode)
    tmp.replace(path)


def main():
    for dep in ("ffmpeg", "ffprobe"):
        if not shutil.which(dep):
            raise SystemExit(f"Spectra needs {dep} on your PATH.")
    import audio  # Verify that PySide6, FFTW and the compiled library load.
    del audio
    desk = HOME / "Desktop"
    if shutil.which("xdg-user-dir"):
        dest = subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True).strip()
        if dest:
            desk = Path(dest)
    launcher = desk / "Spectra.desktop"
    script = b'#!/bin/sh\nexec /usr/bin/python3 -Es "$HOME/.local/share/spectra/spectra.py" "$@"\n'
    desktop = f"""[Desktop Entry]
Type=Application
Name=Spectra
GenericName=Audio Spectrogram
Comment=View a whole audio file as a spectrogram and export a high-resolution PNG
Exec="{BIN}" -- %f
TryExec={BIN}
Icon={APP}/spectra.svg
Terminal=false
Categories=AudioVideo;Audio;Qt;
Keywords=Audio;Spectrogram;Spectrum;Spek;Frequency;FFT;PNG;
StartupNotify=true
""".encode()
    # No default audio handlers or MIME associations are changed.
    for dest, marker in [(BIN, b".local/share/spectra"), (ENTRY, b"Name=Spectra"),
                         (launcher, b"Name=Spectra")]:
        if dest.exists() and marker not in dest.read_bytes():
            raise SystemExit(f"An unrelated file already exists at {dest}.")
    for name in FILES:
        install_file(APP / name, (ROOT / name).read_bytes(), 0o644)
    install_file(BIN, script, 0o755)
    install_file(ENTRY, desktop, 0o644)
    if desk != HOME and desk.is_dir():
        install_file(launcher, desktop, 0o755)
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", str(ENTRY)], check=True)
    print(f"Installed Spectra in {APP}")


if __name__ == "__main__":
    main()
