"""Session-scoped document handles owned by the resident COM worker."""

from __future__ import annotations

import math
import ntpath
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Iterator, Optional

from ..hosts.windows import _com_value, _describe_document
from ..hosts.native_trace import native_call
from ..hosts.windows_dimension_identity import same_dimension
from ..hosts.com_errors import DISCONNECTED_COM_HRESULTS, com_hresult
from .entities import EntityRegistry
from .assembly_targets import AssemblyTargetRegistry
from ..hosts.windows_sketch_inspection import (
    SketchFeatureIdConflict,
    _feature_id,
    _same_feature,
)

_HANDLE_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
_HANDLE_LENGTH = 6
_LEASE_TOKEN_LENGTH = 12
DEFAULT_SESSION_ID = "default"


class DocumentNotFound(RuntimeError):
    """The requested short-lived document handle is not registered."""


class NoCurrentDocument(RuntimeError):
    """The selected session has no remembered current document."""


class NoActiveDocument(RuntimeError):
    """SOLIDWORKS has no foreground document for the active selector."""


class DocumentActivationFailed(RuntimeError):
    """SOLIDWORKS could not make a required target document active."""


class DocumentLeaseConflict(RuntimeError):
    """Another client holds the selected document lease."""


class DocumentLeaseNotFound(RuntimeError):
    """A requested document lease does not exist or has expired."""


class SketchNotFound(RuntimeError):
    """A sketch handle is absent from the selected document's live registry."""


class FeatureNotFound(RuntimeError):
    """A feature handle is absent from the selected document's live registry."""


class FeatureIdConflict(RuntimeError):
    """A document-local native feature ID refers to a different live object."""


class DimensionNotFound(RuntimeError):
    """A dimension handle is absent from the selected document's live registry."""


class DimensionBindingConflict(RuntimeError):
    """A live native dimension cannot acquire a different semantic binding."""


class DocumentPathConflict(RuntimeError):
    """A new native filename belongs to another open document."""


@dataclass
class DimensionEntry:
    """Exact native dimension and its registered owning sketch, not a name lookup."""

    sketch_id: str
    dimension: Any
    kind: str
    profile_kind: str
    distance_binding: Any = field(default=None, repr=False)


@dataclass(frozen=True)
class PlateDepthBinding:
    """One edit tied to both registered objects and the original writer."""

    feature_id: str
    sketch_id: str
    session_id: str
    lease_id: str = field(repr=False)
    update_stamp: int


@dataclass(frozen=True)
class LineLengthBinding:
    """Authority for one edit of a generated two-line sketch in its creation session."""

    sketch_id: str
    session_id: str
    lease_id: str = field(repr=False)
    update_stamp: int


@dataclass(frozen=True)
class BlankSheetBinding:
    source: tuple
    session_id: str
    update_stamp: int
    document: Any = field(repr=False)


@dataclass
class DocumentEntry:
    document_id: str
    document: Any
    sketches: Dict[str, Any] = field(default_factory=dict)
    sketch_ids_by_native_id: Dict[int, str] = field(default_factory=dict)
    dimensions: Dict[str, DimensionEntry] = field(default_factory=dict)
    dimensions_by_sketch: Dict[str, Dict[str, DimensionEntry]] = field(
        default_factory=dict
    )
    features: Dict[str, Any] = field(default_factory=dict)
    feature_ids_by_native_id: Dict[int, str] = field(default_factory=dict)
    entities: Optional[EntityRegistry] = None
    assembly_targets: Optional[AssemblyTargetRegistry] = None
    circle_positions: Dict[str, Any] = field(default_factory=dict)
    calibrated_sheet_metal_template: bool = False
    plate_depth_binding: Optional[PlateDepthBinding] = None
    line_length_binding: Optional[LineLengthBinding] = None
    blank_sheet_binding: Optional[BlankSheetBinding] = field(default=None, repr=False)

    subtract_ticket: Optional[Any] = None
    subtract_source: Optional[Any] = None

    linear_pattern_edit_binding: Optional[Any] = None
    linear_pattern_preparation_used: bool = False
    shell_edit_binding: Optional[Any] = None
    circle_count_consumed: bool = False
    circle_count_bindings: Dict[str, Any] = field(default_factory=dict)
    fillet_radius_bindings: Dict[str, Any] = field(default_factory=dict)
    surface_cursors: Dict[str, Any] = field(default_factory=dict, repr=False)
    projected_view_state: Dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class DocumentLease:
    lease_id: str
    document_id: str
    session_id: str
    expires_at: float


def _documents(value: Any) -> Iterable[Any]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        return value
    try:
        return tuple(value)
    except TypeError:
        return (value,)


def _document_key(document: Any) -> tuple[Any, ...]:
    # Matching a registry key needs no dirty flag or update stamp. Native
    # identity is still checked in _register, even for a reused path.
    path = str(_com_value(document, "GetPathName"))
    if path:
        return _description_key({"path": path})
    return _description_key({"path": path, "type": _com_value(document, "GetType"),
                             "title": _com_value(document, "GetTitle")})


def _description_key(description: Dict[str, Any]) -> tuple[Any, ...]:
    path = str(description["path"])
    if path:
        return ("path", ntpath.normcase(ntpath.normpath(path)))
    return (
        "unsaved",
        int(description["type"]),
        str(description["title"]).casefold(),
    )


class DocumentRegistry:
    """Map short-lived IDs to documents and remember a current ID per session."""

    def __init__(
        self, app: Any, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.app = app
        self._clock = clock
        self.variable_preview: Optional[Any] = None
        self.experiment: Optional[Any] = None
        self.experiment_owner = None
        self.experiment_restore_failed = False
        self.subtract_owner: Optional[Any] = None
        self.view_generation: Optional[Dict[str, Any]] = None
        self.pose_generation: Optional[Dict[str, Any]] = None
        self._entries: Dict[str, DocumentEntry] = {}
        self._ids_by_key: Dict[tuple[Any, ...], str] = {}
        self._current_by_session: Dict[str, str] = {}
        self._leases_by_id: Dict[str, DocumentLease] = {}
        self._lease_id_by_document: Dict[str, str] = {}
        # Keep retired tokens until worker replacement. A closed/deleted
        # feature's short handle must not become valid for a later object.
        self._issued_feature_ids: set[str] = set()
        self._issued_sketch_ids: set[str] = set()
        self._issued_dimension_ids: set[str] = set()
        self._issued_entity_ids: set[str] = set()
        self._issued_assembly_target_ids: set[str] = set()

    def _new_id(self) -> str:
        while True:
            suffix = "".join(
                secrets.choice(_HANDLE_ALPHABET) for _ in range(_HANDLE_LENGTH)
            )
            document_id = f"d-{suffix}"
            if document_id not in self._entries:
                return document_id

    def _new_lease_id(self) -> str:
        while True:
            suffix = "".join(
                secrets.choice(_HANDLE_ALPHABET) for _ in range(_LEASE_TOKEN_LENGTH)
            )
            lease_id = f"l-{suffix}"
            if lease_id not in self._leases_by_id:
                return lease_id

    def _purge_expired_leases(self) -> None:
        now = self._clock()
        for lease_id, lease in tuple(self._leases_by_id.items()):
            if lease.expires_at <= now:
                self._forget_lease(lease_id)

    def _forget_lease(self, lease_id: str) -> None:
        if self.experiment is not None and self.experiment.lease_id == lease_id:
            self.experiment = None
        lease = self._leases_by_id.pop(lease_id, None)
        if lease is None:
            return
        if self._lease_id_by_document.get(lease.document_id) == lease_id:
            del self._lease_id_by_document[lease.document_id]

    def _describe_lease(self, lease: DocumentLease) -> Dict[str, Any]:
        return {
            "lease_id": lease.lease_id,
            "document_id": lease.document_id,
            "session_id": lease.session_id,
            "expires_in_seconds": max(0.0, lease.expires_at - self._clock()),
        }

    def acquire_lease(
        self, entry: DocumentEntry, *, session_id: str, ttl_seconds: float
    ) -> Dict[str, Any]:
        if not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("lease ttl_seconds must be positive and finite")
        self._purge_expired_leases()
        existing_id = self._lease_id_by_document.get(entry.document_id)
        if existing_id is not None:
            existing = self._leases_by_id[existing_id]
            if existing.session_id != session_id:
                raise DocumentLeaseConflict(
                    f"document '{entry.document_id}' is leased by session "
                    f"'{existing.session_id}'"
                )
            existing.expires_at = self._clock() + ttl_seconds
            return self._describe_lease(existing)

        lease = DocumentLease(
            lease_id=self._new_lease_id(),
            document_id=entry.document_id,
            session_id=session_id,
            expires_at=self._clock() + ttl_seconds,
        )
        self._leases_by_id[lease.lease_id] = lease
        self._lease_id_by_document[entry.document_id] = lease.lease_id
        return self._describe_lease(lease)

    def renew_lease(
        self, lease_id: str, *, session_id: str, ttl_seconds: float
    ) -> Dict[str, Any]:
        if not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("lease ttl_seconds must be positive and finite")
        self._purge_expired_leases()
        lease = self._leases_by_id.get(lease_id)
        if lease is None:
            raise DocumentLeaseNotFound(
                f"lease '{lease_id}' does not exist or has expired"
            )
        if lease.session_id != session_id:
            raise DocumentLeaseConflict(
                f"lease '{lease_id}' belongs to session '{lease.session_id}'"
            )
        lease.expires_at = self._clock() + ttl_seconds
        return self._describe_lease(lease)

    def release_lease(self, lease_id: str, *, session_id: str) -> Dict[str, Any]:
        self._purge_expired_leases()
        lease = self._leases_by_id.get(lease_id)
        if lease is None:
            raise DocumentLeaseNotFound(
                f"lease '{lease_id}' does not exist or has expired"
            )
        if lease.session_id != session_id:
            raise DocumentLeaseConflict(
                f"lease '{lease_id}' belongs to session '{lease.session_id}'"
            )
        result = self._describe_lease(lease)
        self._forget_lease(lease_id)
        return result

    def active_lease(self, entry: DocumentEntry) -> Optional[Dict[str, Any]]:
        self._purge_expired_leases()
        lease_id = self._lease_id_by_document.get(entry.document_id)
        if lease_id is None:
            return None
        return self._describe_lease(self._leases_by_id[lease_id])

    def require_lease(
        self,
        entry: DocumentEntry,
        *,
        session_id: str,
        lease_id: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        active = self.active_lease(entry)
        if active is None:
            if lease_id is not None:
                raise DocumentLeaseNotFound(
                    f"lease '{lease_id}' does not exist or has expired"
                )
            return None
        if lease_id is None:
            raise DocumentLeaseConflict(
                f"document '{entry.document_id}' requires its active lease"
            )
        if active["lease_id"] != lease_id:
            raise DocumentLeaseConflict(
                f"lease '{lease_id}' does not own document '{entry.document_id}'"
            )
        if active["session_id"] != session_id:
            raise DocumentLeaseConflict(
                f"lease '{lease_id}' belongs to session '{active['session_id']}'"
            )
        return active

    def _same_document(self, old: Any, new: Any) -> bool:
        """A path can be reused after closing. A live object can also be renamed."""
        if old is new:
            return True
        try:
            compare = self.app.IsSame
        except AttributeError:
            return False
        try:
            forward, reverse = compare(old, new), compare(new, old)
        except Exception as exc:
            if com_hresult(exc) not in DISCONNECTED_COM_HRESULTS:
                raise
            # Only a known disconnected proxy is safe to expire here.
            return False
        if (type(forward) is not int or type(reverse) is not int
                or forward not in (0, 1) or reverse != forward):
            raise DocumentPathConflict("cannot establish native document identity")
        return forward == 1

    def _refresh_names(self, known_keys: Optional[Dict[int, tuple[Any, ...]]] = None) -> None:
        # Only needed on a name miss, at most once per ordinary inventory. Read
        # each *registered* object, avoiding pairwise cross-document IsSame calls.
        for old_key, doc_id in tuple(self._ids_by_key.items()):
            entry = self._entries[doc_id]
            try:
                live_key = (known_keys or {}).get(id(entry.document)) or _document_key(entry.document)
            except Exception as exc:
                if com_hresult(exc) not in DISCONNECTED_COM_HRESULTS:
                    raise
                continue
            if live_key != old_key:
                self._rekey(entry, live_key)

    def register(self, document: Any) -> DocumentEntry:
        key = _document_key(document)
        if key not in self._ids_by_key:
            self._refresh_names({id(document): key})
        return self._register(document, key)

    def _register(self, document: Any, key: tuple[Any, ...]) -> DocumentEntry:
        existing_id = self._ids_by_key.get(key)
        if existing_id is not None:
            entry = self._entries[existing_id]
            if self._same_document(entry.document, document):
                entry.document = document
                return entry
            # The original filename may already have been reopened after a UI
            # Save As. Keep its still-live owner registered under the new key.
            self._refresh_names()
            if self._ids_by_key.get(key) == existing_id:
                self.forget(existing_id)
            elif key in self._ids_by_key:
                raise DocumentPathConflict("document changed identity during registration")
        # If the registry's prior proxy exposed a stale pathname, never
        # grant a second ID to the live object protected by its lease.
        self._purge_expired_leases()
        for doc_id in self._lease_id_by_document:
            if self._same_document(self._entries[doc_id].document, document):
                raise DocumentPathConflict("leased document has inconsistent native names")
        entry = DocumentEntry(self._new_id(), document)
        entry.entities = EntityRegistry(
            self.app, entry.document_id, issued_ids=self._issued_entity_ids
        )
        entry.assembly_targets = AssemblyTargetRegistry(
            self.app, document, entry.document_id, issued_ids=self._issued_assembly_target_ids
        )
        self._entries[entry.document_id] = entry
        self._ids_by_key[key] = entry.document_id
        return entry

    def require_new_path(self, entry: DocumentEntry, path: str) -> None:
        key = ("path", ntpath.normcase(ntpath.normpath(path)))
        existing_id = self._ids_by_key.get(key)
        if existing_id is not None and existing_id != entry.document_id:
            raise DocumentPathConflict(
                "save-as destination belongs to another open document"
            )

    def refresh_key(self, entry: DocumentEntry) -> None:
        """Keep the ID, session, lease and sketch handles when native naming changes."""
        if self._entries.get(entry.document_id) is not entry:
            raise DocumentNotFound(
                f"document '{entry.document_id}' is no longer registered"
            )
        self._rekey(entry, _document_key(entry.document))

    def _rekey(self, entry: DocumentEntry, key: tuple[Any, ...]) -> None:
        if self._ids_by_key.get(key) not in (None, entry.document_id):
            raise DocumentPathConflict("another open document already has this name")
        for old_key, document_id in tuple(self._ids_by_key.items()):
            if document_id == entry.document_id:
                if old_key != key:
                    entry.surface_cursors.clear()
                del self._ids_by_key[old_key]
        self._ids_by_key[key] = entry.document_id

    def register_feature(self, entry: DocumentEntry, feature: Any) -> str:
        """Register an exact feature; native IDs index, never replace identity.

        This grants no edit permission or persistent-reference guarantee.
        Callers must establish document membership and supported semantics
        before publishing a handle or operating on the resolved object.
        """
        if self._entries.get(entry.document_id) is not entry:
            raise DocumentNotFound(
                f"document '{entry.document_id}' is no longer registered"
            )
        native_id = _feature_id(feature)
        feature_id = entry.feature_ids_by_native_id.get(native_id)
        expired_id = None
        if feature_id is not None:
            try:
                status = self.app.IsSame(entry.features[feature_id], feature)
                if (
                    isinstance(status, bool)
                    or not isinstance(status, int)
                    or status not in (0, 1)
                ):
                    raise RuntimeError(
                        "SOLIDWORKS could not compare native feature identity"
                    )
                same = status == 1
            except Exception as exc:
                if com_hresult(exc) not in DISCONNECTED_COM_HRESULTS:
                    raise
                expired_id = feature_id
            else:
                if not same:
                    raise FeatureIdConflict(
                        "a registered native feature ID refers to a different object"
                    )
                entry.features[feature_id] = feature
                return feature_id
        while True:
            token = "f-" + "".join(
                secrets.choice(_HANDLE_ALPHABET) for _ in range(_HANDLE_LENGTH)
            )
            if token not in self._issued_feature_ids:
                break
        # Delay all cleanup until native validation and token allocation finish.
        if expired_id is not None:
            del entry.features[expired_id]
        entry.features[token] = feature
        entry.feature_ids_by_native_id[native_id] = token
        self._issued_feature_ids.add(token)
        return token

    def resolve_feature(self, entry: DocumentEntry, feature_id: str) -> Any:
        if (
            self._entries.get(entry.document_id) is not entry
            or feature_id not in entry.features
        ):
            raise FeatureNotFound(
                f"feature '{feature_id}' is not registered in document '{entry.document_id}'"
            )
        return entry.features[feature_id]

    def register_sketch(self, entry: DocumentEntry, feature: Any) -> str:
        if self._entries.get(entry.document_id) is not entry:
            raise DocumentNotFound(
                f"document '{entry.document_id}' is no longer registered"
            )
        # Read the incoming native ID before changing any registry state. GetID
        # is document-local, stable and never a substitute for the exact-object
        # comparison required when an already indexed ID appears again.
        native_id = _feature_id(feature)
        sketch_id = entry.sketch_ids_by_native_id.get(native_id)
        expired_id = None
        if sketch_id is not None:
            registered = entry.sketches[sketch_id]
            try:
                same = _same_feature(self.app, registered, feature)
            except Exception as exc:
                if com_hresult(exc) not in DISCONNECTED_COM_HRESULTS:
                    raise
                expired_id = sketch_id
            else:
                if not same:
                    raise SketchFeatureIdConflict(
                        "a registered native sketch ID refers to a different object"
                    )
                entry.sketches[sketch_id] = feature
                return sketch_id
        while True:
            token = "s-" + "".join(
                secrets.choice(_HANDLE_ALPHABET) for _ in range(_HANDLE_LENGTH)
            )
            if token not in self._issued_sketch_ids:
                if expired_id is not None:
                    entry.circle_positions.pop(expired_id, None)
                    if entry.line_length_binding and entry.line_length_binding.sketch_id == expired_id:
                        entry.line_length_binding = None
                    del entry.sketches[expired_id]
                    del entry.sketch_ids_by_native_id[native_id]
                    for dimension_id in entry.dimensions_by_sketch.pop(expired_id, {}):
                        del entry.dimensions[dimension_id]
                self._issued_sketch_ids.add(token)
                entry.sketches[token] = feature
                entry.sketch_ids_by_native_id[native_id] = token
                return token

    def resolve_sketch(self, entry: DocumentEntry, sketch_id: str) -> Any:
        if (
            self._entries.get(entry.document_id) is not entry
            or sketch_id not in entry.sketches
        ):
            raise SketchNotFound(
                f"sketch '{sketch_id}' is not registered in document '{entry.document_id}'"
            )
        return entry.sketches[sketch_id]

    def register_dimension(
        self,
        entry: DocumentEntry,
        sketch_id: str,
        dimension: Any,
        *,
        kind: str = "diameter",
        profile_kind: str = "circle",
    ) -> str:
        """Keep partial creations observable and reuse exact native owner-local IDs.

        Dimensions have no native ID used here, so comparisons are bounded to
        the registered owning sketch, not all dimensions in the document. This
        is per-owner indexing, not a constant-time identity lookup for arbitrary
        dimensions. Names and Python wrapper identity never select a handle.
        The defaults describe the original diameter-only caller, not native
        type inference. Linear callers must supply both explicit role fields.
        """
        self.resolve_sketch(entry, sketch_id)
        if dimension is None:
            raise ValueError("cannot register an absent native dimension")
        if (kind, profile_kind) not in (
            ("diameter", "circle"),
            ("width", "rectangle"),
            ("height", "rectangle"),
            ("horizontal-distance", "center-pair"), ("vertical-distance", "center-pair"),
        ):
            raise ValueError("unsupported dimension/profile binding")
        owned = entry.dimensions_by_sketch.get(sketch_id, {})
        expired_ids = []
        matched_id = None
        for dimension_id, registered in owned.items():
            try:
                same = same_dimension(self.app, registered.dimension, dimension)
            except Exception as exc:
                if com_hresult(exc) not in DISCONNECTED_COM_HRESULTS:
                    raise
                expired_ids.append(dimension_id)
            else:
                if same:
                    if (registered.kind, registered.profile_kind) != (
                        kind,
                        profile_kind,
                    ):
                        raise DimensionBindingConflict(
                            "the same native dimension already has a different "
                            "dimension/profile binding"
                        )
                    matched_id = dimension_id
                    break

        # Defer cleanup until every required comparison and token allocation
        # succeeds. A later busy/unknown COM error must leave all handles intact.
        if matched_id is None:
            while True:
                token = "m-" + "".join(
                    secrets.choice(_HANDLE_ALPHABET) for _ in range(_HANDLE_LENGTH)
                )
                if token not in self._issued_dimension_ids:
                    break
        for dimension_id in expired_ids:
            del entry.dimensions[dimension_id]
            del owned[dimension_id]
        if matched_id is not None:
            owned[matched_id].dimension = dimension
            return matched_id

        registered = DimensionEntry(sketch_id, dimension, kind, profile_kind)
        self._issued_dimension_ids.add(token)
        entry.dimensions[token] = registered
        entry.dimensions_by_sketch.setdefault(sketch_id, {})[token] = registered
        return token

    def resolve_dimension(
        self, entry: DocumentEntry, dimension_id: str
    ) -> DimensionEntry:
        if (
            self._entries.get(entry.document_id) is not entry
            or dimension_id not in entry.dimensions
        ):
            raise DimensionNotFound(
                f"dimension '{dimension_id}' is not registered in document "
                f"'{entry.document_id}'"
            )
        registered = entry.dimensions[dimension_id]
        self.resolve_sketch(entry, registered.sketch_id)
        return registered

    def sync(self) -> None:
        self._sync()

    def _sync(self, snapshots=None) -> None:
        open_documents = list(_documents(_com_value(self.app, "GetDocuments")))
        observed = []
        open_keys = set()
        for document in open_documents:
            description = _describe_document(document) if snapshots is not None else None
            key = _description_key(description) if description is not None else _document_key(document)
            if key in open_keys:
                raise DocumentPathConflict("open documents have an ambiguous path or title")
            open_keys.add(key)
            observed.append((document, key, description))
        # A partial inventory must not invalidate an unrelated live lease.
        if self._lease_id_by_document and self._ids_by_key.keys() - open_keys:
            counter = getattr(self.app, "GetDocumentCount", None)
            if counter is not None:
                count = counter() if callable(counter) else counter
                if type(count) is not int or count != len(open_documents):
                    raise DocumentPathConflict("incomplete document inventory")
        if open_keys - self._ids_by_key.keys():
            self._refresh_names({id(doc): key for doc, key, _ in observed})
        for document, key, description in observed:
            entry = self._register(document, key)
            if snapshots is not None:
                snapshots[entry.document_id] = description

        closed_ids = {
            document_id
            for key, document_id in self._ids_by_key.items()
            if key not in open_keys
        }
        for document_id in closed_ids:
            self.forget(document_id)

    def revoke_circle_position(self, document_id: str, sketch_id: str) -> None:
        """Discard edit authority without querying a possibly disconnected host."""
        entry = self._entries.get(document_id)
        if entry is not None:
            entry.circle_positions.pop(sketch_id, None)

    def forget_closed(self, document_id: str) -> None:
        """CloseDoc can also unload hidden parts referenced by the closed assembly."""
        self.forget(document_id)
        if not self._entries:
            return
        # Read names only from the fresh inventory. Proxies for unloaded
        # dependencies may already fail even on GetPathName. Do not expire
        # other leases unless every survivor is unambiguously accounted for.
        try:
            count = _com_value(self.app, "GetDocumentCount")
            if type(count) is not int or not 0 <= count < len(self._entries):
                return
            docs = _com_value(self.app, "GetDocuments")
            if docs is None and count == 0:
                docs = ()
            if not isinstance(docs, (tuple, list)) or len(docs) != count:
                return
            survivors = {}
            for doc in docs:
                doc_id = self._ids_by_key.get(_document_key(doc))
                if doc_id is None or doc_id in survivors:
                    return
                if not self._same_document(self._entries[doc_id].document, doc):
                    return
                survivors[doc_id] = doc
            active = _com_value(self.app, "ActiveDoc")
            if survivors:
                if active is None:
                    return
                active_id = self._ids_by_key.get(_document_key(active))
                if active_id not in survivors or not self._same_document(survivors[active_id], active):
                    return
            elif active is not None:
                return
            confirmed = _com_value(self.app, "GetDocumentCount")
            if type(confirmed) is not int or confirmed != count:
                return
        except Exception:
            return
        for key in self._entries.keys() - survivors.keys():
            self.forget(key)

    def forget(self, document_id: str) -> None:
        if self.experiment is not None and self.experiment.document_id == document_id:
            self.experiment = None
        entry = self._entries.pop(document_id, None)
        if entry is None:
            return
        if entry.entities is not None:
            entry.entities.close()
        if entry.assembly_targets is not None:
            entry.assembly_targets.close()
        entry.surface_cursors.clear()
        entry.features.clear()
        entry.feature_ids_by_native_id.clear()
        entry.circle_positions.clear()
        entry.plate_depth_binding = None
        entry.linear_pattern_edit_binding = None
        entry.sketches.clear()
        entry.sketch_ids_by_native_id.clear()
        entry.dimensions.clear()
        entry.dimensions_by_sketch.clear()
        lease_id = self._lease_id_by_document.get(document_id)
        if lease_id is not None:
            self._forget_lease(lease_id)
        for key, registered_id in tuple(self._ids_by_key.items()):
            if registered_id == document_id:
                del self._ids_by_key[key]
        for session_id, current_id in tuple(self._current_by_session.items()):
            if current_id == document_id:
                del self._current_by_session[session_id]

    def resolve(
        self, selector: Optional[str], *, session_id: str = DEFAULT_SESSION_ID
    ) -> DocumentEntry:
        if selector == "active":
            document = _com_value(self.app, "ActiveDoc")
            if document is None:
                raise NoActiveDocument("SOLIDWORKS has no active document")
            return self.register(document)

        self.sync()
        document_id = selector
        if document_id is None:
            document_id = self._current_by_session.get(session_id)
            if document_id is None:
                raise NoCurrentDocument(
                    f"session '{session_id}' has no current document; open, create, "
                    "or select one with 'swcli document use DOCUMENT_ID'"
                )
        entry = self._entries.get(document_id)
        if entry is None:
            raise DocumentNotFound(
                f"document '{document_id}' is not open in this worker session"
            )
        return entry

    def use(self, document_id: str, *, session_id: str) -> DocumentEntry:
        if document_id in {"active", "current"}:
            raise DocumentNotFound("document use requires an exact d-... document ID")
        entry = self.resolve(document_id, session_id=session_id)
        self._current_by_session[session_id] = entry.document_id
        return entry

    def set_current(self, entry: DocumentEntry, *, session_id: str) -> None:
        self._current_by_session[session_id] = entry.document_id

    def update_stamp(self, entry: DocumentEntry) -> Optional[int]:
        """Read a fresh concurrency token without collecting unrelated document metadata."""
        try:
            return int(_com_value(entry.document, "GetUpdateStamp"))
        except Exception:
            return None

    def describe(
        self, entry: DocumentEntry, *, session_id: str = DEFAULT_SESSION_ID,
        stamp_only: bool = False,
    ) -> Dict[str, Any]:
        if stamp_only:
            return {"update_stamp": self.update_stamp(entry)}
        description = _describe_document(entry.document)
        active = _com_value(self.app, "ActiveDoc")
        active_key = _document_key(active) if active is not None else None
        return self._describe_snapshot(entry, description, active_key, session_id)

    def _describe_snapshot(self, entry, description, active_key, session_id):
        return dict(description, document_id=entry.document_id,
                    current=self._current_by_session.get(session_id) == entry.document_id,
                    active=active_key == _description_key(description))

    def is_active(self, entry: DocumentEntry) -> bool:
        active = _com_value(self.app, "ActiveDoc")
        return active is not None and _document_key(active) == _document_key(
            entry.document
        )

    @contextmanager
    def temporarily_activate(
        self, entry: DocumentEntry
    ) -> Iterator[list[Dict[str, str]]]:
        """Activate a target without rebuilding, then restore the prior document."""

        warnings: list[Dict[str, str]] = []
        previous = _com_value(self.app, "ActiveDoc")
        if previous is not None and self._same_document(previous, entry.document):
            yield warnings
            return

        import pythoncom
        import win32com.client

        errors = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        title = str(_com_value(entry.document, "GetTitle"))
        activated = native_call(
            "document-activate", "SldWorks.ActivateDoc3",
            lambda: self.app.ActivateDoc3(title, False, 1, errors),
        )
        active = _com_value(self.app, "ActiveDoc")
        if (activated is None or active is None
                or not self._same_document(activated, entry.document)
                or not self._same_document(active, entry.document)):
            raise DocumentActivationFailed(
                f"SOLIDWORKS could not activate document '{entry.document_id}' "
                f"(ActivateDoc3 status {int(errors.value)})"
            )
        try:
            yield warnings
        finally:
            if previous is not None:
                try:
                    restore_errors = win32com.client.VARIANT(
                        pythoncom.VT_BYREF | pythoncom.VT_I4, 0
                    )
                    self._restore_foreground(previous, entry.document, restore_errors)
                except Exception as exc:
                    # Do not discard a completed native mutation or its handles
                    # merely because restoring the user's foreground failed.
                    warnings.append(
                        {
                            "code": "document-foreground-restore-failed",
                            "message": str(exc),
                        }
                    )

    def _restore_foreground(self, previous: Any, target: Any, errors: Any) -> None:
        # Reading the title can itself dispatch a COM message. Recheck the
        # actual foreground after it, before asking SOLIDWORKS to switch.
        title = str(_com_value(previous, "GetTitle"))
        current = _com_value(self.app, "ActiveDoc")
        if current is not None and self._same_document(current, previous):
            return
        if current is None or not self._same_document(current, target):
            raise DocumentActivationFailed(
                "foreground changed during the operation; left untouched"
            )
        restored = native_call(
            "document-restore", "SldWorks.ActivateDoc3",
            lambda: self.app.ActivateDoc3(title, False, 1, errors),
        )
        active = _com_value(self.app, "ActiveDoc")
        if (restored is None or active is None
                or not self._same_document(restored, previous)
                or not self._same_document(active, previous)):
            raise DocumentActivationFailed(
                "SOLIDWORKS did not restore the previous foreground "
                f"document (ActivateDoc3 status {int(errors.value)})"
            )

    def list(self, *, session_id: str) -> Dict[str, Any]:
        # One enumeration per list. Never reuse a snapshot across requests or writes.
        snapshots = {}
        self._sync(snapshots)
        active = _com_value(self.app, "ActiveDoc") if self._entries else None
        active_key = _document_key(active) if active is not None else None
        items = [
            self._describe_snapshot(entry, snapshots[entry.document_id], active_key, session_id)
            for entry in self._entries.values()
        ]
        items.sort(
            key=lambda item: (
                str(item["path"]).casefold(),
                item["document_id"],
            )
        )
        return {
            "ok": True,
            "action": "document.list",
            "session_id": session_id,
            "current_document_id": self._current_by_session.get(session_id),
            "documents": items,
            "count": len(items),
        }
