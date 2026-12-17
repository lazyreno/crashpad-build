"""Artifact identity shared by the matrix, staging and release checks."""
import hashlib
from pathlib import PurePosixPath


def archive_name(target):
    prefix = target["os"] if target["variant"] == "standard" else target["variant"]
    return f"crashpad-sdk-{prefix}-{target['arch']}-{target['configuration']}"


def sdk_hashes(paths, read):
    result = {}
    for name in sorted(paths):
        if any(part.lower().endswith(".dsym") for part in PurePosixPath(name).parts):
            raise ValueError(f"private symbol bundle in public SDK: {name}")
        path = PurePosixPath(name)
        if (not path.parts or path.is_absolute() or ".." in path.parts or
                "\\" in name or ":" in name or path.as_posix() != name):
            raise ValueError(f"unsafe SDK path: {name}")
        if path.parts[0] not in ("bin", "lib", "cmake", "include"):
            continue
        data = read(name)
        if name == "bin/crashpad_handler" or (name.startswith("lib/") and name.endswith(".a")):
            if b"__DWARF\0" in data:
                raise ValueError(f"unstripped DWARF in public SDK: {name}")
        result[name] = hashlib.sha256(data).hexdigest()
    return result


def staged_hashes(root):
    paths = []
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symbolic link in SDK: {path}")
        if path.is_file():
            paths.append(path.relative_to(root).as_posix())
    return sdk_hashes(paths, lambda name: (root / name).read_bytes())
