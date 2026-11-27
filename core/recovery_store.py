"""Bounded, Qt-free persistence for crash-recoverable session snapshots.

The store owns only its injected directory.  It never chooses an application
data path, imports Qt, or modifies a user-selected session file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from typing import Literal, Protocol
from uuid import UUID, uuid4
import weakref

from core.job_control import CancellationToken, JobCancelledError
from core.session_document import (
    MAX_JSON_VALUE_NODES,
    MAX_NESTING_DEPTH,
    MAX_SESSION_BYTES,
    SessionDocument,
    SessionDocumentError,
    parse_session_document,
    serialize_session_document,
    session_document_to_mapping,
)
from core.session_replay import validate_all_session_replays


RECOVERY_FORMAT = "gaussian-visual-solver-recovery"
RECOVERY_VERSION = 1
INDEX_FORMAT = "gaussian-visual-solver-recovery-index"
INDEX_VERSION = 1
MAX_RECOVERY_RECORD_BYTES = MAX_SESSION_BYTES + 16 * 1024
MAX_RECOVERY_NESTING_DEPTH = MAX_NESTING_DEPTH + 1
MAX_RECOVERY_JSON_VALUE_NODES = MAX_JSON_VALUE_NODES + 16
MAX_MANIFEST_BYTES = 4 * 1024
MAX_MANIFEST_NESTING_DEPTH = 2
MAX_MANIFEST_JSON_VALUE_NODES = 32
MAX_RECOVERY_ENTRIES = 16
MAX_ENTRY_FILES = 64
MAX_TEMP_FILES_PER_ENTRY = 32
MAX_LOCK_FILES = 256
MAX_LOCK_RETRIES = 32
LOCK_RETRY_DELAY_SECONDS = 0.002
_SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_UTC_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z", re.ASCII)
_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z", re.ASCII)
_HASH_RE = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_PAYLOAD_NAME_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.json\Z", re.ASCII)
_TEMP_NAME_RE = re.compile(r"\.tmp-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.json\Z", re.ASCII)
_ENVELOPE_FIELDS = frozenset({
    "format", "version", "instance_id", "session_id", "revision",
    "revision_id", "captured_at_utc", "origin", "session_document",
})
_MANIFEST_FIELDS = frozenset({
    "format", "version", "instance_id", "session_id", "current_revision_id",
    "previous_revision_id", "close_state", "close_revision_id",
})
_CLOSE_STATES = frozenset({"open", "clean_saved", "discarded", "consumed"})
_ORIGINS = frozenset({"automatic_dirty_snapshot", "restored_dirty_session"})
_ROOT_NAMES = frozenset({".store.lock", "entries", ".leases", ".claims"})


class RecoveryStoreError(RuntimeError):
    """The recovery store could not safely inspect or mutate its injected root."""


class RecoveryFormatError(RecoveryStoreError):
    """A bounded recovery envelope, manifest, or expected directory is malformed."""


class RecoveryAuthorityError(RecoveryStoreError):
    """A resource was forged, released, stale, or belongs to another store root."""


class LeaseStatus(str, Enum):
    ACQUIRED = "acquired"
    BUSY = "busy"


class ClaimStatus(str, Enum):
    ACQUIRED = "acquired"
    BUSY = "busy"
    STALE = "stale"


class RecoveryWriteStatus(str, Enum):
    WRITTEN = "written"
    BUSY = "busy"
    QUOTA_FULL = "quota_full"
    STALE = "stale"
    IMMUTABLE_COLLISION = "immutable_collision"
    IO_ERROR = "io_error"


class RecoveryLoadStatus(str, Enum):
    LOADED = "loaded"
    USED_PREVIOUS = "used_previous"
    INVALID = "invalid"
    STALE = "stale"


class RecoveryBarrierStatus(str, Enum):
    UPDATED = "updated"
    NO_RECORD = "no_record"
    STALE = "stale"
    BUSY = "busy"
    IO_ERROR = "io_error"


def _canonical_uuid(value: object, label: str) -> str:
    if type(value) is not str or _UUID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be a canonical lowercase UUID.")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        raise ValueError(f"{label} must be a canonical lowercase UUID.") from None
    if str(parsed) != value:
        raise ValueError(f"{label} must be a canonical lowercase UUID.")
    return value


def _session_id(value: object) -> str:
    if type(value) is not str or _SESSION_ID_RE.fullmatch(value) is None:
        raise ValueError("session_id must be a 1–128 character stable ASCII ID.")
    return value


def _timestamp(value: object) -> str | None:
    if value is None:
        return None
    if type(value) is not str or _UTC_RE.fullmatch(value) is None:
        raise ValueError("captured_at_utc must be strict UTC ISO text or null.")
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise ValueError("captured_at_utc is not a valid UTC timestamp.") from None
    return value


def _identity_key(identity: "RecoveryIdentity") -> str:
    return hashlib.sha256(
        (identity.instance_id + "\0" + identity.session_id).encode("ascii")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class RecoveryIdentity:
    instance_id: str
    session_id: str

    def __post_init__(self) -> None:
        _canonical_uuid(self.instance_id, "instance_id")
        _session_id(self.session_id)


@dataclass(frozen=True, slots=True)
class RecoverySnapshot:
    identity: RecoveryIdentity
    revision: int
    revision_id: str
    captured_at_utc: str | None
    origin: Literal["automatic_dirty_snapshot", "restored_dirty_session"]
    document: SessionDocument

    def __post_init__(self) -> None:
        if type(self.identity) is not RecoveryIdentity:
            raise TypeError("identity must be a RecoveryIdentity.")
        if type(self.revision) is not int or not 0 <= self.revision <= (2**63 - 1):
            raise ValueError("revision must be an integer from 0 through 2**63-1.")
        _canonical_uuid(self.revision_id, "revision_id")
        _timestamp(self.captured_at_utc)
        if type(self.origin) is not str or self.origin not in _ORIGINS:
            raise ValueError("origin is unsupported.")
        if not isinstance(self.document, SessionDocument):
            raise TypeError("document must be a validated SessionDocument.")
        if self.document.session_id != self.identity.session_id:
            raise ValueError("The document session_id does not match the recovery identity.")


@dataclass(frozen=True, slots=True)
class RecoveryCandidateRef:
    identity: RecoveryIdentity
    expected_current_revision_id: str

    def __post_init__(self) -> None:
        if type(self.identity) is not RecoveryIdentity:
            raise TypeError("identity must be a RecoveryIdentity.")
        _canonical_uuid(self.expected_current_revision_id, "expected_current_revision_id")


@dataclass(frozen=True, slots=True)
class RecoveryCandidate:
    ref: RecoveryCandidateRef
    title: str | None
    captured_at_utc: str | None
    previous_revision_id: str | None
    current_error: str | None = None


@dataclass(frozen=True, slots=True)
class RecoveryListingResult:
    candidates: tuple[RecoveryCandidate, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RecoveryLoadResult:
    status: RecoveryLoadStatus
    document: SessionDocument | None = None
    revision_id: str | None = None
    captured_at_utc: str | None = None
    origin: str | None = None
    current_error: str | None = None
    previous_error: str | None = None


@dataclass(frozen=True, slots=True)
class RecoveryWriteResult:
    status: RecoveryWriteStatus
    identity: RecoveryIdentity
    revision_id: str
    receipt: "RecoveryWriteReceipt | None" = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class RecoveryBarrierResult:
    status: RecoveryBarrierStatus
    identity: RecoveryIdentity
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class LeaseResult:
    status: LeaseStatus
    lease: "RecoveryLease | None" = None


@dataclass(frozen=True, slots=True)
class ClaimResult:
    status: ClaimStatus
    claim: "RecoveryClaim | None" = None


class RecoveryWriteReceipt:
    """Opaque in-process proof returned only after a manifest commit succeeds."""

    __slots__ = ("identity", "revision_id", "revision", "_authority", "_source_claim", "__weakref__")

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError("RecoveryWriteReceipt values are issued by RecoveryStore.commit().")

    @classmethod
    def _issue(
        cls, authority: "_RootAuthority", identity: RecoveryIdentity, revision_id: str,
        revision: int, source_claim: "RecoveryClaim | None",
    ) -> "RecoveryWriteReceipt":
        receipt = object.__new__(cls)
        object.__setattr__(receipt, "identity", identity)
        object.__setattr__(receipt, "revision_id", revision_id)
        object.__setattr__(receipt, "revision", revision)
        object.__setattr__(receipt, "_authority", authority)
        object.__setattr__(receipt, "_source_claim", None if source_claim is None else weakref.ref(source_claim))
        authority.register_receipt(receipt, identity, revision_id, revision, source_claim)
        return receipt

    def __setattr__(self, _name: str, _value: object) -> None:
        raise AttributeError("Recovery write receipts are immutable.")

    def __delattr__(self, _name: str) -> None:
        raise AttributeError("Recovery write receipts are immutable.")


class RecoveryLease:
    """Live-instance OS lease. Construction is sealed to RecoveryStore."""

    __slots__ = ("instance_id", "_authority", "_handle", "_active", "__weakref__")

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError("RecoveryLease values are issued by RecoveryStore.acquire_instance().")

    @classmethod
    def _issue(cls, authority: "_RootAuthority", instance_id: str, handle: "LockHandle") -> "RecoveryLease":
        lease = object.__new__(cls)
        object.__setattr__(lease, "instance_id", instance_id)
        object.__setattr__(lease, "_authority", authority)
        object.__setattr__(lease, "_handle", handle)
        object.__setattr__(lease, "_active", True)
        authority.register_lease(lease, instance_id, handle)
        return lease

    def __setattr__(self, _name: str, _value: object) -> None:
        raise AttributeError("Live-instance leases are immutable.")

    def __delattr__(self, _name: str) -> None:
        raise AttributeError("Live-instance leases are immutable.")

    @property
    def active(self) -> bool:
        return self._active

    def release(self) -> None:
        if not self._active:
            return
        authority = self._authority
        with authority._lock:
            handle = authority.lease_handle(self)
            if handle is None or handle is not self._handle:
                # A shallow copy carries fields but is not an issued authority. In
                # particular it must not release the original object's OS handle.
                object.__setattr__(self, "_active", False)
                return
            try:
                handle.release()
            finally:
                authority.revoke_lease(self)
                object.__setattr__(self, "_active", False)

    def __enter__(self) -> "RecoveryLease":
        if not self._active:
            raise RecoveryAuthorityError("The live-instance lease has been released.")
        return self

    def __exit__(self, _type: object, _value: object, _traceback: object) -> None:
        self.release()


class RecoveryClaim:
    """Claim keeps both source-instance and source-identity locks until release."""

    __slots__ = ("ref", "_authority", "_instance_handle", "_claim_handle", "_active", "__weakref__")

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError("RecoveryClaim values are issued by RecoveryStore.claim_candidate().")

    @classmethod
    def _issue(
        cls, authority: "_RootAuthority", ref: RecoveryCandidateRef,
        instance_handle: "LockHandle", claim_handle: "LockHandle",
    ) -> "RecoveryClaim":
        claim = object.__new__(cls)
        object.__setattr__(claim, "ref", ref)
        object.__setattr__(claim, "_authority", authority)
        object.__setattr__(claim, "_instance_handle", instance_handle)
        object.__setattr__(claim, "_claim_handle", claim_handle)
        object.__setattr__(claim, "_active", True)
        authority.register_claim(claim, ref, instance_handle, claim_handle)
        return claim

    def __setattr__(self, _name: str, _value: object) -> None:
        raise AttributeError("Recovery candidate claims are immutable.")

    def __delattr__(self, _name: str) -> None:
        raise AttributeError("Recovery candidate claims are immutable.")

    @property
    def active(self) -> bool:
        return self._active

    def release(self) -> None:
        if not self._active:
            return
        authority = self._authority
        with authority._lock:
            handles = authority.claim_handles(self)
            if handles is None or handles != (self._instance_handle, self._claim_handle):
                # Do not let a copy release the resource held by the issued claim.
                object.__setattr__(self, "_active", False)
                return
            try:
                self._claim_handle.release()
            finally:
                try:
                    self._instance_handle.release()
                finally:
                    authority.revoke_claim(self)
                    object.__setattr__(self, "_active", False)

    def __enter__(self) -> "RecoveryClaim":
        if not self._active:
            raise RecoveryAuthorityError("The recovery candidate claim has been released.")
        return self

    def __exit__(self, _type: object, _value: object, _traceback: object) -> None:
        self.release()


class LockHandle(Protocol):
    @property
    def active(self) -> bool: ...

    def release(self) -> None: ...


class LockBackend(Protocol):
    def try_lock(self, path: Path) -> LockHandle | None: ...


class _FileLockHandle:
    def __init__(self, fd: int, *, windows: bool) -> None:
        self._fd = fd
        self._windows = windows
        self._released = False
        self._release_lock = threading.Lock()

    @property
    def active(self) -> bool:
        with self._release_lock:
            return not self._released

    def release(self) -> None:
        with self._release_lock:
            if self._released:
                return
            self._released = True
            try:
                if self._windows:
                    import msvcrt

                    os.lseek(self._fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)

    def __del__(self) -> None:
        try:
            self.release()
        except BaseException:
            # Closing the descriptor is attempted even if an explicit unlock fails.
            pass


class NativeLockBackend:
    """Noninheritable, nonblocking OS file locks; file existence is not liveness."""

    def try_lock(self, path: Path) -> LockHandle | None:
        flags = os.O_CREAT | os.O_RDWR
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        if hasattr(os, "O_NOINHERIT"):
            flags |= os.O_NOINHERIT
        fd = os.open(path, flags, 0o600)
        try:
            os.set_inheritable(fd, False)
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK} or getattr(error, "winerror", None) == 33:
                        os.close(fd)
                        return None
                    raise
                return _FileLockHandle(fd, windows=True)
            import fcntl

            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno in {errno.EACCES, errno.EAGAIN}:
                    os.close(fd)
                    return None
                raise
            return _FileLockHandle(fd, windows=False)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise


class RecoveryFileOps:
    """Narrow injectable filesystem seam used for deterministic failure tests."""

    def mkdir(self, path: Path) -> None:
        path.mkdir()

    def list_names(self, path: Path, limit: int) -> tuple[str, ...]:
        names: list[str] = []
        with os.scandir(path) as iterator:
            for item in iterator:
                names.append(item.name)
                if len(names) > limit:
                    break
        return tuple(names)

    def read_bytes(self, path: Path, limit: int) -> bytes:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise RecoveryFormatError(f"{path.name} exceeds its byte limit.")
        return data

    def write_new(self, path: Path, payload: bytes) -> None:
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        if hasattr(os, "O_NOINHERIT"):
            flags |= os.O_NOINHERIT
        fd = os.open(path, flags, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())

    def publish_immutable(self, temporary: Path, destination: Path) -> None:
        # A hard link publishes complete bytes without ever replacing a UUID path.
        os.link(temporary, destination)
        try:
            temporary.unlink()
        except OSError:
            # The linked payload is complete and unreferenced until its manifest switch.
            pass

    def replace(self, source: Path, destination: Path) -> None:
        os.replace(source, destination)

    def unlink(self, path: Path) -> None:
        path.unlink()

    def rmdir(self, path: Path) -> None:
        path.rmdir()


@dataclass(frozen=True, slots=True)
class _Manifest:
    identity: RecoveryIdentity
    current_revision_id: str
    previous_revision_id: str | None
    close_state: str
    close_revision_id: str | None


@dataclass(frozen=True, slots=True)
class _Envelope:
    identity: RecoveryIdentity
    revision: int
    revision_id: str
    captured_at_utc: str | None
    origin: str
    nested: dict[str, object]
    title: str | None


class _RootAuthority:
    """Per-root exact-object issuance registry shared by store instances."""

    __slots__ = ("_lock", "_leases", "_claims", "_receipts", "__weakref__")

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._leases: weakref.WeakKeyDictionary[RecoveryLease, tuple[str, LockHandle]] = weakref.WeakKeyDictionary()
        self._claims: weakref.WeakKeyDictionary[
            RecoveryClaim, tuple[RecoveryCandidateRef, LockHandle, LockHandle]
        ] = weakref.WeakKeyDictionary()
        self._receipts: weakref.WeakKeyDictionary[
            RecoveryWriteReceipt,
            tuple[RecoveryIdentity, str, int, weakref.ReferenceType[RecoveryClaim] | None],
        ] = weakref.WeakKeyDictionary()

    def register_lease(self, lease: RecoveryLease, instance_id: str, handle: LockHandle) -> None:
        self._require_live_handle(handle)
        with self._lock:
            self._leases[lease] = (instance_id, handle)

    def lease_record(self, lease: RecoveryLease) -> tuple[str, LockHandle] | None:
        with self._lock:
            return self._leases.get(lease)

    def lease_handle(self, lease: RecoveryLease) -> LockHandle | None:
        record = self.lease_record(lease)
        return None if record is None else record[1]

    def revoke_lease(self, lease: RecoveryLease) -> None:
        with self._lock:
            self._leases.pop(lease, None)

    def register_claim(
        self, claim: RecoveryClaim, ref: RecoveryCandidateRef,
        instance_handle: LockHandle, claim_handle: LockHandle,
    ) -> None:
        self._require_live_handle(instance_handle)
        self._require_live_handle(claim_handle)
        with self._lock:
            self._claims[claim] = (ref, instance_handle, claim_handle)

    def claim_record(
        self, claim: RecoveryClaim,
    ) -> tuple[RecoveryCandidateRef, LockHandle, LockHandle] | None:
        with self._lock:
            return self._claims.get(claim)

    def claim_handles(self, claim: RecoveryClaim) -> tuple[LockHandle, LockHandle] | None:
        record = self.claim_record(claim)
        return None if record is None else (record[1], record[2])

    def revoke_claim(self, claim: RecoveryClaim) -> None:
        with self._lock:
            self._claims.pop(claim, None)

    def register_receipt(
        self, receipt: RecoveryWriteReceipt, identity: RecoveryIdentity,
        revision_id: str, revision: int, source_claim: RecoveryClaim | None,
    ) -> None:
        source = None if source_claim is None else weakref.ref(source_claim)
        with self._lock:
            self._receipts[receipt] = (identity, revision_id, revision, source)

    def receipt_record(
        self, receipt: RecoveryWriteReceipt,
    ) -> tuple[RecoveryIdentity, str, int, weakref.ReferenceType[RecoveryClaim] | None] | None:
        with self._lock:
            return self._receipts.get(receipt)

    def revoke_receipt(self, receipt: RecoveryWriteReceipt) -> None:
        with self._lock:
            self._receipts.pop(receipt, None)

    @staticmethod
    def _require_live_handle(handle: LockHandle) -> None:
        if type(getattr(handle, "active", None)) is not bool or not handle.active:
            raise RecoveryAuthorityError("A live lock handle is required for recovery authority.")


_AUTHORITY_LOCK = threading.Lock()
_ROOT_AUTHORITIES: weakref.WeakValueDictionary[str, _RootAuthority] = weakref.WeakValueDictionary()


def _authority_for(root: Path) -> _RootAuthority:
    key = os.path.normcase(str(root))
    with _AUTHORITY_LOCK:
        authority = _ROOT_AUTHORITIES.get(key)
        if authority is None:
            authority = _RootAuthority()
            _ROOT_AUTHORITIES[key] = authority
        return authority


class RecoveryStore:
    """An injected-root, bounded store for immutable recovery snapshots."""

    def __init__(
        self,
        storage_root: str | os.PathLike[str],
        *,
        lock_backend: LockBackend | None = None,
        file_ops: RecoveryFileOps | None = None,
        lock_retries: int = MAX_LOCK_RETRIES,
        retry_delay: float = LOCK_RETRY_DELAY_SECONDS,
    ) -> None:
        if storage_root is None or not os.fspath(storage_root):
            raise ValueError("RecoveryStore requires an explicit storage_root.")
        if type(lock_retries) is not int or lock_retries < 1 or lock_retries > 256:
            raise ValueError("lock_retries must be between 1 and 256.")
        if type(retry_delay) not in {int, float} or retry_delay < 0 or retry_delay > 0.05:
            raise ValueError("retry_delay must be between 0 and 50 ms.")
        self._root = Path(storage_root).expanduser().resolve(strict=False)
        self._authority = _authority_for(self._root)
        self._locks = NativeLockBackend() if lock_backend is None else lock_backend
        self._fs = RecoveryFileOps() if file_ops is None else file_ops
        self._lock_retries = lock_retries
        self._retry_delay = float(retry_delay)

    @property
    def storage_root(self) -> Path:
        """Return the canonical injected root for diagnostics and containment tests."""

        return self._root

    def acquire_instance(self, instance_id: str) -> LeaseResult:
        _canonical_uuid(instance_id, "instance_id")
        self._ensure_layout()
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return LeaseResult(LeaseStatus.BUSY)
        try:
            self._prune_lock_files(self._leases_dir(), _UUID_LOCK_RE, MAX_LOCK_FILES)
            self._prune_lock_files(self._claims_dir(), _HASH_LOCK_RE, MAX_RECOVERY_ENTRIES)
            handle = self._try_lease_lock(instance_id)
            if handle is None:
                return LeaseResult(LeaseStatus.BUSY)
            return LeaseResult(LeaseStatus.ACQUIRED, RecoveryLease._issue(self._authority, instance_id, handle))
        finally:
            store_lock.release()

    def list_candidates(self) -> RecoveryListingResult:
        self._ensure_layout()
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            raise RecoveryStoreError("Recovery listing is busy; retry shortly.")
        candidates: list[RecoveryCandidate] = []
        warnings: list[str] = []
        try:
            self._validate_root_names()
            self._prune_lock_files(self._leases_dir(), _UUID_LOCK_RE, MAX_LOCK_FILES)
            self._prune_lock_files(self._claims_dir(), _HASH_LOCK_RE, MAX_RECOVERY_ENTRIES)
            lease_names = self._fs.list_names(self._leases_dir(), MAX_LOCK_FILES)
            if len(lease_names) > MAX_LOCK_FILES:
                raise RecoveryFormatError("The bounded lease-file inventory changed during listing.")
            entry_paths = self._entry_paths()
            for entry in entry_paths:
                self._assert_contained(entry)
                if not entry.is_dir():
                    raise RecoveryFormatError(f"Unexpected non-directory in recovery entries: {entry.name}.")
                self._validate_entry_key(entry.name)
                self._validate_entry_names(entry)
                manifest_path = entry / "manifest.json"
                if not manifest_path.exists():
                    warning = self._clean_orphan_entry(entry)
                    if warning:
                        warnings.append(warning)
                    continue
                manifest = self._read_manifest(manifest_path, entry.name)
                if manifest.close_state != "open":
                    warning = self._cleanup_terminal(entry, manifest)
                    if warning:
                        warnings.append(warning)
                    continue
                lease_path = self._lease_path(manifest.identity.instance_id)
                if lease_path.name in lease_names:
                    lease_handle = self._try_lock(lease_path)
                    if lease_handle is None:
                        continue
                    lease_handle.release()
                ref = RecoveryCandidateRef(manifest.identity, manifest.current_revision_id)
                title: str | None = None
                capture: str | None = None
                current_error: str | None = None
                try:
                    envelope = self._read_envelope(
                        entry / f"{manifest.current_revision_id}.json", manifest.identity
                    )
                    title = envelope.title
                    capture = envelope.captured_at_utc
                except (RecoveryFormatError, SessionDocumentError, ValueError, TypeError) as error:
                    current_error = self._short_error(error)
                candidates.append(RecoveryCandidate(
                    ref, title, capture, manifest.previous_revision_id, current_error
                ))
        finally:
            store_lock.release()
        return RecoveryListingResult(tuple(candidates), tuple(warnings))

    def claim_candidate(self, ref: RecoveryCandidateRef) -> ClaimResult:
        if type(ref) is not RecoveryCandidateRef:
            raise TypeError("ref must be a RecoveryCandidateRef.")
        self._ensure_layout()
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return ClaimResult(ClaimStatus.BUSY)
        instance_handle: LockHandle | None = None
        claim_handle: LockHandle | None = None
        try:
            self._prune_lock_files(self._leases_dir(), _UUID_LOCK_RE, MAX_LOCK_FILES)
            self._prune_lock_files(self._claims_dir(), _HASH_LOCK_RE, MAX_RECOVERY_ENTRIES)
            entry = self._entry_path(ref.identity)
            self._assert_contained(entry)
            self._validate_entry_key(entry.name)
            if not entry.exists():
                return ClaimResult(ClaimStatus.STALE)
            manifest = self._read_manifest(entry / "manifest.json", entry.name)
            if manifest.close_state != "open" or manifest.identity != ref.identity:
                return ClaimResult(ClaimStatus.STALE)
            if manifest.current_revision_id != ref.expected_current_revision_id:
                return ClaimResult(ClaimStatus.STALE)
            instance_handle = self._try_lease_lock(ref.identity.instance_id)
            if instance_handle is None:
                return ClaimResult(ClaimStatus.BUSY)
            claim_handle = self._try_lock(self._claim_path(ref.identity))
            if claim_handle is None:
                instance_handle.release()
                instance_handle = None
                return ClaimResult(ClaimStatus.BUSY)
            # Re-read under the admission lock before granting authority.
            check = self._read_manifest(entry / "manifest.json", entry.name)
            if check != manifest or check.current_revision_id != ref.expected_current_revision_id:
                claim_handle.release()
                instance_handle.release()
                claim_handle = instance_handle = None
                return ClaimResult(ClaimStatus.STALE)
            claim = RecoveryClaim._issue(self._authority, ref, instance_handle, claim_handle)
            instance_handle = claim_handle = None
            return ClaimResult(ClaimStatus.ACQUIRED, claim)
        finally:
            if claim_handle is not None:
                claim_handle.release()
            if instance_handle is not None:
                instance_handle.release()
            store_lock.release()

    def load_candidate(
        self,
        ref: RecoveryCandidateRef,
        *,
        claim: RecoveryClaim,
        cancellation: CancellationToken | None = None,
    ) -> RecoveryLoadResult:
        self._verify_claim(claim, ref)
        self._check_cancel(cancellation)
        entry = self._entry_path(ref.identity)
        self._assert_contained(entry)
        manifest = self._read_manifest(entry / "manifest.json", entry.name)
        if manifest.close_state != "open" or manifest.current_revision_id != ref.expected_current_revision_id:
            return RecoveryLoadResult(RecoveryLoadStatus.STALE)
        current_error: str | None = None
        try:
            current = self._load_revision(
                entry / f"{manifest.current_revision_id}.json", manifest.identity, cancellation
            )
            return RecoveryLoadResult(
                RecoveryLoadStatus.LOADED, current.document, current.revision_id,
                current.captured_at_utc, current.origin,
            )
        except (RecoveryFormatError, SessionDocumentError, ArithmeticError, TypeError, ValueError, OverflowError) as error:
            current_error = self._short_error(error)
        if manifest.previous_revision_id is None:
            return RecoveryLoadResult(RecoveryLoadStatus.INVALID, current_error=current_error)
        self._check_cancel(cancellation)
        try:
            previous = self._load_revision(
                entry / f"{manifest.previous_revision_id}.json", manifest.identity, cancellation
            )
            return RecoveryLoadResult(
                RecoveryLoadStatus.USED_PREVIOUS, previous.document, previous.revision_id,
                previous.captured_at_utc, previous.origin, current_error,
            )
        except (RecoveryFormatError, SessionDocumentError, ArithmeticError, TypeError, ValueError, OverflowError) as error:
            return RecoveryLoadResult(
                RecoveryLoadStatus.INVALID, current_error=current_error,
                previous_error=self._short_error(error),
            )

    def commit(
        self,
        snapshot: RecoverySnapshot,
        *,
        lease: RecoveryLease,
        source_claim: RecoveryClaim | None = None,
        cancellation: CancellationToken | None = None,
    ) -> RecoveryWriteResult:
        if type(snapshot) is not RecoverySnapshot:
            raise TypeError("snapshot must be a RecoverySnapshot.")
        self._ensure_layout()
        self._verify_lease(lease, snapshot.identity.instance_id)
        if snapshot.origin == "restored_dirty_session":
            if source_claim is None:
                raise RecoveryAuthorityError(
                    "A restored dirty session requires its live source claim for commit."
                )
            self._verify_claim(source_claim, source_claim.ref)
            source_identity = source_claim.ref.identity
            if (source_identity.instance_id == snapshot.identity.instance_id
                    or source_identity.session_id == snapshot.identity.session_id):
                raise RecoveryAuthorityError(
                    "A restored dirty session must use fresh instance and session IDs."
                )
            if not self._claim_is_current(source_claim):
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="The source recovery claim is no longer current.",
                )
        elif source_claim is not None:
            raise RecoveryAuthorityError(
                "A source claim may be attached only to a restored dirty session."
            )
        try:
            self._check_cancel(cancellation)
            # Public serialization validates every branch once and is cancellable.
            session_bytes = serialize_session_document(snapshot.document, cancellation=cancellation)
            self._check_cancel(cancellation)
            mapping = session_document_to_mapping(snapshot.document)
            payload = self._encode_envelope(snapshot, mapping, session_bytes)
        except JobCancelledError:
            raise
        except (SessionDocumentError, TypeError, ValueError) as error:
            return RecoveryWriteResult(
                RecoveryWriteStatus.IO_ERROR, snapshot.identity, snapshot.revision_id,
                detail=f"Snapshot validation failed: {self._short_error(error)}",
            )

        entry = self._entry_path(snapshot.identity)
        if source_claim is not None and entry.exists():
            return RecoveryWriteResult(
                RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                detail="A source-bound restore must commit to a previously unused target identity.",
            )
        initial = self._read_manifest_optional(entry)
        old_current: _Envelope | None = None
        old_previous: _Envelope | None = None
        if initial is not None:
            if initial.identity != snapshot.identity or initial.close_state in {"discarded", "consumed"}:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="The recovery identity is terminal or does not match.",
                )
            old_current = self._validated_old(entry, initial, initial.current_revision_id)
            if initial.previous_revision_id is not None:
                old_previous = self._validated_old(entry, initial, initial.previous_revision_id)
            valid_revisions = [item.revision for item in (old_current, old_previous) if item is not None]
            if valid_revisions and snapshot.revision <= max(valid_revisions):
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="Recovery revision is not newer than the validated stored revision.",
                )
            if initial.close_state == "clean_saved" and snapshot.revision_id == initial.close_revision_id:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="A clean-saved revision cannot be reopened by a stale commit.",
                )

        self._check_cancel(cancellation)
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return RecoveryWriteResult(
                RecoveryWriteStatus.BUSY, snapshot.identity, snapshot.revision_id,
                detail="Recovery metadata is busy; retry the snapshot.",
            )
        durable = False
        warning: str | None = None
        receipt: RecoveryWriteReceipt | None = None
        self._authority._lock.acquire()
        try:
            self._check_cancel(cancellation)
            # Keep the exact issued lease/claim live through the manifest switch.
            self._verify_lease(lease, snapshot.identity.instance_id)
            self._validate_root_names()
            self._prune_lock_files(self._leases_dir(), _UUID_LOCK_RE, MAX_LOCK_FILES)
            self._prune_lock_files(self._claims_dir(), _HASH_LOCK_RE, MAX_RECOVERY_ENTRIES)
            current_manifest = self._read_manifest_optional(entry)
            if current_manifest != initial:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="The recovery manifest changed during validation.",
                )
            if current_manifest is not None and current_manifest.close_state in {"discarded", "consumed"}:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                    detail="The recovery entry is terminal.",
                )
            if source_claim is not None:
                self._verify_claim(source_claim, source_claim.ref)
                if not self._claim_is_current(source_claim):
                    return RecoveryWriteResult(
                        RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                        detail="The source recovery claim changed before target commit.",
                    )
                if entry.exists():
                    return RecoveryWriteResult(
                        RecoveryWriteStatus.STALE, snapshot.identity, snapshot.revision_id,
                        detail="A source-bound restore target identity is no longer fresh.",
                    )
            proposed_payload_name = f"{snapshot.revision_id}.json"
            if entry.exists() and proposed_payload_name in self._entry_names(entry):
                return RecoveryWriteResult(
                    RecoveryWriteStatus.IMMUTABLE_COLLISION, snapshot.identity,
                    snapshot.revision_id,
                    detail="The generated payload ID already exists and will not be overwritten.",
                )
            try:
                self._sweep_terminal_entries()
                self._ensure_entry_for_write(entry)
                self._cleanup_orphans(entry, current_manifest)
                names = self._entry_names(entry)
                if any(name == f"{snapshot.revision_id}.json" for name in names):
                    return RecoveryWriteResult(
                        RecoveryWriteStatus.IMMUTABLE_COLLISION, snapshot.identity, snapshot.revision_id,
                        detail="The generated payload ID already exists and will not be overwritten.",
                    )
                previous_id: str | None = None
                if old_current is not None:
                    previous_id = old_current.revision_id
                elif old_previous is not None:
                    previous_id = old_previous.revision_id
                temp_payload = self._temporary_path(entry)
                final_payload = entry / f"{snapshot.revision_id}.json"
                self._write_new(temp_payload, payload)
                self._assert_contained(final_payload)
                self._fs.publish_immutable(temp_payload, final_payload)
                new_manifest = _Manifest(
                    snapshot.identity, snapshot.revision_id, previous_id, "open", None
                )
                self._publish_manifest(entry, new_manifest)
                durable = True
                try:
                    self._cleanup_orphans(entry, new_manifest)
                except (OSError, RecoveryStoreError) as error:
                    warning = f"Snapshot is durable; orphan cleanup is pending: {self._short_error(error)}"
                receipt = RecoveryWriteReceipt._issue(
                    self._authority, snapshot.identity, snapshot.revision_id, snapshot.revision,
                    source_claim,
                )
            except FileExistsError:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.IMMUTABLE_COLLISION, snapshot.identity, snapshot.revision_id,
                    detail="A generated temporary or immutable payload path already exists.",
                )
            except _QuotaFull as error:
                return RecoveryWriteResult(
                    RecoveryWriteStatus.QUOTA_FULL, snapshot.identity, snapshot.revision_id,
                    detail=str(error),
                )
            except OSError as error:
                if not durable:
                    return RecoveryWriteResult(
                        RecoveryWriteStatus.IO_ERROR, snapshot.identity, snapshot.revision_id,
                        detail=self._short_error(error),
                    )
                warning = f"Snapshot is durable; cleanup is pending: {self._short_error(error)}"
        except OSError as error:
            return RecoveryWriteResult(
                RecoveryWriteStatus.IO_ERROR, snapshot.identity, snapshot.revision_id,
                detail=self._short_error(error),
            )
        except RecoveryAuthorityError:
            raise
        except RecoveryStoreError as error:
            return RecoveryWriteResult(
                RecoveryWriteStatus.IO_ERROR, snapshot.identity, snapshot.revision_id,
                detail=self._short_error(error),
            )
        finally:
            self._authority._lock.release()
            store_lock.release()
        if not durable:
            return RecoveryWriteResult(
                RecoveryWriteStatus.IO_ERROR, snapshot.identity, snapshot.revision_id,
                detail="The recovery payload was not committed.",
            )
        return RecoveryWriteResult(
            RecoveryWriteStatus.WRITTEN, snapshot.identity, snapshot.revision_id, receipt, warning
        )

    def mark_clean_saved(
        self,
        identity: RecoveryIdentity,
        *,
        lease: RecoveryLease,
        captured_revision_id: str,
        latest_revision_id: str,
    ) -> RecoveryBarrierResult:
        self._verify_lease(lease, identity.instance_id)
        self._ensure_layout()
        _canonical_uuid(captured_revision_id, "captured_revision_id")
        _canonical_uuid(latest_revision_id, "latest_revision_id")
        if captured_revision_id != latest_revision_id:
            return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, identity,
                                         "The explicit-save revision is no longer newest.")
        return self._terminalize_live(identity, lease, "clean_saved", captured_revision_id)

    def discard_live(
        self, identity: RecoveryIdentity, *, lease: RecoveryLease
    ) -> RecoveryBarrierResult:
        if type(identity) is not RecoveryIdentity:
            raise TypeError("identity must be a RecoveryIdentity.")
        self._verify_lease(lease, identity.instance_id)
        self._ensure_layout()
        return self._terminalize_live(identity, lease, "discarded", None)

    def mark_discarded(self, claim: RecoveryClaim) -> RecoveryBarrierResult:
        if type(claim) is not RecoveryClaim:
            raise RecoveryAuthorityError("An authentic open RecoveryClaim is required.")
        self._verify_claim(claim, claim.ref)
        return self._terminalize_claim(claim, "discarded")

    def mark_consumed(
        self,
        claim: RecoveryClaim,
        *,
        receipt: RecoveryWriteReceipt,
    ) -> RecoveryBarrierResult:
        if type(claim) is not RecoveryClaim:
            raise RecoveryAuthorityError("An authentic open RecoveryClaim is required.")
        self._verify_claim(claim, claim.ref)
        receipt_record = self._verify_receipt(receipt, claim=claim)
        self._ensure_layout()
        source = claim.ref.identity
        target = receipt.identity
        if target.instance_id == source.instance_id or target.session_id == source.session_id:
            raise RecoveryAuthorityError("Consumed recovery requires a fresh target session and instance.")
        try:
            source_entry = self._entry_path(source)
            source_manifest = self._read_manifest(source_entry / "manifest.json", source_entry.name)
            if source_manifest.close_state != "open" or source_manifest.current_revision_id != claim.ref.expected_current_revision_id:
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The claimed source changed before consume.")
            target_entry = self._entry_path(target)
            target_manifest = self._read_manifest(target_entry / "manifest.json", target_entry.name)
            if target_manifest.identity != target or target_manifest.close_state != "open":
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The durable target is no longer open.")
            target_ids = {target_manifest.current_revision_id, target_manifest.previous_revision_id}
            if (receipt_record[1] not in target_ids
                    or target_manifest.current_revision_id != receipt_record[1]
                    and target_manifest.previous_revision_id != receipt_record[1]):
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The store receipt is no longer represented by the target manifest.")
            loaded = self._load_revision(
                target_entry / f"{receipt_record[1]}.json", target, cancellation=None
            )
            if loaded.revision != receipt_record[2]:
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The target revision does not match the successful write receipt.")
        except (OSError, RecoveryStoreError, SessionDocumentError, ArithmeticError, TypeError,
                ValueError, OverflowError) as error:
            return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source, self._short_error(error))

        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return RecoveryBarrierResult(RecoveryBarrierStatus.BUSY, source,
                                         "Recovery metadata is busy; retry consume.")
        self._authority._lock.acquire()
        try:
            self._verify_claim(claim, claim.ref)
            self._verify_receipt(receipt, claim=claim)
            source_entry = self._entry_path(source)
            current_source = self._read_manifest(source_entry / "manifest.json", source_entry.name)
            if current_source != source_manifest or current_source.close_state != "open" or current_source.current_revision_id != claim.ref.expected_current_revision_id:
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The claimed source changed before consume.")
            target_entry = self._entry_path(target)
            current_target = self._read_manifest(target_entry / "manifest.json", target_entry.name)
            if current_target != target_manifest or current_target.identity != target or current_target.close_state != "open":
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, source,
                                             "The durable target changed before consume.")
            updated = _Manifest(source, source_manifest.current_revision_id,
                                source_manifest.previous_revision_id, "consumed", None)
            self._publish_manifest(source_entry, updated)
            self._authority.revoke_receipt(receipt)
            warning = self._cleanup_terminal(source_entry, updated)
            return RecoveryBarrierResult(RecoveryBarrierStatus.UPDATED, source, warning)
        except (OSError, RecoveryStoreError) as error:
            return RecoveryBarrierResult(RecoveryBarrierStatus.IO_ERROR, source, self._short_error(error))
        finally:
            self._authority._lock.release()
            store_lock.release()

    def _terminalize_live(
        self,
        identity: RecoveryIdentity,
        lease: RecoveryLease,
        state: str,
        close_revision_id: str | None,
    ) -> RecoveryBarrierResult:
        if type(identity) is not RecoveryIdentity:
            raise TypeError("identity must be a RecoveryIdentity.")
        self._verify_lease(lease, identity.instance_id)
        self._ensure_layout()
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return RecoveryBarrierResult(RecoveryBarrierStatus.BUSY, identity,
                                         "Recovery metadata is busy; retry the close barrier.")
        self._authority._lock.acquire()
        try:
            self._verify_lease(lease, identity.instance_id)
            entry = self._entry_path(identity)
            manifest = self._read_manifest_optional(entry)
            if manifest is None:
                self._clean_orphan_entry(entry, missing_ok=True)
                return RecoveryBarrierResult(RecoveryBarrierStatus.NO_RECORD, identity)
            if manifest.identity != identity or manifest.close_state != "open":
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, identity,
                                             "The recovery entry is no longer open.")
            terminal = _Manifest(identity, manifest.current_revision_id,
                                 manifest.previous_revision_id, state, close_revision_id)
            self._publish_manifest(entry, terminal)
            warning = self._cleanup_terminal(entry, terminal)
            return RecoveryBarrierResult(RecoveryBarrierStatus.UPDATED, identity, warning)
        except (OSError, RecoveryStoreError) as error:
            return RecoveryBarrierResult(RecoveryBarrierStatus.IO_ERROR, identity, self._short_error(error))
        finally:
            self._authority._lock.release()
            store_lock.release()

    def _terminalize_claim(
        self, claim: RecoveryClaim, state: str
    ) -> RecoveryBarrierResult:
        self._verify_claim(claim, claim.ref)
        self._ensure_layout()
        identity = claim.ref.identity
        store_lock = self._acquire_store_lock()
        if store_lock is None:
            return RecoveryBarrierResult(RecoveryBarrierStatus.BUSY, identity,
                                         "Recovery metadata is busy; retry the candidate barrier.")
        self._authority._lock.acquire()
        try:
            self._verify_claim(claim, claim.ref)
            entry = self._entry_path(identity)
            manifest = self._read_manifest(entry / "manifest.json", entry.name)
            if manifest.close_state != "open" or manifest.current_revision_id != claim.ref.expected_current_revision_id:
                return RecoveryBarrierResult(RecoveryBarrierStatus.STALE, identity,
                                             "The claimed source changed before its terminal transition.")
            terminal = _Manifest(identity, manifest.current_revision_id,
                                 manifest.previous_revision_id, state, None)
            self._publish_manifest(entry, terminal)
            warning = self._cleanup_terminal(entry, terminal)
            return RecoveryBarrierResult(RecoveryBarrierStatus.UPDATED, identity, warning)
        except (OSError, RecoveryStoreError) as error:
            return RecoveryBarrierResult(RecoveryBarrierStatus.IO_ERROR, identity, self._short_error(error))
        finally:
            self._authority._lock.release()
            store_lock.release()

    def _cleanup_terminal(self, entry: Path, manifest: _Manifest) -> str | None:
        try:
            self._validate_entry_names(entry)
            for name in self._entry_names(entry):
                if name == "manifest.json":
                    continue
                if not (_PAYLOAD_NAME_RE.fullmatch(name) or _TEMP_NAME_RE.fullmatch(name)):
                    raise RecoveryFormatError(f"Unexpected file in terminal recovery entry: {name}.")
                self._unlink(entry / name)
            self._unlink(entry / "manifest.json")
            self._rmdir(entry)
            return None
        except (OSError, RecoveryStoreError) as error:
            return f"Terminal marker is durable; entry cleanup is pending: {self._short_error(error)}"

    def _clean_orphan_entry(self, entry: Path, *, missing_ok: bool = False) -> str | None:
        self._assert_contained(entry)
        if not entry.exists():
            return None if missing_ok else None
        try:
            names = self._entry_names(entry)
            if "manifest.json" in names:
                return None
            for name in names:
                if not (_PAYLOAD_NAME_RE.fullmatch(name) or _TEMP_NAME_RE.fullmatch(name)):
                    raise RecoveryFormatError(f"Unexpected file in manifestless recovery entry: {name}.")
                self._unlink(entry / name)
            self._rmdir(entry)
            return None
        except OSError as error:
            return f"Orphan entry cleanup is pending: {self._short_error(error)}"

    def _ensure_layout(self) -> None:
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            self._assert_contained(self._root)
            for path in (self._entries_dir(), self._leases_dir(), self._claims_dir()):
                self._assert_contained(path)
                try:
                    self._fs.mkdir(path)
                except FileExistsError:
                    if not path.is_dir():
                        raise
                self._assert_contained(path)
                if not path.is_dir():
                    raise RecoveryStoreError(f"Expected a recovery directory at {path.name}.")
            self._validate_root_names()
        except RecoveryStoreError:
            raise
        except OSError as error:
            raise RecoveryStoreError(f"Could not prepare the injected recovery root: {error}") from error

    def _validate_root_names(self) -> None:
        self._assert_contained(self._root)
        names = self._fs.list_names(self._root, len(_ROOT_NAMES))
        unexpected = set(names) - _ROOT_NAMES
        if len(names) > len(_ROOT_NAMES) or unexpected:
            raise RecoveryFormatError("Recovery root contains unexpected or excessive files.")

    def _entry_paths(self) -> tuple[Path, ...]:
        entries = self._entries_dir()
        self._assert_contained(entries)
        names = self._fs.list_names(entries, MAX_RECOVERY_ENTRIES)
        if len(names) > MAX_RECOVERY_ENTRIES:
            raise RecoveryFormatError(f"Recovery entry directory exceeds {MAX_RECOVERY_ENTRIES} physical entries.")
        for name in names:
            self._validate_entry_key(name)
        paths = tuple(entries / name for name in names)
        for path in paths:
            self._assert_contained(path)
            if not path.is_dir():
                raise RecoveryFormatError(f"Recovery entry {path.name} is not a directory.")
        return paths

    def _validate_entry_names(self, entry: Path) -> None:
        for name in self._entry_names(entry):
            path = entry / name
            self._assert_contained(path)
            if not path.is_file():
                raise RecoveryFormatError(f"Recovery entry member {name} is not a regular file.")

    def _entry_names(self, entry: Path) -> tuple[str, ...]:
        self._assert_contained(entry)
        names = self._fs.list_names(entry, MAX_ENTRY_FILES)
        if len(names) > MAX_ENTRY_FILES:
            raise RecoveryFormatError(f"Recovery entry {entry.name} has too many files.")
        if sum(1 for name in names if _TEMP_NAME_RE.fullmatch(name)) > MAX_TEMP_FILES_PER_ENTRY:
            raise RecoveryFormatError(f"Recovery entry {entry.name} has too many temporary files.")
        for name in names:
            if name != "manifest.json" and not (
                _PAYLOAD_NAME_RE.fullmatch(name) or _TEMP_NAME_RE.fullmatch(name)
            ):
                raise RecoveryFormatError(f"Unexpected file in recovery entry: {name}.")
        return names

    @staticmethod
    def _validate_entry_key(name: str) -> None:
        if type(name) is not str or _HASH_RE.fullmatch(name) is None:
            raise RecoveryFormatError("Recovery entry name is not a generated identity digest.")

    def _ensure_entry_for_write(self, entry: Path) -> None:
        self._assert_contained(entry)
        if entry.exists():
            if not entry.is_dir():
                raise RecoveryFormatError("The identity entry path is not a directory.")
            return
        entries = self._entries_dir()
        paths = self._entry_paths()
        if len(paths) >= MAX_RECOVERY_ENTRIES:
            raise _QuotaFull("The 16 physical recovery-entry directory limit is full.")
        self._assert_contained(entries)
        self._assert_contained(entry)
        self._fs.mkdir(entry)
        self._assert_contained(entry)

    def _sweep_terminal_entries(self) -> None:
        for entry in self._entry_paths():
            self._assert_contained(entry)
            self._validate_entry_names(entry)
            manifest_path = entry / "manifest.json"
            if not manifest_path.exists():
                self._clean_orphan_entry(entry)
                continue
            manifest = self._read_manifest(manifest_path, entry.name)
            if manifest.close_state != "open":
                self._cleanup_terminal(entry, manifest)

    def _prune_lock_files(self, directory: Path, pattern: re.Pattern[str], limit: int) -> None:
        self._assert_contained(directory)
        names = self._fs.list_names(directory, limit)
        if len(names) > limit:
            raise RecoveryFormatError(f"Lock directory {directory.name} exceeds its bounded file count.")
        for name in names:
            if pattern.fullmatch(name) is None:
                raise RecoveryFormatError(f"Unexpected file in lock directory: {name}.")
            path = directory / name
            handle = self._try_lock(path)
            if handle is not None:
                handle.release()
                self._unlink(path)

    def _cleanup_orphans(self, entry: Path, manifest: _Manifest | None) -> None:
        names = self._entry_names(entry)
        referenced = {"manifest.json"} if manifest is not None else set()
        if manifest is not None:
            referenced.update(
                f"{item}.json" for item in (manifest.current_revision_id, manifest.previous_revision_id) if item
            )
        for name in names:
            if name not in referenced:
                self._unlink(entry / name)

    def _read_manifest_optional(self, entry: Path) -> _Manifest | None:
        self._assert_contained(entry)
        if not entry.exists():
            return None
        self._assert_contained(entry)
        manifest_path = entry / "manifest.json"
        self._assert_contained(manifest_path)
        if not manifest_path.exists():
            return None
        return self._read_manifest(manifest_path, entry.name)

    def _read_manifest(self, path: Path, entry_key: str) -> _Manifest:
        self._assert_contained(path)
        try:
            raw = self._fs.read_bytes(path, MAX_MANIFEST_BYTES)
        except FileNotFoundError:
            raise RecoveryFormatError("The recovery manifest is missing.") from None
        manifest = _decode_manifest(raw)
        if _identity_key(manifest.identity) != entry_key:
            raise RecoveryFormatError("Manifest identity does not match its hashed directory.")
        return manifest

    def _read_envelope(
        self, path: Path, expected_identity: RecoveryIdentity
    ) -> _Envelope:
        self._assert_contained(path)
        try:
            raw = self._fs.read_bytes(path, MAX_RECOVERY_RECORD_BYTES)
        except FileNotFoundError:
            raise RecoveryFormatError(f"Recovery payload {path.name} is missing.") from None
        envelope = _decode_envelope(raw)
        if envelope.identity != expected_identity:
            raise RecoveryFormatError("Recovery payload identity does not match its manifest.")
        expected_id = path.stem
        if envelope.revision_id != expected_id:
            raise RecoveryFormatError("Recovery payload revision_id does not match its filename.")
        return envelope

    def _load_revision(
        self, path: Path, identity: RecoveryIdentity, cancellation: CancellationToken | None
    ) -> "_LoadedEnvelope":
        self._check_cancel(cancellation)
        envelope = self._read_envelope(path, identity)
        self._check_cancel(cancellation)
        nested_bytes = _encode_nested_mapping(envelope.nested)
        self._check_cancel(cancellation)
        document = parse_session_document(nested_bytes)
        self._check_cancel(cancellation)
        if document.session_id != identity.session_id:
            raise RecoveryFormatError("Nested session_id does not match its recovery identity.")
        validate_all_session_replays(document, cancellation=cancellation)
        self._check_cancel(cancellation)
        return _LoadedEnvelope(envelope.identity, envelope.revision, envelope.revision_id,
                               envelope.captured_at_utc, envelope.origin, envelope.nested,
                               envelope.title, document)

    def _validated_old(
        self, entry: Path, manifest: _Manifest, revision_id: str
    ) -> _Envelope | None:
        try:
            loaded = self._load_revision(entry / f"{revision_id}.json", manifest.identity, None)
            return loaded  # type: ignore[return-value]
        except (RecoveryFormatError, SessionDocumentError, ArithmeticError, TypeError, ValueError, OverflowError):
            return None

    def _encode_envelope(
        self, snapshot: RecoverySnapshot, mapping: dict[str, object], session_bytes: bytes
    ) -> bytes:
        value = {
            "format": RECOVERY_FORMAT,
            "version": RECOVERY_VERSION,
            "instance_id": snapshot.identity.instance_id,
            "session_id": snapshot.identity.session_id,
            "revision": snapshot.revision,
            "revision_id": snapshot.revision_id,
            "captured_at_utc": snapshot.captured_at_utc,
            "origin": snapshot.origin,
            "session_document": mapping,
        }
        if len(session_bytes) > MAX_SESSION_BYTES:
            raise SessionDocumentError("Session exceeds its public byte limit.")
        try:
            raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
        except (UnicodeError, TypeError, ValueError, OverflowError) as error:
            raise RecoveryFormatError(f"Recovery envelope cannot be encoded: {error}") from None
        if len(raw) > MAX_RECOVERY_RECORD_BYTES:
            raise RecoveryFormatError("Recovery envelope exceeds its public byte limit.")
        # Check our own output envelope, without reparsing/replaying the immutable document.
        _decode_envelope(raw)
        return raw

    def _publish_manifest(self, entry: Path, manifest: _Manifest) -> None:
        payload = _encode_manifest(manifest)
        temporary = self._temporary_path(entry)
        self._write_new(temporary, payload)
        destination = entry / "manifest.json"
        self._assert_contained(temporary)
        self._assert_contained(destination)
        self._fs.replace(temporary, destination)

    def _write_new(self, path: Path, payload: bytes) -> None:
        self._assert_contained(path.parent)
        self._assert_contained(path)
        self._fs.write_new(path, payload)
        self._assert_contained(path)

    def _unlink(self, path: Path) -> None:
        self._assert_contained(path)
        self._fs.unlink(path)

    def _rmdir(self, path: Path) -> None:
        self._assert_contained(path)
        self._fs.rmdir(path)

    def _temporary_path(self, entry: Path) -> Path:
        return entry / f".tmp-{uuid4()}.json"

    def _try_lock(self, path: Path) -> LockHandle | None:
        self._assert_contained(path.parent)
        self._assert_contained(path)
        return self._locks.try_lock(path)

    def _try_lease_lock(self, instance_id: str) -> LockHandle | None:
        """Acquire a lease while keeping its bounded inventory inside the cap.

        Callers hold the store metadata lock, so cooperating stores cannot add
        another lease path between this inventory check and the OS lock open.
        """
        path = self._lease_path(instance_id)
        names = self._fs.list_names(self._leases_dir(), MAX_LOCK_FILES)
        if len(names) > MAX_LOCK_FILES:
            raise RecoveryFormatError("The bounded lease-file inventory changed during acquisition.")
        if path.name not in names and len(names) >= MAX_LOCK_FILES:
            raise RecoveryStoreError(
                "The recovery lease-file limit is full; retry after a live lease ends and its file can be pruned."
            )
        return self._try_lock(path)

    def _acquire_store_lock(self) -> LockHandle | None:
        path = self._root / ".store.lock"
        for attempt in range(self._lock_retries):
            handle = self._try_lock(path)
            if handle is not None:
                return handle
            if attempt + 1 < self._lock_retries and self._retry_delay:
                time.sleep(self._retry_delay)
        return None

    def _lease_path(self, instance_id: str) -> Path:
        return self._leases_dir() / f"{instance_id}.lock"

    def _claim_path(self, identity: RecoveryIdentity) -> Path:
        return self._claims_dir() / f"{_identity_key(identity)}.lock"

    def _entry_path(self, identity: RecoveryIdentity) -> Path:
        return self._entries_dir() / _identity_key(identity)

    def _entries_dir(self) -> Path:
        return self._root / "entries"

    def _leases_dir(self) -> Path:
        return self._root / ".leases"

    def _claims_dir(self) -> Path:
        return self._root / ".claims"

    def _verify_lease(self, lease: RecoveryLease, instance_id: str) -> None:
        if type(lease) is not RecoveryLease or lease._authority is not self._authority or not lease.active:
            raise RecoveryAuthorityError("An authentic open RecoveryLease from this root is required.")
        record = self._authority.lease_record(lease)
        if (record is None or record[1] is not lease._handle
                or not self._handle_is_live(record[1]) or lease.instance_id != record[0]):
            raise RecoveryAuthorityError("The live-instance lease is not the exact issued resource.")
        if record[0] != instance_id:
            raise RecoveryAuthorityError("The live-instance lease belongs to another instance.")

    def _verify_claim(self, claim: RecoveryClaim, ref: RecoveryCandidateRef) -> None:
        if type(claim) is not RecoveryClaim or claim._authority is not self._authority or not claim.active:
            raise RecoveryAuthorityError("An authentic open RecoveryClaim from this root is required.")
        record = self._authority.claim_record(claim)
        if (record is None or record[1] is not claim._instance_handle
                or record[2] is not claim._claim_handle
                or not self._handle_is_live(record[1]) or not self._handle_is_live(record[2])
                or claim.ref != record[0]):
            raise RecoveryAuthorityError("The recovery claim is not the exact issued resource.")
        if record[0] != ref:
            raise RecoveryAuthorityError("The recovery claim belongs to a different candidate revision.")

    def _verify_receipt(
        self, receipt: RecoveryWriteReceipt, *, claim: RecoveryClaim | None = None
    ) -> tuple[RecoveryIdentity, str, int, weakref.ReferenceType[RecoveryClaim] | None]:
        if type(receipt) is not RecoveryWriteReceipt or getattr(receipt, "_authority", None) is not self._authority:
            raise RecoveryAuthorityError("Consume requires an authentic successful store-write receipt.")
        record = self._authority.receipt_record(receipt)
        if (record is None or receipt.identity != record[0] or receipt.revision_id != record[1]
                or receipt.revision != record[2]):
            raise RecoveryAuthorityError("The write receipt is not the exact issued successful commit.")
        issued_source = None if record[3] is None else record[3]()
        field_source = None if receipt._source_claim is None else receipt._source_claim()
        if issued_source is not field_source:
            raise RecoveryAuthorityError("The write receipt source binding is malformed.")
        if claim is not None:
            if issued_source is not claim:
                raise RecoveryAuthorityError("The successful target receipt is not bound to this source claim.")
            if issued_source is None:
                raise RecoveryAuthorityError("The source claim is no longer live.")
            self._verify_claim(issued_source, issued_source.ref)
        return record

    @staticmethod
    def _handle_is_live(handle: LockHandle) -> bool:
        return type(getattr(handle, "active", None)) is bool and handle.active

    def _claim_is_current(self, claim: RecoveryClaim) -> bool:
        record = self._authority.claim_record(claim)
        if record is None or record[0] != claim.ref:
            return False
        entry = self._entry_path(record[0].identity)
        try:
            manifest = self._read_manifest(entry / "manifest.json", entry.name)
        except (OSError, RecoveryStoreError, ValueError, TypeError):
            return False
        return (manifest.identity == record[0].identity and manifest.close_state == "open"
                and manifest.current_revision_id == record[0].expected_current_revision_id)

    def _check_cancel(self, cancellation: CancellationToken | None) -> None:
        if cancellation is not None:
            cancellation.check()

    def _short_error(self, error: BaseException) -> str:
        return str(error).replace("\r", " ").replace("\n", " ")[:500]

    def _assert_contained(self, path: Path) -> None:
        absolute = Path(os.path.abspath(path))
        try:
            relative = absolute.relative_to(self._root)
        except ValueError:
            raise RecoveryStoreError("A recovery filesystem path escaped the injected root.") from None
        current = self._root
        for part in ((),) if not relative.parts else tuple((piece,) for piece in relative.parts):
            if part:
                current = current / part[0]
            try:
                info = current.lstat()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise RecoveryStoreError(f"Could not verify recovery path containment: {error}") from error
            attrs = getattr(info, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if stat.S_ISLNK(info.st_mode) or attrs & reparse:
                raise RecoveryStoreError("A symlink or reparse point is not allowed in recovery storage.")
            try:
                resolved = current.resolve(strict=True)
                resolved.relative_to(self._root)
            except (OSError, ValueError):
                raise RecoveryStoreError("A recovery path resolves outside the injected root.") from None


@dataclass(frozen=True, slots=True)
class _LoadedEnvelope(_Envelope):
    document: SessionDocument


class _QuotaFull(Exception):
    pass


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise RecoveryFormatError(f"Duplicate JSON key {key!r} is not allowed.")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise RecoveryFormatError(f"Non-finite JSON number {value} is not allowed.")


def _preflight_json(text: str, *, max_depth: int, max_nodes: int) -> None:
    """Bound JSON nesting and value count before the standard JSON decoder."""

    length = len(text)
    index = 0
    nodes = 0
    stack: list[tuple[str, str]] = []
    whitespace = " \t\r\n"

    def skip(position: int) -> int:
        while position < length and text[position] in whitespace:
            position += 1
        return position

    def string_end(position: int) -> int:
        position += 1
        while position < length:
            if text[position] == '"':
                return position + 1
            if text[position] == "\\":
                position += 2
            else:
                position += 1
        return length

    def start_value(position: int) -> tuple[int, bool]:
        nonlocal nodes
        if position >= length:
            return position, False
        nodes += 1
        if nodes > max_nodes:
            raise RecoveryFormatError(f"JSON value count exceeds {max_nodes}.")
        char = text[position]
        if char == "{":
            if len(stack) + 1 > max_depth:
                raise RecoveryFormatError(f"JSON nesting exceeds {max_depth}.")
            stack.append(("object", "key_or_end"))
            return position + 1, True
        if char == "[":
            if len(stack) + 1 > max_depth:
                raise RecoveryFormatError(f"JSON nesting exceeds {max_depth}.")
            stack.append(("array", "value_or_end"))
            return position + 1, True
        if char == '"':
            return string_end(position), False
        while position < length and text[position] not in whitespace + ",]}:":
            position += 1
        return position, False

    index = skip(index)
    if index >= length:
        raise RecoveryFormatError("JSON input is empty.")
    index, root_open = start_value(index)
    while stack:
        index = skip(index)
        if index >= length:
            break
        kind, state = stack[-1]
        char = text[index]
        if kind == "object":
            if state == "key_or_end":
                if char == "}":
                    stack.pop()
                    index += 1
                elif char == '"':
                    index = string_end(index)
                    stack[-1] = (kind, "colon")
                else:
                    break
            elif state == "colon":
                if char != ":":
                    break
                stack[-1] = (kind, "value")
                index += 1
            elif state == "value":
                stack[-1] = (kind, "comma_or_end")
                index, _ = start_value(index)
            elif char == ",":
                stack[-1] = (kind, "key_or_end")
                index += 1
            elif char == "}":
                stack.pop()
                index += 1
            else:
                break
        else:
            if state in {"value_or_end", "value"}:
                if state == "value_or_end" and char == "]":
                    stack.pop()
                    index += 1
                else:
                    stack[-1] = (kind, "comma_or_end")
                    index, _ = start_value(index)
            elif char == ",":
                stack[-1] = (kind, "value")
                index += 1
            elif char == "]":
                stack.pop()
                index += 1
            else:
                break
    index = skip(index)
    if not stack and index != length:
        raise RecoveryFormatError("JSON input has trailing data.")
    if root_open and (stack or index != length):
        # Let json.loads produce precise syntax errors after bounded scanning.
        return


def _decode_json(raw: bytes, *, maximum: int, depth: int, nodes: int) -> object:
    if type(raw) is not bytes or len(raw) > maximum:
        raise RecoveryFormatError(f"JSON payload exceeds its {maximum}-byte limit.")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise RecoveryFormatError(f"JSON payload is not valid UTF-8: {error}") from None
    _preflight_json(text, max_depth=depth, max_nodes=nodes)
    try:
        value = json.loads(text, object_pairs_hook=_reject_duplicate_pairs, parse_constant=_reject_constant)
        return _normalize_json_unicode(value)
    except RecoveryFormatError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError, OverflowError) as error:
        raise RecoveryFormatError(f"JSON payload is invalid: {error}") from None


def _normalize_json_unicode(value: object) -> object:
    """Return JSON text with valid surrogate pairs combined and lone halves rejected."""
    if type(value) is str:
        characters: list[str] = []
        index = 0
        while index < len(value):
            codepoint = ord(value[index])
            if 0xD800 <= codepoint <= 0xDBFF:
                if index + 1 >= len(value):
                    raise RecoveryFormatError(
                        "JSON strings must contain only Unicode scalar values."
                    )
                low = ord(value[index + 1])
                if not 0xDC00 <= low <= 0xDFFF:
                    raise RecoveryFormatError(
                        "JSON strings must contain only Unicode scalar values."
                    )
                characters.append(chr(0x10000 + ((codepoint - 0xD800) << 10) + (low - 0xDC00)))
                index += 2
                continue
            if 0xDC00 <= codepoint <= 0xDFFF:
                raise RecoveryFormatError(
                    "JSON strings must contain only Unicode scalar values."
                )
            characters.append(value[index])
            index += 1
        return "".join(characters)
    if type(value) is list:
        return [_normalize_json_unicode(item) for item in value]
    if type(value) is dict:
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise RecoveryFormatError("JSON object keys must be text.")
            normalized_key = _normalize_json_unicode(key)
            if normalized_key in normalized:
                raise RecoveryFormatError("JSON object contains duplicate normalized keys.")
            normalized[normalized_key] = _normalize_json_unicode(item)
        return normalized
    return value


def _decode_envelope(raw: bytes) -> _Envelope:
    value = _decode_json(raw, maximum=MAX_RECOVERY_RECORD_BYTES,
                         depth=MAX_RECOVERY_NESTING_DEPTH, nodes=MAX_RECOVERY_JSON_VALUE_NODES)
    if type(value) is not dict or frozenset(value) != _ENVELOPE_FIELDS:
        raise RecoveryFormatError("Recovery envelope has unknown or missing fields.")
    if type(value["format"]) is not str or value["format"] != RECOVERY_FORMAT:
        raise RecoveryFormatError("Recovery envelope format is unsupported.")
    if type(value["version"]) is not int or value["version"] != RECOVERY_VERSION:
        raise RecoveryFormatError("Recovery envelope version is unsupported.")
    try:
        identity = RecoveryIdentity(value["instance_id"], value["session_id"])
        revision_id = _canonical_uuid(value["revision_id"], "revision_id")
        captured = _timestamp(value["captured_at_utc"])
    except (TypeError, ValueError) as error:
        raise RecoveryFormatError(str(error)) from None
    revision = value["revision"]
    if type(revision) is not int or not 0 <= revision <= (2**63 - 1):
        raise RecoveryFormatError("revision must be an integer from 0 through 2**63-1.")
    origin = value["origin"]
    if type(origin) is not str or origin not in _ORIGINS:
        raise RecoveryFormatError("Recovery origin is unsupported.")
    nested = value["session_document"]
    if type(nested) is not dict or nested.get("session_id") != identity.session_id:
        raise RecoveryFormatError("Nested session_id does not match the recovery identity.")
    title = nested.get("title")
    if title is not None and (type(title) is not str or len(title) > 120):
        raise RecoveryFormatError("Nested session title is not bounded text.")
    return _Envelope(identity, revision, revision_id, captured, origin, nested, title)


def _encode_nested_mapping(mapping: dict[str, object]) -> bytes:
    try:
        encoded = json.dumps(mapping, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (UnicodeError, TypeError, ValueError, OverflowError) as error:
        raise RecoveryFormatError(f"Nested session mapping cannot be encoded: {error}") from None
    if len(encoded) > MAX_SESSION_BYTES:
        raise RecoveryFormatError("Nested session mapping exceeds the Task 09 byte limit.")
    return encoded


def _manifest_mapping(manifest: _Manifest) -> dict[str, object]:
    return {
        "format": INDEX_FORMAT,
        "version": INDEX_VERSION,
        "instance_id": manifest.identity.instance_id,
        "session_id": manifest.identity.session_id,
        "current_revision_id": manifest.current_revision_id,
        "previous_revision_id": manifest.previous_revision_id,
        "close_state": manifest.close_state,
        "close_revision_id": manifest.close_revision_id,
    }


def _encode_manifest(manifest: _Manifest) -> bytes:
    raw = (json.dumps(_manifest_mapping(manifest), ensure_ascii=False, allow_nan=False,
                      indent=2) + "\n").encode("utf-8")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise RecoveryFormatError("Recovery manifest exceeds its byte limit.")
    # The encoder is private and receives only validated frozen fields.
    return raw


def _decode_manifest(raw: bytes) -> _Manifest:
    value = _decode_json(raw, maximum=MAX_MANIFEST_BYTES,
                         depth=MAX_MANIFEST_NESTING_DEPTH, nodes=MAX_MANIFEST_JSON_VALUE_NODES)
    if type(value) is not dict or frozenset(value) != _MANIFEST_FIELDS:
        raise RecoveryFormatError("Recovery manifest has unknown or missing fields.")
    if type(value["format"]) is not str or value["format"] != INDEX_FORMAT:
        raise RecoveryFormatError("Recovery manifest format is unsupported.")
    if type(value["version"]) is not int or value["version"] != INDEX_VERSION:
        raise RecoveryFormatError("Recovery manifest version is unsupported.")
    try:
        identity = RecoveryIdentity(value["instance_id"], value["session_id"])
        current = _canonical_uuid(value["current_revision_id"], "current_revision_id")
        previous = None if value["previous_revision_id"] is None else _canonical_uuid(
            value["previous_revision_id"], "previous_revision_id"
        )
        close_revision = None if value["close_revision_id"] is None else _canonical_uuid(
            value["close_revision_id"], "close_revision_id"
        )
    except (TypeError, ValueError) as error:
        raise RecoveryFormatError(str(error)) from None
    if previous == current:
        raise RecoveryFormatError("Current and previous recovery revisions must be distinct.")
    state = value["close_state"]
    if type(state) is not str or state not in _CLOSE_STATES:
        raise RecoveryFormatError("Recovery close_state is unsupported.")
    if (state == "clean_saved") != (close_revision is not None):
        raise RecoveryFormatError("close_revision_id must be set only for clean_saved manifests.")
    return _Manifest(identity, current, previous, state, close_revision)


_UUID_LOCK_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.lock\Z", re.ASCII)
_HASH_LOCK_RE = re.compile(r"[0-9a-f]{64}\.lock\Z", re.ASCII)


__all__ = [
    "ClaimResult", "ClaimStatus", "LeaseResult", "LeaseStatus", "LockBackend",
    "MAX_MANIFEST_BYTES", "MAX_RECOVERY_ENTRIES", "MAX_RECOVERY_RECORD_BYTES",
    "NativeLockBackend", "RecoveryAuthorityError", "RecoveryBarrierResult",
    "RecoveryBarrierStatus", "RecoveryCandidate", "RecoveryCandidateRef",
    "RecoveryClaim", "RecoveryFormatError", "RecoveryIdentity", "RecoveryListingResult",
    "RecoveryLoadResult", "RecoveryLoadStatus", "RecoverySnapshot", "RecoveryStore",
    "RecoveryStoreError", "RecoveryWriteReceipt", "RecoveryWriteResult",
    "RecoveryWriteStatus", "RecoveryFileOps",
]
