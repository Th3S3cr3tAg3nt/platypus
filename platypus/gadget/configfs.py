"""configfs adapters for the Platypus USB gadget engine.

The real adapter writes to ``/sys/kernel/config/usb_gadget``.  ``MemoryFS``
mirrors the small subset of filesystem operations the manager needs so the
whole gadget build can be exercised and tested off-device.
"""

import errno
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Protocol, Set, Union
import posixpath

DEFAULT_CONFIGFS_ROOT = "/sys/kernel/config/usb_gadget"
DEFAULT_UDC_ROOT = "/sys/class/udc"

PathLike = Union[str, Path]


@dataclass(frozen=True)
class Operation:
    """One recorded mutating filesystem operation."""

    kind: str
    path: str
    value: Optional[str] = None

    def render(self) -> str:
        if self.value is None:
            return f"{self.kind:10} {self.path}"
        return f"{self.kind:10} {self.path} = {self.value!r}"


class FsAdapter(Protocol):
    """Minimal filesystem contract used by :mod:`platypus.gadget.manager`."""

    def exists(self, path: PathLike) -> bool: ...

    def is_dir(self, path: PathLike) -> bool: ...

    def is_symlink(self, path: PathLike) -> bool: ...

    def mkdir(self, path: PathLike, parents: bool = False, exist_ok: bool = False) -> None: ...

    def rmdir(self, path: PathLike) -> None: ...

    def write_text(self, path: PathLike, value: str) -> None: ...

    def write_bytes(self, path: PathLike, value: bytes) -> None: ...

    def read_text(self, path: PathLike) -> str: ...

    def read_bytes(self, path: PathLike) -> bytes: ...

    def symlink(self, target: str, link: PathLike) -> None: ...

    def unlink(self, path: PathLike) -> None: ...

    def iterdir(self, path: PathLike) -> List[str]: ...

    def rmtree(self, path: PathLike) -> None: ...

    def list_udcs(self) -> List[str]: ...


def _relative(path: PathLike) -> str:
    return str(path).lstrip("/")


class ConfigFS:
    """Real configfs adapter rooted at ``root``."""

    def __init__(
        self,
        root: PathLike = DEFAULT_CONFIGFS_ROOT,
        udc_root: PathLike = DEFAULT_UDC_ROOT,
    ) -> None:
        self.root = Path(root)
        self.udc_root = Path(udc_root)

    def _path(self, path: PathLike) -> Path:
        return self.root / _relative(path)

    def exists(self, path: PathLike) -> bool:
        return self._path(path).exists()

    def is_dir(self, path: PathLike) -> bool:
        return self._path(path).is_dir()

    def is_symlink(self, path: PathLike) -> bool:
        return self._path(path).is_symlink()

    def mkdir(self, path: PathLike, parents: bool = False, exist_ok: bool = False) -> None:
        self._path(path).mkdir(parents=parents, exist_ok=exist_ok)

    def rmdir(self, path: PathLike) -> None:
        self._path(path).rmdir()

    def write_text(self, path: PathLike, value: str) -> None:
        self._path(path).write_text(str(value), encoding="utf-8")

    def write_bytes(self, path: PathLike, value: bytes) -> None:
        self._path(path).write_bytes(bytes(value))

    def read_text(self, path: PathLike) -> str:
        return self._path(path).read_text(encoding="utf-8")

    def read_bytes(self, path: PathLike) -> bytes:
        return self._path(path).read_bytes()

    def symlink(self, target: str, link: PathLike) -> None:
        target_path = Path(target)
        if not target_path.is_absolute():
            # Root-relative targets from the manager must be made absolute;
            # a relative symlink would resolve against the link's own
            # directory (configs/c.1), where the function does not exist.
            target_path = self._path(target)
        self._path(link).symlink_to(target_path)

    def unlink(self, path: PathLike) -> None:
        self._path(path).unlink()

    def iterdir(self, path: PathLike) -> List[str]:
        return sorted(child.name for child in self._path(path).iterdir())

    def rmtree(self, path: PathLike) -> None:
        target = self._path(path)
        if not target.exists():
            return
        if target.is_symlink():
            target.unlink()
            return

        for child in sorted(target.iterdir(), key=lambda item: item.is_dir()):
            if child.is_symlink():
                child.unlink()
            elif child.is_dir():
                self.rmtree(str(child.relative_to(self.root)))
            else:
                try:
                    child.unlink()
                except OSError:
                    # configfs attribute files cannot be unlinked; rmdir removes them.
                    pass
        try:
            target.rmdir()
        except OSError as exc:
            # configfs creates fixed groups (functions, configs, strings,
            # os_desc, webusb) that reject direct rmdir.  They are removed
            # automatically with the parent gadget, so ignore EPERM here.
            if exc.errno != errno.EPERM:
                raise

    def list_udcs(self) -> List[str]:
        if not self.udc_root.is_dir():
            return []
        return sorted(child.name for child in self.udc_root.iterdir())


class MemoryFS:
    """In-memory adapter used for dry runs and unit tests.

    ``fail_writes`` maps a relative path to the number of times a write to it
    should fail before succeeding, which is useful for exercising UDC bind
    retries.
    """

    def __init__(
        self,
        udcs: Optional[Iterable[str]] = None,
        fail_writes: Optional[Dict[str, int]] = None,
    ) -> None:
        self.udcs: List[str] = list(udcs or [])
        self.fail_writes: Dict[str, int] = {
            self._norm(path): count for path, count in (fail_writes or {}).items()
        }
        self.operations: List[Operation] = []
        self.dirs: Set[str] = {"/"}
        self.files: Dict[str, Union[str, bytes]] = {}
        self.links: Dict[str, str] = {}

    @staticmethod
    def _norm(path: PathLike) -> str:
        return posixpath.normpath("/" + _relative(path))

    def _record(self, kind: str, path: str, value: Optional[str] = None) -> None:
        self.operations.append(Operation(kind, path, value))

    def _maybe_fail(self, path: str) -> None:
        if path in self.fail_writes and self.fail_writes[path] > 0:
            self.fail_writes[path] -= 1
            raise OSError(f"simulated write failure for {path}")

    def exists(self, path: PathLike) -> bool:
        normalized = self._norm(path)
        return normalized in self.dirs or normalized in self.files or normalized in self.links

    def is_dir(self, path: PathLike) -> bool:
        return self._norm(path) in self.dirs

    def is_symlink(self, path: PathLike) -> bool:
        return self._norm(path) in self.links

    def mkdir(self, path: PathLike, parents: bool = False, exist_ok: bool = False) -> None:
        normalized = self._norm(path)
        if normalized in self.dirs:
            if not exist_ok:
                raise FileExistsError(normalized)
            return
        if normalized in self.files or normalized in self.links:
            raise FileExistsError(normalized)

        parent = posixpath.dirname(normalized)
        if parent not in self.dirs:
            if not parents:
                raise FileNotFoundError(parent)
            self.mkdir(parent, parents=True, exist_ok=True)

        self.dirs.add(normalized)
        self._record("mkdir", normalized)

    def rmdir(self, path: PathLike) -> None:
        normalized = self._norm(path)
        if normalized not in self.dirs:
            raise FileNotFoundError(normalized)
        prefix = normalized.rstrip("/") + "/"
        children = [p for p in self.dirs | set(self.files) | set(self.links) if p.startswith(prefix)]
        if children:
            raise OSError(f"directory not empty: {normalized}")
        self.dirs.remove(normalized)
        self._record("rmdir", normalized)

    def write_text(self, path: PathLike, value: str) -> None:
        normalized = self._norm(path)
        if normalized in self.dirs or normalized in self.links:
            raise IsADirectoryError(normalized)
        self._maybe_fail(normalized)
        self.files[normalized] = str(value)
        self._record("write_text", normalized, str(value))

    def write_bytes(self, path: PathLike, value: bytes) -> None:
        normalized = self._norm(path)
        if normalized in self.dirs or normalized in self.links:
            raise IsADirectoryError(normalized)
        self._maybe_fail(normalized)
        data = bytes(value)
        self.files[normalized] = data
        self._record("write_bytes", normalized, f"<{len(data)} bytes>")

    def read_text(self, path: PathLike) -> str:
        normalized = self._norm(path)
        if normalized not in self.files:
            raise FileNotFoundError(normalized)
        value = self.files[normalized]
        return value.decode("utf-8") if isinstance(value, bytes) else value

    def read_bytes(self, path: PathLike) -> bytes:
        normalized = self._norm(path)
        if normalized not in self.files:
            raise FileNotFoundError(normalized)
        value = self.files[normalized]
        return value if isinstance(value, bytes) else value.encode("utf-8")

    def symlink(self, target: str, link: PathLike) -> None:
        normalized = self._norm(link)
        if self.exists(normalized):
            raise FileExistsError(normalized)
        parent = posixpath.dirname(normalized)
        if parent not in self.dirs:
            raise FileNotFoundError(parent)
        self.links[normalized] = str(target)
        self._record("symlink", normalized, str(target))

    def unlink(self, path: PathLike) -> None:
        normalized = self._norm(path)
        if normalized in self.links:
            del self.links[normalized]
            self._record("unlink", normalized)
            return
        if normalized in self.files:
            del self.files[normalized]
            self._record("unlink", normalized)
            return
        raise FileNotFoundError(normalized)

    def iterdir(self, path: PathLike) -> List[str]:
        normalized = self._norm(path)
        if normalized not in self.dirs:
            raise FileNotFoundError(normalized)
        prefix = "" if normalized == "/" else normalized + "/"
        names = set()
        for entry in self.dirs | set(self.files) | set(self.links):
            if not entry.startswith(prefix) or entry == normalized:
                continue
            remainder = entry[len(prefix):]
            if remainder and "/" not in remainder:
                names.add(remainder)
        return sorted(names)

    def rmtree(self, path: PathLike) -> None:
        normalized = self._norm(path)
        if normalized not in self.dirs:
            return
        prefix = "" if normalized == "/" else normalized + "/"

        for entry in list(self.links):
            if entry.startswith(prefix):
                del self.links[entry]
                self._record("unlink", entry)
        for entry in list(self.files):
            if entry.startswith(prefix):
                del self.files[entry]
                self._record("unlink", entry)
        for entry in sorted(
            (item for item in self.dirs if item.startswith(prefix) and item != normalized),
            key=lambda item: item.count("/"),
            reverse=True,
        ):
            self.dirs.discard(entry)
            self._record("rmdir", entry)
        self.dirs.discard(normalized)
        self._record("rmdir", normalized)

    def list_udcs(self) -> List[str]:
        return list(self.udcs)
