"""Read a replacement JWK after an in-place update or atomic file replacement."""
import json
from functools import lru_cache
from pathlib import Path

import jwt


@lru_cache(maxsize=8)
def _read(path, file_version):
    return jwt.PyJWK.from_dict(json.loads(path.read_text(encoding='utf-8'))).key


def public_key_from_file(filename):
    path = Path(filename)
    info = path.stat()
    version = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    return _read(path, version)
