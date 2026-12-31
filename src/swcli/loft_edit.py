"""Ordered, request-bound edits of an existing guided cut. Never saves."""
import hashlib
import json
import math

from . import loft_downstream, loft_through_cut

OP = "document.edit-loft"
AUTO_UNVERIFIED = "LoftAutoSelectUnverified"
OPERATIONS = (OP,)
NAME = {"type": "string", "minLength": 1, "maxLength": 255}
PROFILES = {"type": "array", "items": NAME, "uniqueItems": True, "minItems": 2, "maxItems": 8}
GUIDES = dict(PROFILES, minItems=1, maxItems=8)
MODES = ("check", "replace-profiles", "replace-guides", "repair-explicit", "repair-auto")
MODE = {"type": "string", "enum": list(MODES)}
SCOPE = {"type": "string", "enum": ["explicit", "empty", "disabled", "automatic"]}
FIELDS = dict(intent=MODE, profiles=PROFILES, guides=GUIDES, expected_scope=SCOPE,
              replacement=dict(GUIDES), all_configurations=dict(PROFILES, maxItems=2),
              expected_downstream_pattern=loft_downstream.INPUT,
              expected_downstream_through_cut=loft_through_cut.INPUT)


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def desired(plan):
    profiles, guides, scope = plan["profiles"], plan["guides"], plan["expected_scope"]
    intent = plan["intent"]
    if intent == "replace-guides":
        guides = plan["replacement"]
    if intent == "replace-profiles":
        profiles = plan["replacement"]
    if intent.startswith("repair-"):
        scope = "automatic" if intent == "repair-auto" else "explicit"
    return profiles, guides, scope


def _ordered_resize(old, new):
    # A size change is either pure insertion or pure removal. Preserve the
    # relative order of every retained reference, including non-adjacent ones.
    shorter, longer = sorted((old, new), key=len)
    return bool(shorter) and [name for name in longer if name in shorter] == shorter


def verify_retained(old, new, before, after):
    if not _ordered_resize(old, new):
        raise ValueError("guide count change requires ordered insertion or removal")
    for name in set(old).intersection(new):
        first, last = before[old.index(name)], after[new.index(name)]
        if len(first) != len(last) or any(math.dist(p, q) > 1e-6 for p, q in zip(first, last)):
            raise ValueError("retained guide intersections changed")


def verify_unchanged_sections(old, new, before, after):
    for i, (a, b) in enumerate(zip(old, new)):
        if a == b and any(math.dist(x[i], y[i]) > 1e-6 for x, y in zip(before, after)):
            raise ValueError("retained profile intersections changed")


def _shared_edit(intent, profiles, guides, new):
    if intent == "replace-guides":
        return len(new) != len(guides) and _ordered_resize(guides, new)
    # Retain each existing section in its original slot. Do not combine
    # substitution with removal, insertion or reordering.
    return (intent == "replace-profiles" and len(new) == len(profiles) and profiles != new
            and all(name == old or name not in profiles for old, name in zip(profiles, new)))


def validate(plan, snapshot):
    intent, scope = plan["intent"], plan["expected_scope"]
    profiles, guides = plan["profiles"], plan["guides"]
    replacing = intent.startswith("replace-")
    if replacing != ("replacement" in plan):
        raise ValueError("supply replacement only for profile or guide edits")
    if snapshot is not None and (intent == "repair-auto" or scope == "automatic"):
        raise ValueError("automatic scope requires exactly one solid")
    if intent.startswith("repair-"):
        if desired(plan)[2] == scope:
            raise ValueError("unchanged loft scope")
    elif scope != "explicit" and not (intent == "check" and scope == "automatic"):
        raise ValueError("verify an explicit target before replacing loft sources")
    if "all_configurations" in plan:
        names = plan["all_configurations"]
        if (not _shared_edit(intent, profiles, guides, plan.get("replacement", []))
                or snapshot is not None or len(names) != 2 or names[0] != plan["configuration"]
                or names[0].casefold() == names[1].casefold()
                or any(n.strip() != n or "\x00" in n for n in names)):
            raise ValueError("all_configurations requires active then peer, same-slot profile replacement or ordered guide resize, no snapshot")
    old = profiles if intent == "replace-profiles" else guides
    if replacing:
        new = plan["replacement"]
        if intent == "replace-guides" and len(old) != len(new):
            if not _ordered_resize(old, new):
                raise ValueError("guide count change requires ordered insertion or removal")
        elif len(old) != len(new) or set(old) == set(new):
            raise ValueError("replace references with distinct sketches preserving source count")
    all_names = [plan["feature_name"], *profiles, *guides]
    for name in plan.get("replacement", ()):
        if name not in old:
            all_names.append(name)
    if (len(set(n.casefold() for n in all_names)) != len(all_names)
            or any(n.strip() != n or "\x00" in n for n in all_names)):
        raise ValueError("unavailable or ambiguous loft names")
    if "expected_downstream_pattern" in plan:
        loft_downstream.validate(plan, all_names)
    if loft_through_cut.CUT in plan:
        loft_through_cut.validate(plan, all_names)


def evidence_schema(obj, boolean, integer, number):
    from .guided_loft import _identity_schema

    def fields(**properties):
        return obj(properties, tuple(properties))

    raw = fields(explicit=boolean, auto_select=boolean, body_count=integer)
    # Keep observations already made on a failed access, even if native identity
    # or an unreadable count subsequently prevents a complete definition proof.
    order = dict(type="array", minItems=1, maxItems=4, items=dict(type="integer", minimum=-1, maximum=3))
    observation = obj(dict(passive=raw, accessed=raw, stamp_before=integer, stamp_during=integer,
                           rollback_order=order,
                           profiles=PROFILES, guides=GUIDES, scope=SCOPE, target_verified=boolean))
    point = {"type": "array", "minItems": 3, "maxItems": 3, "items": number}
    hits = {"type": "array", "minItems": 1, "maxItems": 8, "items": {
        "type": "array", "minItems": 2, "maxItems": 8, "items": point}}
    history = {"type": "array", "maxItems": 6, "items": obj(dict(
        phase={"type": "string"}, active_sketch=boolean, count=integer,
        kind=integer, mark=integer, matches_cut=boolean, deselected=integer),
        ("phase", "active_sketch", "count"))}
    required = dict(plan_sha256={"type": "string", "pattern": "^[a-f0-9]{64}$"},
                    intent=MODE, setter_attempted=boolean, commit_attempted=boolean, committed=boolean)
    checks = dict(type="array", maxItems=3, items=obj(dict(
        phase=dict(type="string", enum=["peer-before", "peer-after", "primary-restored"]),
        configuration=NAME, profiles=PROFILES, guides=GUIDES, target_verified=boolean,
        released=boolean, rebuilt=boolean, stamp_after=integer), ("phase", "configuration")))
    return obj(dict(required, configuration_checks=checks, configuration_restored=boolean,
                    configuration_stamp_before=integer, selection_history=history, before=observation, after=observation, target_body_index=integer,
                    downstream_pattern_checks=loft_downstream.OUTPUT,
                    downstream_through_cut_checks=loft_through_cut.OUTPUT,
                    solid_count=integer, released=boolean, stamp_after=integer, cut_face_count=integer,
                    target_identity=_identity_schema(),
                    sole_reference_phases=dict(type="array", minItems=1, maxItems=3,
                        items=dict(type="string", enum=["initial", "rebuilt", "released"])),
                    intersections_before_mm=hits, intersections_after_mm=hits,
                    target_volume_before_mm3=number, target_volume_after_mm3=number,
                    needs_rebuild_before=integer, controls_verified=boolean), tuple(required))


def check_result(result):
    evidence = result["loft_edit"]
    if ((evidence["committed"] and not evidence["commit_attempted"])
            or (evidence["commit_attempted"] and not evidence["setter_attempted"])
            or (result["attempted"] != result["may_have_changed"])
            or (evidence["setter_attempted"] and not result["attempted"])):
        raise ValueError("inconsistent loft mutation flags")
    auto = evidence["intent"] == "repair-auto"
    if result.get("error", {}).get("type") == AUTO_UNVERIFIED:
        if (not auto or result["ok"] or result["attempted"] or result["completed"] or result["cleanup_errors"]
                or set(evidence) != {"plan_sha256", "intent", "setter_attempted", "commit_attempted", "committed"}):
            raise ValueError("contradictory repair-auto preflight refusal")
    phases = evidence.get("sole_reference_phases", [])
    required = ["initial", "rebuilt", "released"]
    # Earlier non-auto single-body writes supplied only direct identity.
    # Missing phases can never justify accepting an unmatched old handle.
    if (phases and (evidence["intent"] == "check" or phases != required[:len(phases)]
                    or evidence.get("solid_count") != 1)
            or (auto or phases) and result["ok"] and phases != required):
        raise ValueError("invalid sole body reference proof")
    if not result["ok"]:
        return
    write = evidence["intent"] != "check"
    n = evidence["solid_count"]
    identity = evidence.get("target_identity", [])
    if len(identity) != (2 if write else 0):
        raise ValueError("incomplete rebuilt or released loft identity")
    for phase, step in zip(("rebuilt", "released"), identity):
        order, direct = step["order"], step["direct"]
        if (step["phase"] != phase or sorted(order) != list(range(n)) or len(direct) != n
                or any(type(i) is not int for i in direct + order)
                or any(i != j and not (i == -1 and (n > 1 or phases == required)) for i, j in zip(direct, order))
                or step["cut_faces"] != evidence["cut_face_count"]
                or any(len(step[k]) != n-1 or step[k] != identity[0][k]
                       for k in ("control_faces", "control_edges"))):
            raise ValueError("contradictory rebuilt or released loft identity")
    if write:
        history = evidence["selection_history"]
        phases = ["before-access", "after-access", "after-setter", "after-commit", "after-rebuild"]
        if len(history) == 6:
            phases.insert(-1, "after-deselect")
        if ([row["phase"] for row in history] != phases or any(
                type(row["count"]) is not int or row["count"] < 0 for row in history)
                or any(row["active_sketch"] for row in history)
                or any(row["count"] for row in [history[0], *history[4:]])):
            raise ValueError("invalid loft selection history")
        post = history[3]
        if (post["active_sketch"] or post["count"] != int(len(history) == 6)
                or post["count"] and (post["kind"] != 22 or post["mark"] != 0
                                      or not post["matches_cut"] or post["deselected"] not in (-1, 1))
                or not post["count"] and "deselected" in post):
            raise ValueError("incomplete post-commit selection evidence")
    first, last = evidence["before"], evidence["after"]
    if auto and (first["scope"] == "automatic" or last["scope"] != "automatic"):
        raise ValueError("automatic scope transition not verified")
    downstream = evidence.get("downstream_pattern_checks")
    through_cut = evidence.get(loft_through_cut.CHECKS)
    if (downstream is not None or through_cut is not None) and "configuration_checks" not in evidence:
        raise ValueError("downstream proof requires both configurations")
    if any(key.startswith("configuration_") for key in evidence):
        checks = evidence["configuration_checks"]
        active = result["parametric"]["configuration"]
        peer = checks[0]["configuration"] if checks else active
        profiles = evidence["intent"] == "replace-profiles"
        if (n != 2 or evidence["target_body_index"] != 0
                or not _shared_edit(evidence["intent"], first["profiles"], first["guides"],
                                    last["profiles"] if profiles else last["guides"])
                or first["scope"] != "explicit" or last["scope"] != "explicit"
                or (profiles and first["guides"] != last["guides"])
                or not evidence["configuration_restored"] or active.casefold() == peer.casefold()
                or len(checks) != 3
                # SOLIDWORKS maintains a separate update stamp per configuration.
                or downstream is None and evidence["configuration_stamp_before"] != first["stamp_before"]
                or checks[0]["stamp_after"] >= checks[1]["stamp_after"]
                or last["stamp_during"] >= checks[2]["stamp_after"]
                or checks[2]["stamp_after"] != evidence["stamp_after"]):
            raise ValueError("inconsistent loft configuration proof")
        for check, expected_phase, config, original in zip(
                checks, ("peer-before", "peer-after", "primary-restored"),
                (peer, peer, active), (first, last, last)):
            if (check["phase"] != expected_phase or check["configuration"] != config
                    or check["guides"] != original["guides"] or check["profiles"] != original["profiles"]
                    or not check["target_verified"] or not check["released"]
                    or check["rebuilt"] != (expected_phase == "peer-after")):
                raise ValueError("unverified loft configuration")
        if downstream is not None:
            loft_downstream.check_rows(downstream, active, peer, evidence["configuration_stamp_before"], first, checks)
        if through_cut is not None:
            loft_through_cut.check_rows(through_cut, active, peer, first, checks)
    expected = ["AccessSelections"]
    if write:
        expected.extend(["ModifyDefinition", "ForceRebuild3", "AccessSelections"])
    expected.append("ReleaseSelectionAccess")
    if (not result["attempted"] or result["cleanup_errors"] or result["completed"] != expected
            or not evidence["released"] or not evidence["controls_verified"]
            or any(evidence[k] != write for k in ("setter_attempted", "commit_attempted", "committed"))
            or not (first["stamp_before"] <= first["stamp_during"] <= last["stamp_during"]
                    <= evidence["stamp_after"])
            or first["stamp_before"] >= evidence["stamp_after"]
            or not last["stamp_before"] <= last["stamp_during"]
            or (write and first["stamp_during"] >= last["stamp_before"])
            or (not write and first != last)
            or evidence["stamp_after"] != result["document"]["update_stamp"]
            or evidence["stamp_after"] != result["parametric"]["update_stamp"]
            or not 0 <= evidence["target_body_index"] < evidence["solid_count"] <= 4
            or evidence["cut_face_count"] < 1 or type(evidence["cut_face_count"]) is not int
            or (write and result["document"]["modified"] is not True)
            or not last["target_verified"] or result["needs_rebuild"] != 0
            or not result["diagnostics"]["healthy"] or result["diagnostics"]["truncated"]
            or not all(math.isfinite(evidence[k]) and evidence[k] > 0 for k in ("target_volume_before_mm3", "target_volume_after_mm3"))):
        raise ValueError("incomplete loft commit or restoration evidence")
    for row, hits in ((first, evidence["intersections_before_mm"]), (last, evidence["intersections_after_mm"])):
        if (not {"passive", "accessed", "profiles", "guides", "scope", "target_verified"} <= row.keys()
                or sorted(row["rollback_order"]) != list(range(n))
                or any(type(i) is not int for i in row["rollback_order"])
                or len(hits) != len(row["guides"])
                or any(len(group) != len(row["profiles"]) for group in hits)
                or any(not math.isfinite(v) for group in hits for point in group for v in point)
                or any(math.dist(p, q) <= 2e-6 for column in zip(*hits)
                       for i, p in enumerate(column) for q in column[:i])):
            raise ValueError("incomplete loft intersections or source proof")
        raw = row["accessed"]
        if (row["scope"] != classify(raw)
                or row["target_verified"] != (row["scope"] in ("explicit", "automatic"))
                or row["scope"] == "automatic" and evidence["solid_count"] != 1):
            raise ValueError("inconsistent actual scope")
    if "configuration_checks" in evidence and evidence["intent"] == "replace-profiles":
        verify_unchanged_sections(first["profiles"], last["profiles"],
                                  evidence["intersections_before_mm"], evidence["intersections_after_mm"])
    if evidence["intent"] == "replace-guides" and len(first["guides"]) != len(last["guides"]):
        if first["profiles"] != last["profiles"] or first["scope"] != "explicit" or last["scope"] != "explicit":
            raise ValueError("guide count change requires unchanged profiles and explicit target")
        verify_retained(first["guides"], last["guides"],
                        evidence["intersections_before_mm"], evidence["intersections_after_mm"])


def classify(raw):
    explicit, auto, count = raw["explicit"], raw["auto_select"], raw["body_count"]
    if type(count) is not int or type(explicit) is not bool or type(auto) is not bool:
        raise ValueError("invalid loft scope value")
    if not explicit and count == 0:
        return "disabled"
    if explicit and auto and count in (0, 1):
        return "automatic"
    if explicit and not auto and count in (0, 1):
        return "explicit" if count else "empty"
    raise ValueError("unknown or multiple loft targets")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result
    from .parametric_edits import loft_target
    from .topology_references import document_path

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("loft edit request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    plan, evidence = request["parameters"], result["loft_edit"]
    if (result["ok"] != response["success"] or result.get("session_id") != request["session_id"]
            or evidence["plan_sha256"] != digest(plan) or evidence["intent"] != plan["intent"]
            or "document" in result and result["document"]["document_id"] != request["document_id"]):
        raise ValueError("loft edit plan, document or session mismatch")
    if not result["ok"]:
        return
    frame, doc = result["parametric"], result["document"]
    snapshot = loft_target(plan, request["expected_update_stamp"])
    if snapshot:
        controls = [b for i, b in enumerate(snapshot["bodies"]) if i != plan["target_body_index"]]
        for row in evidence.get("target_identity", []):
            if any(row["control_" + k] != [len(b[k]) for b in controls] for k in ("faces", "edges")):
                raise ValueError("wrong loft edit control topology")
    names = plan.get("all_configurations")
    if bool(names) != ("configuration_checks" in evidence) or names and names != [
            frame["configuration"], evidence["configuration_checks"][0]["configuration"]]:
        raise ValueError("wrong loft configurations")
    loft_downstream.check_reply(plan.get("expected_downstream_pattern"), evidence.get("downstream_pattern_checks"), frame)
    loft_through_cut.check_reply(plan.get(loft_through_cut.CUT), evidence.get(loft_through_cut.CHECKS), frame)
    cuts = [f for f in frame["features"] if f["name"] == plan["feature_name"]]
    if (doc["type"] != 1 or not doc["active"] or frame["configuration"] != plan["configuration"]
            or frame["scope"] != "tree_end" or len(cuts) != 1 or cuts[0]["kind"] != "BlendCut"
            or cuts[0]["index"] != plan["feature_index"] or cuts[0]["suppressed"] or cuts[0]["rolled_back"]
            or evidence.get("configuration_stamp_before", evidence["before"]["stamp_before"]) != request["expected_update_stamp"]
            or evidence["target_body_index"] != plan.get("target_body_index", 0)
            or evidence["solid_count"] != (len(snapshot["bodies"]) if snapshot else (2 if names else 1))
            or snapshot and document_path(doc["path"]) != snapshot["document_path"]):
        raise ValueError("wrong loft edit target")
    for row, expected in ((evidence["before"], (plan["profiles"], plan["guides"], plan["expected_scope"])),
                          (evidence["after"], desired(plan))):
        if (row["profiles"], row["guides"], row["scope"]) != expected:
            raise ValueError("wrong native loft sources or scope")
