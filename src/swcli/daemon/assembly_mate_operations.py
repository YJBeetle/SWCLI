"""Active assembly mate dispatch, before generic document activation."""
import hashlib

from ..assembly_mate_contracts import (
    CONFIGURATIONS, CONFIGURATION_SCOPE, CREATE, CREATE_SCOPE, DELETE, EDIT, EDIT_SCOPE, OPERATION, SCOPE,
    SUPPRESS, SUPPRESSION_SCOPE, SUPPRESSION_TARGETS, TARGETS,
)
from ..assembly_target_contracts import canonical
from ..hosts import windows_assembly_mate_create as creation
from ..hosts import windows_assembly_mates as native
from ..hosts import windows_concentric_reference as concentric
from ..hosts import windows_assembly_mate_mutation as changes
from ..hosts import windows_assembly_distance_edit as distance_changes
from .. import assembly_distance_edit_contracts as distance_contract, assembly_mechanism
from ..hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from ..hosts.windows_document_preferences_guard import require_native_windows


def prepare_request(app, parameters, *, documents, session_id, document_id, expected_update_stamp, lease_id,
                    operation=OPERATION):
    from ..operation_schemas import validate_operation_request
    from .operations import DocumentUpdateConflict, DocumentUpdateStampUnavailable

    validate_operation_request(operation, parameters, document_id=document_id,
                               expected_update_stamp=expected_update_stamp, lease_id=lease_id)
    if documents is None:
        raise RuntimeError("document registry is unavailable")
    entry = documents.resolve(document_id, session_id=session_id)
    identity = entry.assembly_targets
    identity.live()
    documents.require_lease(entry, session_id=session_id, lease_id=lease_id)
    native.require_active_assembly(app, entry.document, stage=native.STAGE)
    native.require(native.same(app, entry.document, identity.document), "registered assembly identity changed",
                   "AssemblyMateStale")
    try:
        require_native_windows()
    except ValueError as error:
        raise AssemblyTargetObservationError(
            "assembly mates require a proven native Windows host", "UnsupportedAssemblyMateScope") from error
    stamp = native.read(entry.document, "GetUpdateStamp")
    if type(stamp) is not int or stamp < 0:
        raise DocumentUpdateStampUnavailable("assembly update stamp is not a native integer")
    if stamp != expected_update_stamp:
        raise DocumentUpdateConflict("assembly update stamp differs from expected_update_stamp")
    return entry


def new_mutation(operation=CREATE):
    returned = "creation_returned" if operation == CREATE else "native_succeeded"
    return dict(attempted=False, may_have_changed=False, **{returned: False})


def run_write(context, values):
    from ..result_schemas import validate_operation_result
    from .operations import _with_document

    operation, app = context.operation, context.app
    documents, session, lease = context.documents, context.session_id, context.lease_id
    receipt = dict(ok=False, action=operation, mutation=new_mutation(operation))
    if operation in (EDIT, DELETE):
        receipt["cleanup_errors"] = []
    try:
        entry = prepare_request(app, values, documents=documents, session_id=session,
                                document_id=context.document_id, expected_update_stamp=context.expected_update_stamp,
                                lease_id=lease, operation=operation)
        document = entry.document
        registry = entry.assembly_targets

        def require_lease():
            native.require(documents.require_lease(entry, session_id=session, lease_id=lease) is not None,
                           "a live exclusive mate write lease is required", "DocumentLeaseNotFound")

        def inspect(stamp=None):
            return native.observe(app, document, document_id=entry.document_id, writable=True,
                                  allow_modified=stamp is not None,
                                  reversed_postflight=(operation == CREATE and stamp is not None
                                                       and receipt["mutation"]["creation_returned"]
                                                       and values.get("alignment") == "anti-aligned"),
                                  expected_update_stamp=context.expected_update_stamp if stamp is None else stamp)

        def snapshot_id(inventory):
            binding = [session, entry.document_id, lease, registry.mate_mutation_generation,
                       creation.census_value(inventory), inventory.mates]
            return "mc-" + hashlib.sha256(canonical(binding).encode()).hexdigest()

        inventory = inspect()
        snapshot = snapshot_id(inventory)
        if operation == TARGETS:
            result = dict(ok=True, action=operation, scope=CREATE_SCOPE, snapshot_id=snapshot,
                          census=creation.census_value(inventory), mates=inventory.mates)
        else:
            native.require(values["snapshot_id"] == snapshot, "mate target snapshot changed", "AssemblyMateStale")

            def inspect_again(stamp=None):
                current = inspect(stamp)
                if stamp is None:
                    native.require(snapshot_id(current) == snapshot, "mate target snapshot changed during staging",
                                   "AssemblyMateStale")
                return current

            def commit():
                require_lease()
                registry.consume_mate_mutation_snapshot()

            args = dict(inspect_again=inspect_again, commit=commit, mutation=receipt["mutation"],
                        verify_lease=require_lease)
            if operation == CREATE:
                inventory, mate = creation.create(app, document, inventory, kind=values["kind"],
                    indices=(values["fixed_face_index"], values["floating_face_index"]),
                    alignment=values.get("alignment", "aligned"),
                    distance_mm=values.get("distance_mm"), angle_deg=values.get("angle_deg"),
                    reference_index=values.get("reference_face_index"), **args)
                result = dict(receipt, ok=True, scope=CREATE_SCOPE, mate=mate,
                              update_stamp=inventory.assembly["update_stamp"])
                if values.get("alignment") == "anti-aligned":
                    result["concentric_reference"] = concentric.verify(app, document, inventory)
            else:
                mate_id = values["mate_id"]
                rows = [row for row in inventory.mates if row["mate_id"] == mate_id]
                native.require(len(rows) == 1, "mate ID does not uniquely identify this writable snapshot",
                               "AssemblyMateNotFound")
                previous, = rows
                if operation == EDIT and "distance_mm" in values:
                    inventory, mate, proof, drive = distance_changes.edit(app, document, inventory, mate_id=mate_id,
                        distance_mm=values["distance_mm"],
                        expected_distance_mm=values.get("expected_distance_mm"), snapshot_id=snapshot,
                        guide_mate_id=values.get("guide_mate_id"), **args)
                    change = {"mate": mate, "distance_edit": proof}
                    if drive:
                        change["drive"] = drive
                elif operation == EDIT:
                    inventory, mate = changes.edit(app, document, inventory, mate_id=mate_id,
                        indices=(values["fixed_face_index"], values["floating_face_index"]), **args)
                    change = {"mate": mate}
                else:
                    inventory, _ = changes.delete(app, document, inventory, mate_id=mate_id,
                                                  cleanup_errors=receipt["cleanup_errors"], **args)
                    change = {"deleted": True}
                scope = distance_contract.SCOPE if "distance_edit" in change else EDIT_SCOPE
                if "drive" in change:
                    scope = assembly_mechanism.SCOPE
                result = dict(receipt, ok=True, scope=scope, previous_mate=previous,
                              update_stamp=inventory.assembly["update_stamp"], **change)
        result = _with_document(result, documents, entry, session_id=session)
        validate_operation_result(operation, result)
        inventory.verify_context()
        require_lease()
        return result
    except Exception as error:
        if operation == TARGETS:
            raise
        return dict(receipt, error=dict(type=getattr(error, "code", type(error).__name__), message=str(error)))


def run(context, values):
    from ..result_schemas import validate_operation_result
    from .operations import _with_document

    entry = prepare_request(context.app, values, documents=context.documents,
                            session_id=context.session_id, document_id=context.document_id,
                            expected_update_stamp=context.expected_update_stamp, lease_id=context.lease_id,
                            operation=context.operation)
    args = dict(document_id=entry.document_id, expected_update_stamp=context.expected_update_stamp)
    fields = {}
    scope = SCOPE
    if context.operation == CONFIGURATIONS:
        inventory, configurations = native.observe_configurations(context.app, entry.document, **args)
        fields["configurations"] = configurations
        scope = CONFIGURATION_SCOPE
    else:
        inventory = native.observe(context.app, entry.document, **args)
        if "concentric_reference" in values:
            fields["concentric_reference"] = concentric.verify(
                context.app, entry.document, inventory, values["concentric_reference"])
    result = _with_document(
        dict(ok=True, action=context.operation, scope=scope, configuration=inventory.assembly["configuration"],
             update_stamp=inventory.assembly["update_stamp"], mates=inventory.mates,
             read_gate=dict(identity="assembly-mate-group", component_relationships_verified=True,
                            write_authorized=False, assembly=inventory.assembly, sources=inventory.sources), **fields),
        context.documents, entry, session_id=context.session_id,
    )
    validate_operation_result(context.operation, result)
    inventory.verify_context()
    context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
    return result



def run_suppression(context, values):
    from ..result_schemas import validate_operation_result
    from .operations import _with_document

    operation, app, documents = context.operation, context.app, context.documents
    session, lease = context.session_id, context.lease_id
    receipt = dict(ok=False, action=operation, mutation=new_mutation(operation), cleanup_errors=[])
    try:
        entry = prepare_request(app, values, documents=documents, session_id=session,
                                document_id=context.document_id, expected_update_stamp=context.expected_update_stamp,
                                lease_id=lease, operation=operation)
        registry, document = entry.assembly_targets, entry.document

        def require_lease():
            native.require(documents.require_lease(entry, session_id=session, lease_id=lease) is not None,
                           "a live exclusive mate write lease is required", "DocumentLeaseNotFound")

        def inspect(stamp, modified=False):
            return native.observe_configurations(app, document, document_id=entry.document_id,
                                                 expected_update_stamp=stamp, writable=True, allow_modified=modified)

        def snapshot(inventory, rows):
            binding = [SUPPRESSION_SCOPE, session, entry.document_id, lease, registry.mate_mutation_generation,
                       creation.census_value(inventory), inventory.mates, rows]
            return "mc-" + hashlib.sha256(canonical(binding).encode()).hexdigest()

        stamp = context.expected_update_stamp
        inventory, rows = inspect(stamp)
        before = snapshot(inventory, rows)
        fields = {"snapshot_id": before}
        if operation == SUPPRESS:
            original = inventory.assembly["configuration"]
            native.require(values["snapshot_id"] == before, "mate suppression snapshot changed", "AssemblyMateStale")
            native.require(values["mate_id"] == inventory.mates[0]["mate_id"], "mate identity differs", "AssemblyMateNotFound")
            target = dict(name=values["configuration_name"], configuration_id=values["configuration_id"])
            peers = [row for row in rows if row["name"] != original
                     and all(row[key] == target[key] for key in target)]
            native.require(len(peers) == 1, "target must identify the exact non-active configuration", "AssemblyMateTargetMismatch")
            changed = not peers[0]["suppressed"]
            fields = dict(receipt, target=target, changed=changed)
            if changed:
                current, current_rows = inspect(stamp)
                native.require(snapshot(current, current_rows) == before
                               and native.same(app, inventory.tree[0], current.tree[0]),
                               "mate suppression snapshot changed during staging", "AssemblyMateStale")
                def commit():
                    current.verify_context()
                    require_lease()
                    registry.consume_mate_mutation_snapshot()

                changes.suppress(app, document, current.tree[0], target["name"], receipt["mutation"], commit,
                                 previous=current.assembly, verify_lease=require_lease,
                                 configuration_ids={row["name"]: row["configuration_id"] for row in current_rows})
                stamp = native.read(document, "GetUpdateStamp")
                updated, observed = inspect(stamp, modified=True)
                expected = [dict(row, suppressed=True) if row["name"] == target["name"] else row for row in rows]
                native.require(stamp != context.expected_update_stamp and updated.assembly["modified"] is True
                               and all(inventory.assembly[key] == updated.assembly[key] for key in ("path", "configuration"))
                               and observed == expected and native.same(app, current.tree[0], updated.tree[0])
                               and [item.facts for item in current.components] == [item.facts for item in updated.components]
                               and all(native.same(app, old.native, new.native)
                                       and native.same(app, old.source, new.source)
                                       for old, new in zip(current.components, updated.components))
                               and {key: val for key, val in current.mates[0].items() if key != "mate_id"}
                               == {key: val for key, val in updated.mates[0].items() if key != "mate_id"},
                               "suppression readback differs", "MateVerificationFailed")
                inventory, rows = updated, observed
        result = dict(fields, ok=True, action=operation, scope=SUPPRESSION_SCOPE,
                      configuration=inventory.assembly["configuration"], configurations=rows,
                      update_stamp=stamp, mate=inventory.mates[0])
        result = _with_document(result, documents, entry, session_id=session)
        validate_operation_result(operation, result)
        inventory.verify_context()
        require_lease()
        return result
    except Exception as error:
        if operation == SUPPRESSION_TARGETS:
            raise
        return dict(receipt, error=dict(type=getattr(error, "code", type(error).__name__), message=str(error)))
