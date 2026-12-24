"""Work out who a token belongs to, and which listed objects belong to somebody else."""

from __future__ import annotations

import base64
import json
from typing import Any

# Owner field on a listed object -> identity fields it can safely be compared with.
_NAME_FIELDS = ("username", "user", "email", "sub")
_ID_FIELDS = ("id", "user_id", "sub")
OWNER_KEYS = {
    "user": _NAME_FIELDS,
    "owner": _NAME_FIELDS,
    "username": _NAME_FIELDS,
    "author": _NAME_FIELDS,
    "created_by": _NAME_FIELDS,
    "user_id": _ID_FIELDS,
    "owner_id": _ID_FIELDS,
}


def jwt_subject(token: str) -> str | None:
    """Read the unverified `sub` claim. Used only to tell test accounts apart."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return str(claims["sub"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def identity_from(profile: Any, token: str) -> tuple[dict[str, str], bool]:
    """Return the caller's identity fields and whether the profile marks them as an administrator."""
    found: dict[str, str] = {}
    admin = False
    pending = [profile]
    while pending:
        node = pending.pop()
        if not isinstance(node, dict):
            continue
        for key, value in node.items():
            if isinstance(value, dict):
                pending.append(value)
            elif key in ("admin", "is_admin") and value is True or key == "role" and str(value).lower() == "admin":
                admin = True
            elif key in _NAME_FIELDS + _ID_FIELDS and isinstance(value, str | int):
                found[key] = str(value)
    if subject := jwt_subject(token):
        found.setdefault("sub", subject)
    return found, admin


def foreign_object(listing: Any, param: str, identity: dict[str, str]) -> tuple[str, str] | None:
    """First listed object owned by someone else, as (object id, owner). None when ownership is unclear."""
    pending = [listing]
    while pending:
        node = pending.pop(0)
        if isinstance(node, list):
            pending.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        object_id = node.get(param, node.get("id"))
        for owner_key, identity_keys in OWNER_KEYS.items():
            owner = node.get(owner_key)
            mine = {identity[k] for k in identity_keys if k in identity}
            if owner_key == param or not mine or not isinstance(owner, str | int):
                continue
            if isinstance(object_id, str | int) and str(owner) not in mine:
                return str(object_id), str(owner)
        pending.extend(v for v in node.values() if isinstance(v, dict | list))
    return None


def serves_object(body: Any, param: str, object_id: str, owner: str) -> bool:
    """Whether a response is the requested object, judged only by its id and owner fields."""
    outermost = True
    pending = [body]
    while pending:
        node = pending.pop(0)
        if isinstance(node, list):
            pending.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        ids = {str(node[k]) for k in (param, "id") if isinstance(node.get(k), str | int)}
        owners = {str(node[k]) for k in OWNER_KEYS if k != param and isinstance(node.get(k), str | int)}
        if object_id in ids and owner in owners:
            return True
        # Deeper objects are usually related records, whose ids can equal the requested one by chance.
        if outermost and (ids or owners):
            if object_id in ids or not ids and owner in owners:
                return True
            outermost = False
        pending.extend(v for v in node.values() if isinstance(v, dict | list))
    return False
