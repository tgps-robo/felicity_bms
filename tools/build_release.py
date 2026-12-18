"""Build a clean install ZIP and SHA256 checksum."""
import hashlib
import json
from pathlib import Path
import struct
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/felicity_bms"


def icon(size):
    """Original geometric two-battery icon, not a manufacturer's logo."""
    pixels = bytearray()
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            nx, ny = x / size, y / size
            color = (0, 0, 0, 0)
            for left in (0.0, .53):
                if left <= nx < left + .47 and .12 <= ny <= 1:
                    color = (23, 88, 110, 255)
                    if left + .04 <= nx < left + .43 and .18 <= ny < .95:
                        color = (60, 196, 140, 255)
                if left + .14 <= nx < left + .33 and 0 <= ny < .13:
                    color = (23, 88, 110, 255)
            pixels.extend(color)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    brand = COMPONENT / "brand"
    brand.mkdir(exist_ok=True)
    (brand / "icon.png").write_bytes(icon(256))
    (brand / "icon@2x.png").write_bytes(icon(512))
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    version = manifest["version"]
    assert version == "1.0.11"
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    archive = dist / f"felicity_bms-v{version}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for file in sorted(COMPONENT.rglob("*")):
            if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
                z.write(file, file.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert "custom_components/felicity_bms/manifest.json" in z.namelist()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print(archive)
    print(digest)
