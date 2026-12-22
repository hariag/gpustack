from pathlib import Path
import hashlib
import io
import sys
import tarfile

data = Path("/bin/busybox").read_bytes()
assert hashlib.sha256(data).hexdigest() == "bd8c35cdab9516d57ec336278142deec289911ad4a2d14e7abaf82c169403cef"
with tarfile.open(sys.argv[1], mode="w", format=tarfile.USTAR_FORMAT) as tar:
    for name, kind, size in (
        (".", tarfile.DIRTYPE, 0),
        ("bin", tarfile.DIRTYPE, 0),
        ("bin/busybox", tarfile.REGTYPE, len(data)),
    ):
        entry = tarfile.TarInfo(name=name)
        entry.mode = 0o755
        entry.uid = entry.gid = entry.mtime = 0
        entry.type = kind
        entry.size = size
        tar.addfile(entry, None if size == 0 else io.BytesIO(data))
