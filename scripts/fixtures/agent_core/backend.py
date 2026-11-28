"""A build backend without requirements: it writes the wheel itself."""

import base64
import hashlib
import zipfile
from pathlib import Path

NAME = "nca"
VERSION = "0.1.0"
SOURCES = ("nca/__init__.py", "nca/agents.py")


def _record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}"


def build_wheel(wheel_directory: str, config_settings: object = None,
                metadata_directory: object = None) -> str:
    information = f"{NAME}-{VERSION}.dist-info"
    contents = {name: (Path("src") / name).read_bytes() for name in SOURCES}
    contents[f"{information}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: {NAME}\nVersion: {VERSION}\n".encode())
    contents[f"{information}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
    record = [_record_line(name, data) for name, data in contents.items()]
    record.append(f"{information}/RECORD,,")
    wheel = f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(Path(wheel_directory) / wheel, "w") as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
        archive.writestr(f"{information}/RECORD", "\n".join(record) + "\n")
    return wheel
