"""Artifact identity shared by the matrix, staging and release checks."""
import hashlib
from pathlib import PurePosixPath


def archive_name(target):
    prefix = target["os"] if target["variant"] == "standard" else target["variant"]
    return f"crashpad-sdk-{prefix}-{target['arch']}-{target['configuration']}"


def sandbox_hashes(paths, read):
    result = {}
    for name in sorted(paths):
        if any(part.lower().endswith(".dsym") for part in PurePosixPath(name).parts):
            raise ValueError(f"private symbol bundle in public SDK: {name}")
        if name == "bin/crashpad_handler" or (name.startswith("lib/") and name.endswith(".a")):
            if ".." in PurePosixPath(name).parts:
                raise ValueError(f"unsafe SDK path: {name}")
            data = read(name)
            # Mach-O segment names are NUL-padded, including inside .a members.
            if b"__DWARF\0" in data:
                raise ValueError(f"unstripped DWARF in public SDK: {name}")
            result[name] = hashlib.sha256(data).hexdigest()
    return result
