"""Route only distance CAS requests to the registered single-sketch driver."""
from ..hosts.windows import _error
from ..hosts.windows_point_distance import edit
from ..hosts.windows_sketch_constraints import constrain
from ..point_distance import OP, require


def register(context, values, dispatch):
    registry, entry = context.documents, context.entry

    def registered(app, doc, feature, scope, params, guard):
        bound = []
        result = constrain(app, doc, feature, scope, params, guard, bindings=bound)
        if result["ok"]:
            try:
                item, = bound
                guard()
                require(registry.describe(entry, session_id=context.session_id)["update_stamp"] == item.stamp,
                        "document changed before driver registration")
                item.session, item.lease = context.session_id, context.lease_id
                token = registry.register_dimension(entry, params["sketch_id"], item.dimension,
                                                    kind=item.relation, profile_kind="center-pair")
                registry.resolve_dimension(entry, token).distance_binding = item
                result["dimension_id"] = token
            except Exception as exc:
                result.update(ok=False, error=_error(exc))
        return result

    return dispatch(context, values, registered)


def set_distance(context, registered, values, attach):
    registry, entry = context.documents, context.entry
    token = values["dimension_id"]
    binding = registered.distance_binding
    proof = dict(dimension_id=token, from_distance_mm=values["from_distance_mm"],
                 before_update_stamp=context.expected_update_stamp, attempted=False, may_have_changed=False)
    result = dict(ok=False, action=OP, value_mm=values["value_mm"], point_distance=proof)
    try:
        require(registered.profile_kind == "center-pair" and binding is not None and not binding.consumed
                and registered.kind == binding.relation and registered.dimension is binding.dimension
                and binding.session == context.session_id and binding.lease == context.lease_id
                and binding.stamp == context.expected_update_stamp and binding.old == proof["from_distance_mm"],
                "expected fresh bound driver, original distance, stamp, session and lease")

        def guard():
            require(registry.resolve(context.document_id, session_id=context.session_id) is entry
                    and registry.resolve_sketch(entry, registered.sketch_id) is binding.feature
                    and registry.resolve_dimension(entry, token) is registered and registered.distance_binding is binding
                    and registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
                    is not None, "driver registration or lease changed")

        result["sketch_id"] = registered.sketch_id
        scope = (context.session_id, entry.document_id, registered.sketch_id, context.expected_update_stamp)
        stamp = edit(context.app, entry.document, binding, scope, values["value_mm"], guard, result)
        guard()
        attach(result, registry, entry, session_id=context.session_id)
        state = result["document"]
        require(state["active"] and state["modified"] and state["update_stamp"] == stamp, "distance state drift")
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if proof["may_have_changed"]:
            binding.consumed = True
    return result
