"""Small output helpers that accept only fixed diagnostic codes."""


_MESSAGES = {
    "invalid": "The credential submission could not be accepted.",
    "failed": "The credential submission could not be completed. Contact an administrator.",
    "saved": "Credentials were submitted for verification.",
}
_CODES = frozenset(_MESSAGES)


def valid_form_request(mimetype, content_length, *, max_body):
    """Accept only bounded URL-encoded form posts without parsing their values."""
    return (
        mimetype == "application/x-www-form-urlencoded"
        and isinstance(content_length, int)
        and 0 <= content_length <= max_body
    )


def safe_submission_message(code):
    return _MESSAGES[code] if code in _CODES else _MESSAGES["failed"]


def safe_submission_log(business_id, code):
    """Format allowlisted values only; exception/request data is not accepted."""
    safe_code = code if code in _CODES else "failed"
    safe_id = int(business_id)
    if safe_id < 1:
        safe_id = 0
    return f"credential_submission business_id={safe_id} outcome={safe_code}"
