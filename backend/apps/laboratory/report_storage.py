"""Private local artifact storage with opaque names and verified bounded reads."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat
from uuid import UUID

from django.conf import settings

MAX_PDF_BYTES = 12 * 1024 * 1024


class ArtifactStorageError(Exception):
    pass


def _key(artifact_id):
    if not isinstance(artifact_id, UUID):
        raise ArtifactStorageError("Invalid artifact identity.")
    return f"{artifact_id.hex}.pdf"


@contextmanager
def _directory():
    root = Path(settings.LABORATORY_REPORT_STORAGE_ROOT)
    if not root.is_absolute() or root.resolve() != root:
        raise ArtifactStorageError("Private artifact directory unavailable.")
    public_roots = [settings.BASE_DIR.parent, *(Path(value).resolve() for value in (
        getattr(settings, "STATIC_ROOT", ""), getattr(settings, "MEDIA_ROOT", ""),
    ) if value)]
    if root == Path("/") or any(root.is_relative_to(path) for path in public_roots):
        raise ArtifactStorageError("Private artifact directory unavailable.")
    try:
        descriptor = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            properties = os.fstat(descriptor)
            if properties.st_mode & 0o077 or properties.st_uid != os.geteuid():
                raise ArtifactStorageError("Private artifact directory unavailable.")
            yield descriptor
        finally:
            os.close(descriptor)
    except OSError:
        raise ArtifactStorageError("Private artifact storage unavailable.") from None


def write(artifact_id, data):
    if not data.startswith(b"%PDF-") or len(data) > MAX_PDF_BYTES:
        raise ArtifactStorageError("Invalid report artifact.")
    key = _key(artifact_id)
    digest = sha256(data).hexdigest()
    with _directory() as directory:
        # Each lease has its own UUID. Exclusive creation prevents file replacement.
        descriptor = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(directory)
    read(artifact_id, digest, len(data))
    return digest, len(data)


def read(artifact_id, digest, size):
    with _directory() as directory:
        descriptor = os.open(_key(artifact_id), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(descriptor, "rb") as stream:
            props = os.fstat(stream.fileno())
            if (not stat.S_ISREG(props.st_mode) or props.st_mode & 0o077 or props.st_uid != os.geteuid()
                    or not 0 < props.st_size <= MAX_PDF_BYTES or props.st_size != size):
                raise ArtifactStorageError("Artifact integrity check failed.")
            data = stream.read(MAX_PDF_BYTES + 1)
    if len(data) != size or not data.startswith(b"%PDF-") or sha256(data).hexdigest() != digest:
        raise ArtifactStorageError("Artifact integrity check failed.")
    return data


def discard(artifact_id):
    with _directory() as directory:
        try:
            os.unlink(_key(artifact_id), dir_fd=directory)
            os.fsync(directory)
        except FileNotFoundError:
            pass
