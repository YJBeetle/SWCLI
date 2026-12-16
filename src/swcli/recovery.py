"""Local presentation hints. Never schedule a retry or change a wire receipt."""


def advice(payload):
    result = payload.get("result")
    data = result if isinstance(result, dict) else payload
    for item in (payload, data):
        mutation = item.get("mutation") or {}
        if (item.get("outcome_unknown") or item.get("modification_may_have_happened")
                or item.get("cleanup_errors") or item.get("ticket_consumed")
                or not isinstance(mutation, dict) or any(mutation.values())):
            return "Do not retry. Check host, document and output state, then obtain fresh IDs and stamps."
    error = data.get("error") or payload.get("error") or {}
    if not isinstance(error, dict):
        return None
    code = error.get("code") or error.get("type")
    if code == "SharedHostRecoveryRequired":
        return "Do not retry. Inspect the shared instance and its documents before restarting the service."
    if code == "HostDisconnected":
        return "Check the host and reconnect explicitly. Rediscover documents before issuing new requests."
    if code in ("DocumentUpdateConflict", "DocumentLeaseConflict", "EntityReferenceStale"):
        return "Read the document again and check the lease and update stamp before issuing a new request."
    return None
