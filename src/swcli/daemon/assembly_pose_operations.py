"""STA-local approval of a single pose on a pair generated in this session."""
from contextlib import contextmanager
from contextvars import ContextVar
import secrets
import time

from .. import assembly_pose as pose
from ..hosts import windows_assembly_mates as native
from ..hosts.windows_assembly_target_observation import require
from .assembly_mate_operations import new_mutation, prepare_request
from .pose_generation import fingerprint

_OWNER = ContextVar("pose_owner", default=None)


@contextmanager
def pose_host(app, *, isolated):
    token = _OWNER.set(app if isolated else None)
    try:
        yield
    finally:
        _OWNER.reset(token)


def _verify_files(recipe):
    for key in ("source_file", "assembly_file"):
        expected = recipe[key]
        require(fingerprint(expected[0]) == expected, "generated files changed")


def _pair(context, entry, values):
    registry, app = entry.assembly_targets, context.app
    require(_OWNER.get() is app and app is not None and native.read(app, "Visible") is False
            and native.read(app, "RevisionNumber") == "33.5.0" and native.read(app, "GetDocumentCount") == 2,
            "pose requires an owned hidden 33.5.0 worker containing only the generated pair")
    recipe = getattr(context.documents, "pose_generation", None)
    require(recipe and recipe["step"] == 10 and recipe.get("reopening") in (None, "ready") and recipe["assembly"] == entry.document_id
            and recipe["session"] == context.session_id and recipe["names"][1] == values["target"]
            and recipe["stamp"] == context.expected_update_stamp and registry.mate_mutation_generation == 0,
            "expected this session's newly generated free pair")
    source, assembly = recipe["source_file"], recipe["assembly_file"]
    _verify_files(recipe)
    part = context.documents.resolve(recipe["source"], session_id=context.session_id)
    require(native.same(app, part.document, part.assembly_targets.document), "source identity changed")
    return part, assembly[0], source[0], recipe["part_stamp"], recipe["names"]


def run(context, values):
    from ..hosts import windows_assembly_pose as host
    from ..result_schemas import validate_operation_result
    from .operations import _with_document

    operation, app = context.operation, context.app
    preview = operation == pose.PREVIEW
    receipt = dict(ok=False, action=operation, mutation=new_mutation(operation), cleanup_errors=[])
    try:
        motion = pose.profiles.get(values.get("profile", pose.profiles.LEGACY.name))
        entry = prepare_request(app, values, documents=context.documents, session_id=context.session_id,
                                document_id=context.document_id, expected_update_stamp=context.expected_update_stamp,
                                lease_id=context.lease_id, operation=operation)
        reg = entry.assembly_targets
        previous = reg.pose_ticket
        token = "pm-" + secrets.token_hex(32) if preview else values["snapshot_id"]
        binding = (context.session_id, entry.document_id, context.lease_id, context.expected_update_stamp,
                   reg.mate_mutation_generation, values["target"], motion.name, motion.final)
        if not preview:
            require(previous is not None and previous[:2] == (token, binding) and time.monotonic() < previous[2],
                    "missing, consumed or stale move ticket", "AssemblyTargetStale")

        # A superseded token must not revoke a later preview. Consume the
        # matched token even if subsequent native checks or the setter fail.
        reg.pose_ticket = None

        def live():
            reg.live()
            require(context.documents.require_lease(entry, session_id=context.session_id,
                    lease_id=context.lease_id) is not None, "exclusive lease required")

        live()
        part, path, source, part_stamp, names = _pair(context, entry, values)
        recipe = context.documents.pose_generation
        params = (app, entry.document, part.document, path, source, part_stamp, names)
        rebound = recipe.get("reopening") == "ready"
        baseline = recipe["baseline"] if rebound else None
        if rebound:
            require(context.lease_id != baseline["lease"], "new assembly lease required")
        before = host.observe(*params, stamp=context.expected_update_stamp, baseline=baseline)
        if not preview:
            require(before == previous[3], "preview inventory changed")
        detached = host.candidate(app, motion=motion)
        pair = []
        require(_pair(context, entry, values)[0] is part, "source registry changed before commit")
        host.verify_candidate(detached, motion=motion)
        references = []
        require(host.observe(*params, stamp=context.expected_update_stamp, capture=pair,
                             baseline=baseline, references=references) == before, "late pose drift")
        _verify_files(recipe)
        live()
        stamp = context.expected_update_stamp
        transform = list(motion.final)
        if not preview:
            require(time.monotonic() < previous[2], "move ticket expired")
            # No second write generation after a failed or unknown attempt.
            recipe.pop("baseline", None)
            reg.consume_mate_mutation_snapshot()
            transform, stamp = host.apply(params, detached, dict(stamp=stamp, facts=before),
                                          receipt["mutation"], pair, motion=motion)
        result = dict(ok=True, action=operation, target=values["target"], scope=motion.scope, snapshot_id=token,
                      transform=transform, update_stamp=stamp, root_translation_mm=list(motion.delta))
        if motion is pose.profiles.LEGACY:
            result["root_z_deg_about_instance_origin"] = 90
        else:
            result["motion"] = motion.intent()
        if not preview:
            result.update(mutation=receipt["mutation"], cleanup_errors=[])
        result = _with_document(result, context.documents, entry, session_id=context.session_id)
        validate_operation_result(operation, result)
        _verify_files(recipe)
        live()
        if preview:
            if not rebound:
                recipe["baseline"] = dict(configuration=before["configuration"], lease=context.lease_id,
                                          references=tuple(references),
                                          sources=[c["state"]["configuration"] for c in before["components"]])
            reg.pose_ticket = (token, binding, time.monotonic()+120, before)
        return result
    except Exception as error:
        if preview:
            raise
        return dict(receipt, error=dict(type=getattr(error, "code", type(error).__name__), message=str(error)))
