"""Path-template normalization must only replace whole path segments: a literal
segment that merely starts with digits/hex (e.g. "/2fa") must survive intact,
not be mangled into "/{id}fa", which would corrupt both the displayed finding
title and the dedup fingerprint (two unrelated literal paths colliding)."""

from __future__ import annotations

from api_qa_agent.agents.investigator import _normalize_path_template


def test_digit_prefixed_literal_segment_is_not_mangled() -> None:
    assert _normalize_path_template("/2fa") == "/2fa"
    assert _normalize_path_template("/auth/2fa/verify") == "/auth/2fa/verify"


def test_whole_numeric_segments_are_still_normalized() -> None:
    assert _normalize_path_template("/users/42") == "/users/{id}"
    assert _normalize_path_template("/users/42/orders/7") == "/users/{id}/orders/{id}"


def test_hex_and_shipment_id_segments_still_normalized() -> None:
    assert _normalize_path_template("/objects/deadbeef12") == "/objects/{id}"
    assert _normalize_path_template("/shipments/SHP-ABC123") == "/shipments/{shipment_id}"
