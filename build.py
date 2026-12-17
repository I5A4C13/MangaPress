"""Build an offline Windows x64 archive with hash-pinned Python and wheels."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
import shutil

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
VERSION = "2.1.1"
APP = ("MangaPress.cmd", "Window.ps1", "Reader.ps1", "MangaPress.xaml", "reader.py", "media.py", "timing.py",
       "README.txt", "THIRD_PARTY.md")
FFMPEG = (
    "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
    "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
)
PYTHON = (
    "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
    "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
)
WHEELS = [
    ("https://files.pythonhosted.org/packages/50/e2/7ad17747517e4c813dca78257d6bb593466f8231baf1384bc98d92745edb/pillow-13.0.0-cp314-cp314-win_amd64.whl",
     "f7cbb7a64e7ec664775195e4f81923bc8a93d9451b963f844e59118f63147a7a"),
    ("https://files.pythonhosted.org/packages/a7/83/2aad21e8b33e2a3e04e20cf2b3d59bbd5951fce9e35a7818618f0b0a65ae/reportlab-5.1.3-py3-none-any.whl",
     "1e2f6879aa1c62c329620f2658204a2bf48dd4203d03d2b221b43aa466deb372"),
    ("https://files.pythonhosted.org/packages/71/66/ee656e10e45e7b452921a1dacf4a76878c89885fea815f96b1b55e07ec1a/pypdf-7.4.0-py3-none-any.whl",
     "3a424a03c8eb7fee05a7224b74db97f117b2fadb1627bfdee0cf5b27561492e9"),
    ("https://files.pythonhosted.org/packages/d2/0d/07ab8eb9b7015274353eac2add4067bde1ab1b51912bbae505392905eedd/charset_normalizer-3.5.3-py3-none-any.whl",
     "96e268b0cbda016ac519513294fcd17032264085b600abaac58b93049477e132"),
]

def unpack(artifact, target):
    url, expected = artifact
    cached = DIST / "cache" / url.rsplit("/", 1)[1]
    if not cached.exists():
        with urlopen(url, timeout=90) as stream:
            data = stream.read()
    else:
        data = cached.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("SHA-256 mismatch for " + cached.name)
    if not cached.exists():
        cached.write_bytes(data)
    with ZipFile(BytesIO(data)) as archive:
        if artifact == FFMPEG:
            target.mkdir(exist_ok=True, parents=True)
            for entry in ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "README.txt"):
                member = "ffmpeg-9.1-essentials_build/" + entry
                (target / Path(entry).name).write_bytes(archive.read(member))
        else:
            archive.extractall(target)

def build():
    (DIST / "cache").mkdir(parents=True, exist_ok=True)
    out = DIST / f"MangaPress-{VERSION}-Windows-x64.zip"
    with TemporaryDirectory(dir=DIST) as temp:
        app = Path(temp) / "MangaPress"
        runtime = app / "runtime"
        unpack(PYTHON, runtime)
        unpack(FFMPEG, runtime / "tools")
        for wheel in WHEELS:
            unpack(wheel, runtime / "packages")
        (runtime / "python314._pth").write_bytes(b"python314.zip\n.\npackages\n")
        for name in APP:
            shutil.copyfile(ROOT / name, app / name)
        with ZipFile(out, "w") as bundle:
            for f in sorted(app.rglob("*")):
                if f.is_file():
                    entry = ZipInfo(f.relative_to(temp).as_posix(), (2026, 12, 14, 0, 0, 0))
                    entry.create_system = 0
                    entry.external_attr = 0x20
                    bundle.writestr(entry, f.read_bytes(), compress_type=ZIP_DEFLATED)
    digest = sha256(out.read_bytes()).hexdigest()
    (DIST / "SHA256SUMS.txt").write_bytes(f"{digest}  {out.name}\n".encode("ascii"))
    print(out.name, digest)

if __name__ == "__main__":
    build()
