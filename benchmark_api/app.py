"""SwiftRoute Logistics & Package Delivery Benchmark API.

Supports four isolated execution profiles via FaultConfig / BENCHMARK_MODE:
- seeded:       All 15 enterprise defects enabled.
- clean:        Zero seeded defects (false-positive control benchmark).
- legacy_v1:    Clean baseline representing Legacy Gateway v1.
- v2_migration: Replacement Gateway v2 with controlled breaking & parity defects.

WARNING: Must NEVER be imported by src/api_qa_agent/.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.propagate import extract
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from benchmark_api.fault_config import BenchmarkMode, FaultConfig
from benchmark_api.telemetry import get_tracer_and_store

TOKEN_SECRET = b"swiftroute-local-benchmark-signing-key-only"

VALID_TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"PICKED_UP", "CANCELLED"},
    "PICKED_UP": {"IN_TRANSIT", "CANCELLED"},
    "IN_TRANSIT": {"OUT_FOR_DELIVERY"},
    "OUT_FOR_DELIVERY": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}

HUB_GEOFENCES: dict[str, dict[str, Any]] = {
    "HUB-NYC": {"name": "Newark Northeast Hub", "lat": 40.7128, "lon": -74.0060, "radius_km": 25.0},
    "HUB-CHI": {"name": "Chicago Midwest Hub", "lat": 41.8781, "lon": -87.6298, "radius_km": 30.0},
    "HUB-LAX": {"name": "Los Angeles West Hub", "lat": 34.0522, "lon": -118.2437, "radius_km": 35.0},
}


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: str = Field(..., examples=["dispatcher@swiftroute.test"])
    password: str = Field(..., examples=["dispatch123"])


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    tenant_id: str
    email: str


class UserProfile(BaseModel):
    user_id: str
    email: str
    role: str
    tenant_id: str


class ShipmentCreate(BaseModel):
    sender_name: str = Field(..., min_length=1)
    recipient_name: str = Field(..., min_length=1)
    origin_city: str = Field(..., min_length=1)
    destination_city: str = Field(..., min_length=1)
    destination_country: str = Field(default="US", min_length=2, max_length=2)
    destination_postal_code: str = Field(..., description="Destination postal/ZIP code (non-empty)")
    weight_kg: float = Field(..., description="Package weight in kg (must be > 0)")
    service_level: str = Field(default="STANDARD", pattern="^(STANDARD|EXPRESS|OVERNIGHT)$")


class ShipmentUpdate(BaseModel):
    recipient_name: str | None = None
    destination_city: str | None = None
    service_level: str | None = Field(default=None, pattern="^(STANDARD|EXPRESS|OVERNIGHT)$")


class PodRecord(BaseModel):
    pod_id: str
    shipment_id: str
    recipient_signature: str
    signed_by: str
    latitude: float
    longitude: float
    captured_at: str


class ShipmentResponse(BaseModel):
    shipment_id: str
    tracking_number: str
    tenant_id: str
    sender_name: str
    recipient_name: str
    origin_city: str
    destination_city: str
    destination_country: str
    destination_postal_code: str
    weight_kg: float
    service_level: str
    status: str
    driver_id: str | None = None
    pod_recorded: bool = False
    pod: PodRecord | None = None
    created_at: str
    updated_at: str


class ShipmentListResponse(BaseModel):
    items: list[ShipmentResponse]
    page: int
    limit: int
    total: int
    total_pages: int


class TrackingResponse(BaseModel):
    tracking_number: str
    shipment_id: str
    status: str
    current_hub: str
    weight_kg: float
    picked_up_at: str
    estimated_delivery_at: str
    delivered_at: str | None = None
    events: list[dict[str, Any]]


class StatusUpdateRequest(BaseModel):
    new_status: str = Field(..., pattern="^(CREATED|PICKED_UP|IN_TRANSIT|OUT_FOR_DELIVERY|DELIVERED|CANCELLED)$")
    hub_code: str = Field(default="HUB-NYC")
    notes: str | None = None


class DriverAssignRequest(BaseModel):
    driver_id: str = Field(..., examples=["DRV-101"])
    route_id: str | None = Field(default="RT-NE-01")


class RouteOptimizeRequest(BaseModel):
    hub_code: str = Field(default="HUB-NYC")
    stops: list[str] = Field(..., min_length=1)


class GeofenceCheckRequest(BaseModel):
    hub_code: str = Field(..., examples=["HUB-NYC"])
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class GeofenceCheckResponse(BaseModel):
    hub_code: str
    distance_km: float
    radius_km: float
    inside_zone: bool


class AddressValidateRequest(BaseModel):
    street: str
    city: str
    postal_code: str
    country: str = "US"


class AddressValidateResponse(BaseModel):
    valid: bool
    normalized_postal_code: str | None = None
    errors: list[str] = Field(default_factory=list)


class BillingQuoteRequest(BaseModel):
    weight_kg: float = Field(..., gt=0)
    origin_country: str = Field(default="US", min_length=2, max_length=2)
    destination_country: str = Field(default="US", min_length=2, max_length=2)
    service_level: str = Field(default="STANDARD", pattern="^(STANDARD|EXPRESS|OVERNIGHT)$")


class BillingQuoteResponse(BaseModel):
    currency: str
    base_rate_cents: int
    weight_surcharge_cents: int
    international_surcharge_cents: int
    fuel_surcharge_cents: int
    total_cents: int


class PodCreateRequest(BaseModel):
    recipient_signature: str = Field(..., min_length=2)
    signed_by: str = Field(..., min_length=1)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class NotificationDispatchRequest(BaseModel):
    shipment_id: str
    channel: str = Field(default="EMAIL", pattern="^(EMAIL|SMS|WEBHOOK)$")
    recipient: str
    message: str


class NotificationRecord(BaseModel):
    notification_id: str
    shipment_id: str
    channel: str
    recipient: str
    message: str
    status: str
    dispatched_at: str


class CustomsClearanceRequest(BaseModel):
    shipment_id: str
    hs_code: str = Field(..., min_length=4, max_length=12)
    declared_value_cents: int = Field(..., gt=0)
    destination_country: str = Field(..., min_length=2, max_length=2)


class CustomsClearanceResponse(BaseModel):
    clearance_id: str
    shipment_id: str
    hs_code: str
    declared_value_cents: int
    customs_duty_cents: int
    currency: str
    clearance_status: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 3)


def _issue_token(user: dict[str, str]) -> str:
    payload = f"{user['user_id']}|{user['email']}|{user['role']}|{user['tenant_id']}"
    sig = hmac.new(TOKEN_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return f"sr_{payload}|{sig}"


def _verify_token(token: str) -> dict[str, str] | None:
    if not token.startswith("sr_"):
        return None
    raw = token[3:]
    parts = raw.split("|")
    if len(parts) != 5:
        return None
    user_id, email, role, tenant_id, sig = parts
    payload = f"{user_id}|{email}|{role}|{tenant_id}"
    expected = hmac.new(TOKEN_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(sig, expected):
        return None
    return {"user_id": user_id, "email": email, "role": role, "tenant_id": tenant_id}


# ---------------------------------------------------------------------------
# App Factory
# ---------------------------------------------------------------------------


def create_app(mode: BenchmarkMode | str | None = None, fault_config: FaultConfig | None = None) -> FastAPI:
    if fault_config is not None:
        cfg = fault_config
    else:
        resolved = mode or os.environ.get("BENCHMARK_MODE", BenchmarkMode.SEEDED.value)
        cfg = FaultConfig.for_mode(resolved)

    tracer, trace_store = get_tracer_and_store()

    is_v2 = cfg.mode == BenchmarkMode.V2_MIGRATION
    app_title = "SwiftRoute Logistics API v2" if is_v2 else "SwiftRoute Logistics API"
    app_version = "2.0.0" if is_v2 else "1.0.0"

    app = FastAPI(
        title=app_title,
        version=app_version,
        description=(
            "Enterprise Logistics & Package Delivery REST API covering shipment lifecycle, "
            "tracking, driver dispatch, routes, geofencing, billing, proof of delivery, "
            "notifications, and international customs."
        ),
    )

    # In-memory state per app instance (isolated per test/server)
    users: dict[str, dict[str, str]] = {
        "dispatcher@swiftroute.test": {
            "user_id": "USR-DISP-1",
            "email": "dispatcher@swiftroute.test",
            "password": "dispatch123",
            "role": "dispatcher",
            "tenant_id": "swiftroute",
        },
        "admin@swiftroute.test": {
            "user_id": "USR-ADMIN-1",
            "email": "admin@swiftroute.test",
            "password": "admin123",
            "role": "admin",
            "tenant_id": "swiftroute",
        },
        "customer_a@acme.test": {
            "user_id": "USR-CUST-A",
            "email": "customer_a@acme.test",
            "password": "acme123",
            "role": "customer",
            "tenant_id": "acme",
        },
        "customer_b@globex.test": {
            "user_id": "USR-CUST-B",
            "email": "customer_b@globex.test",
            "password": "globex123",
            "role": "customer",
            "tenant_id": "globex",
        },
    }

    base_now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)
    shipments: dict[str, dict[str, Any]] = {}
    tracking_index: dict[str, str] = {}
    idempotency_store: dict[str, str] = {}
    notifications: list[dict[str, Any]] = []
    invoices: dict[str, dict[str, Any]] = {}
    customs_records: dict[str, dict[str, Any]] = {}
    drivers: list[dict[str, Any]] = [
        {"driver_id": "DRV-101", "name": "Elena Vance", "hub_code": "HUB-NYC", "status": "AVAILABLE"},
        {"driver_id": "DRV-102", "name": "Marcus Chen", "hub_code": "HUB-CHI", "status": "AVAILABLE"},
        {"driver_id": "DRV-103", "name": "Priya Patel", "hub_code": "HUB-LAX", "status": "ON_ROUTE"},
    ]
    routes: list[dict[str, Any]] = [
        {"route_id": "RT-NE-01", "hub_code": "HUB-NYC", "stops": ["Newark", "Jersey City", "Manhattan"], "distance_km": 42.5, "eta_minutes": 95},
        {"route_id": "RT-MW-01", "hub_code": "HUB-CHI", "stops": ["Chicago", "Evanston", "Skokie"], "distance_km": 38.0, "eta_minutes": 80},
        {"route_id": "RT-WC-01", "hub_code": "HUB-LAX", "stops": ["Los Angeles", "Santa Monica", "Pasadena"], "distance_km": 54.2, "eta_minutes": 115},
    ]

    active_route_concurrency = {"count": 0}
    route_lock = asyncio.Lock()

    def _seed_initial_data() -> None:
        initial_shipments = [
            {
                "shipment_id": "SHP-1001",
                "tracking_number": "SR10000001",
                "tenant_id": "acme",
                "sender_name": "Acme Warehouse East",
                "recipient_name": "Alice Mercer",
                "origin_city": "Newark",
                "destination_city": "Boston",
                "destination_country": "US",
                "destination_postal_code": "02110",
                "weight_kg": 4.5,
                "service_level": "EXPRESS",
                "status": "DELIVERED",
                "driver_id": "DRV-101",
                "pod_recorded": True,
                "pod": {
                    "pod_id": "POD-1001",
                    "shipment_id": "SHP-1001",
                    "recipient_signature": "A.Mercer",
                    "signed_by": "Alice Mercer",
                    "latitude": 42.3601,
                    "longitude": -71.0589,
                    "captured_at": _utc_iso(base_now + timedelta(hours=6)),
                },
                "created_at": _utc_iso(base_now),
                "updated_at": _utc_iso(base_now + timedelta(hours=6)),
                "picked_up_at": base_now + timedelta(hours=1),
                "delivered_at": base_now + timedelta(hours=6),
                "current_hub": "HUB-NYC",
            },
            {
                "shipment_id": "SHP-1002",
                "tracking_number": "SR10000002",
                "tenant_id": "acme",
                "sender_name": "Acme Warehouse East",
                "recipient_name": "David Kim",
                "origin_city": "Chicago",
                "destination_city": "Detroit",
                "destination_country": "US",
                "destination_postal_code": "48201",
                "weight_kg": 12.0,
                "service_level": "STANDARD",
                "status": "IN_TRANSIT",
                "driver_id": "DRV-102",
                "pod_recorded": False,
                "pod": None,
                "created_at": _utc_iso(base_now + timedelta(minutes=15)),
                "updated_at": _utc_iso(base_now + timedelta(hours=2)),
                "picked_up_at": base_now + timedelta(hours=1),
                "delivered_at": None,
                "current_hub": "HUB-CHI",
            },
            {
                "shipment_id": "SHP-1003",
                "tracking_number": "SR10000003",
                "tenant_id": "globex",
                "sender_name": "Globex Logistics West",
                "recipient_name": "Sofia Rossi",
                "origin_city": "Los Angeles",
                "destination_city": "Toronto",
                "destination_country": "CA",
                "destination_postal_code": "M5V2T6",
                "weight_kg": 18.5,
                "service_level": "OVERNIGHT",
                "status": "CREATED",
                "driver_id": None,
                "pod_recorded": False,
                "pod": None,
                "created_at": _utc_iso(base_now + timedelta(minutes=30)),
                "updated_at": _utc_iso(base_now + timedelta(minutes=30)),
                "picked_up_at": base_now + timedelta(hours=2),
                "delivered_at": None,
                "current_hub": "HUB-LAX",
            },
            {
                "shipment_id": "SHP-1004",
                "tracking_number": "SR10000004",
                "tenant_id": "globex",
                "sender_name": "Globex Logistics West",
                "recipient_name": "Liam O'Connor",
                "origin_city": "Newark",
                "destination_city": "Philadelphia",
                "destination_country": "US",
                "destination_postal_code": "19103",
                "weight_kg": 2.2,
                "service_level": "STANDARD",
                "status": "OUT_FOR_DELIVERY",
                "driver_id": "DRV-101",
                "pod_recorded": False,
                "pod": None,
                "created_at": _utc_iso(base_now + timedelta(minutes=45)),
                "updated_at": _utc_iso(base_now + timedelta(hours=3)),
                "picked_up_at": base_now + timedelta(hours=1),
                "delivered_at": None,
                "current_hub": "HUB-NYC",
            },
            {
                "shipment_id": "SHP-1005",
                "tracking_number": "SR10000005",
                "tenant_id": "acme",
                "sender_name": "Acme Distribution",
                "recipient_name": "Nora Al-Mansoor",
                "origin_city": "Newark",
                "destination_city": "London",
                "destination_country": "GB",
                "destination_postal_code": "EC1A1BB",
                "weight_kg": 8.0,
                "service_level": "EXPRESS",
                "status": "PICKED_UP",
                "driver_id": "DRV-103",
                "pod_recorded": False,
                "pod": None,
                "created_at": _utc_iso(base_now + timedelta(hours=1)),
                "updated_at": _utc_iso(base_now + timedelta(hours=2)),
                "picked_up_at": base_now + timedelta(hours=1, minutes=30),
                "delivered_at": None,
                "current_hub": "HUB-NYC",
            },
        ]
        for s in initial_shipments:
            shipments[s["shipment_id"]] = s
            tracking_index[s["tracking_number"]] = s["shipment_id"]
            invoices[s["shipment_id"]] = {
                "invoice_id": f"INV-{s['shipment_id']}",
                "shipment_id": s["shipment_id"],
                "currency": "USD",
                "total_cents": int(1500 + s["weight_kg"] * 250),
                "status": "ISSUED",
            }

    _seed_initial_data()

    # Middleware: OpenTelemetry W3C traceparent extraction & root request span
    @app.middleware("http")
    async def otel_middleware(request: Request, call_next: Any) -> Any:
        ctx = extract(dict(request.headers))
        span_name = f"{request.method} {request.url.path}"
        with tracer.start_as_current_span(span_name, context=ctx) as span:
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.target", request.url.path)
            span_ctx = span.get_span_context()
            trace_id = f"{span_ctx.trace_id:032x}"
            request.state.trace_id = trace_id
            response = await call_next(request)
            span.set_attribute("http.status_code", response.status_code)
            if response.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR, f"HTTP {response.status_code}"))
            response.headers["X-Trace-Id"] = trace_id
            return response

    def _serialize_shipment(s: dict[str, Any]) -> dict[str, Any]:
        return {
            "shipment_id": s["shipment_id"],
            "tracking_number": s["tracking_number"],
            "tenant_id": s["tenant_id"],
            "sender_name": s["sender_name"],
            "recipient_name": s["recipient_name"],
            "origin_city": s["origin_city"],
            "destination_city": s["destination_city"],
            "destination_country": s["destination_country"],
            "destination_postal_code": s["destination_postal_code"],
            "weight_kg": s["weight_kg"],
            "service_level": s["service_level"],
            "status": s["status"],
            "driver_id": s["driver_id"],
            "pod_recorded": s["pod_recorded"],
            "pod": s["pod"],
            "created_at": s["created_at"],
            "updated_at": s["updated_at"],
        }

    def get_current_user(authorization: str | None = Header(default=None)) -> dict[str, str]:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid bearer token")
        token = authorization.split(" ", 1)[1].strip()
        user = _verify_token(token)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
        return user

    # -----------------------------------------------------------------------
    # Health & Telemetry
    # -----------------------------------------------------------------------

    @app.get("/health", tags=["System"])
    async def health() -> dict[str, Any]:
        return {"status": "ok", "service": "swiftroute-logistics-api", "api_version": app_version}

    @app.get("/_telemetry/traces/{trace_id}", tags=["Observability"])
    async def get_trace(trace_id: str) -> dict[str, Any]:
        spans = trace_store.get_trace(trace_id)
        return {"trace_id": trace_id, "span_count": len(spans), "spans": spans}

    # -----------------------------------------------------------------------
    # Authentication
    # -----------------------------------------------------------------------

    @app.post("/api/v1/auth/login", response_model=LoginResponse, tags=["Auth"])
    async def login(payload: LoginRequest) -> LoginResponse:
        user = users.get(payload.email)
        if not user or user["password"] != payload.password:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        token = _issue_token(user)
        return LoginResponse(
            access_token=token,
            role=user["role"],
            tenant_id=user["tenant_id"],
            email=user["email"],
        )

    @app.get("/api/v1/auth/me", response_model=UserProfile, tags=["Auth"])
    async def auth_me(user: dict[str, str] = Depends(get_current_user)) -> UserProfile:
        return UserProfile(**user)

    # -----------------------------------------------------------------------
    # Shipments CRUD, Pagination, Sorting, Filtering, Idempotency, Versioning
    # -----------------------------------------------------------------------

    @app.post("/api/v1/shipments", response_model=ShipmentResponse, status_code=201, tags=["Shipments"])
    async def create_shipment(
        payload: ShipmentCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        # DEF-10: Invalid payload acceptance (negative weight / empty postal code)
        if not cfg.def10_invalid_payload_acceptance:
            if payload.weight_kg <= 0:
                raise HTTPException(status_code=422, detail="weight_kg must be greater than 0")
            if not payload.destination_postal_code.strip():
                raise HTTPException(status_code=422, detail="destination_postal_code must not be empty")

        # DEF-03: Duplicate shipment creation on repeated Idempotency-Key
        if idempotency_key and not cfg.def03_duplicate_shipment_idempotency:
            existing_id = idempotency_store.get(f"{user['tenant_id']}:{idempotency_key}")
            if existing_id and existing_id in shipments:
                return _serialize_shipment(shipments[existing_id])

        now = datetime.now(timezone.utc)
        shipment_id = f"SHP-{uuid.uuid4().hex[:8].upper()}"
        tracking_number = f"SR{secrets.randbelow(90000000) + 10000000}"
        record = {
            "shipment_id": shipment_id,
            "tracking_number": tracking_number,
            "tenant_id": user["tenant_id"],
            "sender_name": payload.sender_name,
            "recipient_name": payload.recipient_name,
            "origin_city": payload.origin_city,
            "destination_city": payload.destination_city,
            "destination_country": payload.destination_country.upper(),
            "destination_postal_code": payload.destination_postal_code,
            "weight_kg": payload.weight_kg,
            "service_level": payload.service_level,
            "status": "CREATED",
            "driver_id": None,
            "pod_recorded": False,
            "pod": None,
            "created_at": _utc_iso(now),
            "updated_at": _utc_iso(now),
            "picked_up_at": now + timedelta(minutes=30),
            "delivered_at": None,
            "current_hub": "HUB-NYC",
        }
        shipments[shipment_id] = record
        tracking_index[tracking_number] = shipment_id
        invoices[shipment_id] = {
            "invoice_id": f"INV-{shipment_id}",
            "shipment_id": shipment_id,
            "currency": "USD",
            "total_cents": int(1500 + max(0.0, payload.weight_kg) * 250),
            "status": "ISSUED",
        }
        if idempotency_key:
            idempotency_store[f"{user['tenant_id']}:{idempotency_key}"] = shipment_id

        with tracer.start_as_current_span("db.shipments.insert") as sp:
            sp.set_attribute("shipment.id", shipment_id)
        return _serialize_shipment(record)

    @app.get("/api/v1/shipments", response_model=ShipmentListResponse, tags=["Shipments"])
    async def list_shipments(
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=10, ge=1, le=100),
        status_filter: str | None = Query(default=None, alias="status"),
        destination_country: str | None = Query(default=None),
        sort: str = Query(default="created_at", pattern="^(created_at|weight_kg|shipment_id)$"),
        order: str = Query(default="asc", pattern="^(asc|desc)$"),
        x_api_version: str | None = Header(default="2026-01", alias="X-API-Version"),
        user: dict[str, str] = Depends(get_current_user),
    ) -> ShipmentListResponse:
        # DEF-07: API version incompatibility
        if x_api_version and x_api_version not in ("2026-01", "2025-01"):
            raise HTTPException(status_code=400, detail=f"Unsupported X-API-Version: {x_api_version}")
        if x_api_version == "2025-01" and cfg.def07_api_version_incompatibility:
            raise HTTPException(status_code=500, detail="KeyError: legacy serializer 'v2025_shipment_schema' missing")

        items = list(shipments.values())
        if user["role"] == "customer" and not cfg.def09_missing_authorization_bola_bfla:
            items = [s for s in items if s["tenant_id"] == user["tenant_id"]]

        # DEF-13: Broken filtering
        if status_filter:
            if not cfg.def13_broken_filtering:
                items = [s for s in items if s["status"] == status_filter]
        if destination_country:
            items = [s for s in items if s["destination_country"].upper() == destination_country.upper()]

        total = len(items)

        # DEF-12: Incorrect pagination & sorting
        if cfg.def12_incorrect_pagination_sorting:
            # Ignores sort order and miscalculates page offset & total_pages
            sliced = items[:limit]
            total_pages = max(1, total)
        else:
            reverse = order == "desc"
            items.sort(key=lambda x: x[sort], reverse=reverse)
            start = (page - 1) * limit
            sliced = items[start : start + limit]
            total_pages = max(1, math.ceil(total / limit))

        return ShipmentListResponse(
            items=[ShipmentResponse(**_serialize_shipment(s)) for s in sliced],
            page=page,
            limit=limit,
            total=total,
            total_pages=total_pages,
        )

    @app.get("/api/v1/shipments/{shipment_id}", response_model=ShipmentResponse, tags=["Shipments"])
    async def get_shipment(
        shipment_id: str,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        s = shipments.get(shipment_id)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        # DEF-09: Missing authorization (BOLA / cross-tenant IDOR)
        if user["role"] == "customer" and s["tenant_id"] != user["tenant_id"]:
            if not cfg.def09_missing_authorization_bola_bfla:
                raise HTTPException(status_code=403, detail="Forbidden: shipment belongs to another tenant")
        return _serialize_shipment(s)

    @app.patch("/api/v1/shipments/{shipment_id}", response_model=ShipmentResponse, tags=["Shipments"])
    async def update_shipment(
        shipment_id: str,
        payload: ShipmentUpdate,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        s = shipments.get(shipment_id)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        if user["role"] == "customer" and s["tenant_id"] != user["tenant_id"]:
            if not cfg.def09_missing_authorization_bola_bfla:
                raise HTTPException(status_code=403, detail="Forbidden: cannot modify another tenant's shipment")
        if payload.recipient_name is not None:
            s["recipient_name"] = payload.recipient_name
        if payload.destination_city is not None:
            s["destination_city"] = payload.destination_city
        if payload.service_level is not None:
            s["service_level"] = payload.service_level
        s["updated_at"] = _utc_iso(datetime.now(timezone.utc))
        return _serialize_shipment(s)

    @app.delete("/api/v1/shipments/{shipment_id}", status_code=204, tags=["Shipments"])
    async def delete_shipment(
        shipment_id: str,
        user: dict[str, str] = Depends(get_current_user),
    ) -> None:
        if user["role"] not in ("admin", "dispatcher"):
            raise HTTPException(status_code=403, detail="Forbidden: only admin or dispatcher may delete shipments")
        s = shipments.pop(shipment_id, None)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        tracking_index.pop(s["tracking_number"], None)
        return None

    # -----------------------------------------------------------------------
    # Package Tracking & Delivery Timestamps
    # -----------------------------------------------------------------------

    @app.get("/api/v1/tracking/{tracking_number}", response_model=TrackingResponse, tags=["Tracking"])
    async def track_package(tracking_number: str) -> Any:
        shipment_id = tracking_index.get(tracking_number)
        if not shipment_id or shipment_id not in shipments:
            raise HTTPException(status_code=404, detail="Tracking number not found")
        s = shipments[shipment_id]
        picked_up_dt: datetime = s["picked_up_at"]
        est_dt: datetime = picked_up_dt + timedelta(hours=24)
        delivered_dt: datetime | None = s["delivered_at"]

        # DEF-01: UTC vs local timezone inconsistency (naive local -05:00 makes delivered < picked_up!)
        if cfg.def01_timezone_inconsistency:
            picked_up_str = _utc_iso(picked_up_dt)
            local_shifted_est = (picked_up_dt - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S")
            est_str = local_shifted_est
            delivered_str = (
                (picked_up_dt - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")
                if delivered_dt
                else None
            )
        else:
            picked_up_str = _utc_iso(picked_up_dt)
            est_str = _utc_iso(est_dt)
            delivered_str = _utc_iso(delivered_dt) if delivered_dt else None

        body: dict[str, Any] = {
            "tracking_number": s["tracking_number"],
            "shipment_id": s["shipment_id"],
            "status": s["status"],
            "current_hub": s["current_hub"],
            "weight_kg": s["weight_kg"],
            "picked_up_at": picked_up_str,
            "estimated_delivery_at": est_str,
            "delivered_at": delivered_str,
            "events": [
                {"status": "CREATED", "hub": s["current_hub"], "timestamp": s["created_at"]},
                {"status": s["status"], "hub": s["current_hub"], "timestamp": s["updated_at"]},
            ],
        }

        # DEF-14: Response schema contract mismatch (weight_kg as string, missing required current_hub)
        if cfg.def14_response_schema_mismatch:
            body["weight_kg"] = str(s["weight_kg"])
            body.pop("current_hub", None)
            return JSONResponse(status_code=200, content=body)

        return TrackingResponse(**body)

    # -----------------------------------------------------------------------
    # Delivery Status Transitions
    # -----------------------------------------------------------------------

    @app.post("/api/v1/shipments/{shipment_id}/status", response_model=ShipmentResponse, tags=["Delivery Status"])
    async def update_delivery_status(
        shipment_id: str,
        payload: StatusUpdateRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        s = shipments.get(shipment_id)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        current = s["status"]
        allowed = VALID_TRANSITIONS.get(current, set())

        # DEF-02: Invalid delivery status transitions allowed
        if payload.new_status not in allowed and not cfg.def02_invalid_status_transition:
            raise HTTPException(
                status_code=409,
                detail=f"Invalid delivery status transition: {current} -> {payload.new_status}",
            )
        s["status"] = payload.new_status
        s["current_hub"] = payload.hub_code
        now = datetime.now(timezone.utc)
        s["updated_at"] = _utc_iso(now)
        if payload.new_status == "DELIVERED":
            s["delivered_at"] = now
        return _serialize_shipment(s)

    # -----------------------------------------------------------------------
    # Driver Assignment & Route Management
    # -----------------------------------------------------------------------

    @app.get("/api/v1/drivers", tags=["Drivers"])
    async def list_drivers(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
        return {"drivers": drivers, "total": len(drivers)}

    @app.post("/api/v1/shipments/{shipment_id}/assign-driver", response_model=ShipmentResponse, tags=["Drivers"])
    async def assign_driver(
        shipment_id: str,
        payload: DriverAssignRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        # DEF-09: Missing role authorization (BFLA — customer can assign drivers)
        if user["role"] not in ("dispatcher", "admin") and not cfg.def09_missing_authorization_bola_bfla:
            raise HTTPException(status_code=403, detail="Forbidden: dispatcher or admin role required")
        s = shipments.get(shipment_id)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        if not any(d["driver_id"] == payload.driver_id for d in drivers):
            raise HTTPException(status_code=404, detail="Driver not found")
        s["driver_id"] = payload.driver_id
        s["updated_at"] = _utc_iso(datetime.now(timezone.utc))
        return _serialize_shipment(s)

    @app.get("/api/v1/routes", tags=["Routes"])
    async def list_routes() -> dict[str, Any]:
        # DEF-15: Performance degradation under controlled concurrent load
        if cfg.def15_performance_degradation_under_load:
            active_route_concurrency["count"] += 1
            try:
                concurrent = active_route_concurrency["count"]
                if concurrent >= 2:
                    with tracer.start_as_current_span("db.routes.lock_contention") as sp:
                        sp.set_attribute("concurrency", concurrent)
                        async with route_lock:
                            await asyncio.sleep(0.28)
                else:
                    await asyncio.sleep(0.03)
            finally:
                active_route_concurrency["count"] -= 1
        return {"routes": routes, "total": len(routes)}

    @app.post("/api/v1/routes/optimize", tags=["Routes"])
    async def optimize_route(
        payload: RouteOptimizeRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        if payload.hub_code not in HUB_GEOFENCES:
            raise HTTPException(status_code=404, detail="Unknown hub_code")
        ordered = sorted(payload.stops)
        return {
            "hub_code": payload.hub_code,
            "optimized_stops": ordered,
            "estimated_distance_km": round(len(ordered) * 11.4, 2),
            "estimated_minutes": len(ordered) * 22,
        }

    # -----------------------------------------------------------------------
    # Geofencing & Address Validation
    # -----------------------------------------------------------------------

    @app.post("/api/v1/geofences/check", response_model=GeofenceCheckResponse, tags=["Geofencing"])
    async def check_geofence(payload: GeofenceCheckRequest) -> GeofenceCheckResponse:
        hub = HUB_GEOFENCES.get(payload.hub_code)
        if not hub:
            raise HTTPException(status_code=404, detail="Hub geofence not found")
        distance = _haversine_km(hub["lat"], hub["lon"], payload.latitude, payload.longitude)

        # DEF-06: Geofencing boundary failure (wrong sign/boundary check marks distant west coordinates inside)
        if cfg.def06_geofencing_boundary_failure:
            inside = (distance <= hub["radius_km"]) or (payload.longitude < 0 and distance > hub["radius_km"])
        else:
            inside = distance <= hub["radius_km"]

        return GeofenceCheckResponse(
            hub_code=payload.hub_code,
            distance_km=distance,
            radius_km=hub["radius_km"],
            inside_zone=inside,
        )

    @app.post("/api/v1/addresses/validate", response_model=AddressValidateResponse, tags=["Addresses"])
    async def validate_address(payload: AddressValidateRequest) -> AddressValidateResponse:
        errors: list[str] = []
        if len(payload.street.strip()) < 3:
            errors.append("Street address is too short")
        if len(payload.city.strip()) < 2:
            errors.append("City is required")
        postal = payload.postal_code.strip().upper()
        if payload.country.upper() == "US":
            if not (len(postal) == 5 and postal.isdigit()):
                errors.append("US postal_code must be 5 digits")
        elif len(postal) < 3:
            errors.append("postal_code is invalid")
        return AddressValidateResponse(
            valid=len(errors) == 0,
            normalized_postal_code=postal if not errors else None,
            errors=errors,
        )

    # -----------------------------------------------------------------------
    # Billing
    # -----------------------------------------------------------------------

    @app.post("/api/v1/billing/quote", response_model=BillingQuoteResponse, tags=["Billing"])
    async def calculate_billing_quote(payload: BillingQuoteRequest) -> BillingQuoteResponse:
        base_map = {"STANDARD": 1200, "EXPRESS": 2400, "OVERNIGHT": 4500}
        base_rate = base_map[payload.service_level]
        weight_surcharge = int(round(payload.weight_kg * 250))
        is_intl = payload.origin_country.upper() != payload.destination_country.upper()
        intl_surcharge = 3000 if is_intl else 0
        fuel_surcharge = int(round((base_rate + weight_surcharge) * 0.08))
        expected_total = base_rate + weight_surcharge + intl_surcharge + fuel_surcharge

        # DEF-05: Incorrect billing calculation (double-counts weight & drops international surcharge)
        if cfg.def05_incorrect_billing_calculation and (payload.weight_kg >= 5.0 or is_intl):
            total_cents = base_rate + (weight_surcharge * 2) - intl_surcharge
        else:
            total_cents = expected_total

        return BillingQuoteResponse(
            currency="USD",
            base_rate_cents=base_rate,
            weight_surcharge_cents=weight_surcharge,
            international_surcharge_cents=intl_surcharge,
            fuel_surcharge_cents=fuel_surcharge,
            total_cents=total_cents,
        )

    @app.get("/api/v1/billing/invoices/{shipment_id}", tags=["Billing"])
    async def get_invoice(
        shipment_id: str,
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        inv = invoices.get(shipment_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        s = shipments.get(shipment_id)
        if s and user["role"] == "customer" and s["tenant_id"] != user["tenant_id"]:
            if not cfg.def09_missing_authorization_bola_bfla:
                raise HTTPException(status_code=403, detail="Forbidden: invoice belongs to another tenant")
        return inv

    # -----------------------------------------------------------------------
    # Proof of Delivery (POD)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/shipments/{shipment_id}/pod", response_model=PodRecord, status_code=201, tags=["Proof of Delivery"])
    async def record_pod(
        shipment_id: str,
        payload: PodCreateRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> PodRecord:
        s = shipments.get(shipment_id)
        if not s:
            raise HTTPException(status_code=404, detail="Shipment not found")
        pod = {
            "pod_id": f"POD-{uuid.uuid4().hex[:8].upper()}",
            "shipment_id": shipment_id,
            "recipient_signature": payload.recipient_signature,
            "signed_by": payload.signed_by,
            "latitude": payload.latitude,
            "longitude": payload.longitude,
            "captured_at": _utc_iso(datetime.now(timezone.utc)),
        }
        # DEF-11: Data persistence failure (returns 201 Created, fails to persist onto shipment)
        with tracer.start_as_current_span("db.pod.insert") as sp:
            sp.set_attribute("shipment.id", shipment_id)
            if cfg.def11_pod_data_persistence_failure:
                sp.set_status(Status(StatusCode.ERROR, "Write-behind cache dropped POD commit"))
            else:
                s["pod_recorded"] = True
                s["pod"] = pod
                s["updated_at"] = pod["captured_at"]
        return PodRecord(**pod)

    # -----------------------------------------------------------------------
    # Customer Notifications
    # -----------------------------------------------------------------------

    @app.post("/api/v1/notifications/dispatch", response_model=NotificationRecord, tags=["Notifications"])
    async def dispatch_notification(
        payload: NotificationDispatchRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> NotificationRecord:
        if payload.shipment_id not in shipments:
            raise HTTPException(status_code=404, detail="Shipment not found")
        rec = {
            "notification_id": f"NTF-{uuid.uuid4().hex[:8].upper()}",
            "shipment_id": payload.shipment_id,
            "channel": payload.channel,
            "recipient": payload.recipient,
            "message": payload.message,
            "status": "QUEUED",
            "dispatched_at": _utc_iso(datetime.now(timezone.utc)),
        }
        # DEF-04: Missing downstream record despite 200 OK + OTel downstream span error
        with tracer.start_as_current_span("downstream.notification_store.write") as sp:
            sp.set_attribute("notification.id", rec["notification_id"])
            sp.set_attribute("notification.channel", payload.channel)
            if cfg.def04_missing_downstream_notification:
                sp.set_status(Status(StatusCode.ERROR, "Notification broker timeout: record dropped"))
                sp.add_event("downstream_write_failed", {"reason": "broker_queue_unavailable"})
            else:
                notifications.append(rec)
        return NotificationRecord(**rec)

    @app.get("/api/v1/notifications", tags=["Notifications"])
    async def list_notifications(
        shipment_id: str | None = Query(default=None),
        user: dict[str, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        filtered = notifications
        if shipment_id:
            filtered = [n for n in notifications if n["shipment_id"] == shipment_id]
        return {"notifications": filtered, "total": len(filtered)}

    # -----------------------------------------------------------------------
    # International Shipments & Customs (+ v2 Gateway Migration Parity)
    # -----------------------------------------------------------------------

    @app.post(
        "/api/v1/international/customs",
        response_model=CustomsClearanceResponse,
        status_code=201,
        tags=["International"],
    )
    async def create_customs_clearance(
        payload: CustomsClearanceRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> Any:
        if payload.shipment_id not in shipments:
            raise HTTPException(status_code=404, detail="Shipment not found")
        duty_rate = 0.12 if payload.destination_country.upper() in ("GB", "DE", "FR") else 0.08
        duty_cents = int(round(payload.declared_value_cents * duty_rate))
        clearance = {
            "clearance_id": f"CUS-{uuid.uuid4().hex[:8].upper()}",
            "shipment_id": payload.shipment_id,
            "hs_code": payload.hs_code,
            "declared_value_cents": payload.declared_value_cents,
            "customs_duty_cents": duty_cents,
            "currency": "USD",
            "clearance_status": "CLEARED",
        }
        customs_records[clearance["clearance_id"]] = clearance

        # DEF-08: Response parity failure in v2 migration gateway
        if is_v2 and cfg.def08_migration_response_parity:
            return JSONResponse(
                status_code=200,
                content={
                    "clearance_id": clearance["clearance_id"],
                    "shipment_id": clearance["shipment_id"],
                    "hs_code": clearance["hs_code"],
                    "declared_value": round(payload.declared_value_cents / 100.0, 2),
                    "duty_amount": round(duty_cents / 100.0, 2),
                    "currency": "usd",
                    "clearance_status": "APPROVED",
                },
            )
        return CustomsClearanceResponse(**clearance)

    # Also expose a v2 migration mirror endpoint on the seeded server for single-server parity checks
    @app.post("/api/v2/international/customs", status_code=201, tags=["Migration Gateway"])
    async def create_customs_clearance_v2(
        payload: CustomsClearanceRequest,
        user: dict[str, str] = Depends(get_current_user),
    ) -> Any:
        if payload.shipment_id not in shipments:
            raise HTTPException(status_code=404, detail="Shipment not found")
        duty_rate = 0.12 if payload.destination_country.upper() in ("GB", "DE", "FR") else 0.08
        duty_cents = int(round(payload.declared_value_cents * duty_rate))
        clearance_id = f"CUS-{uuid.uuid4().hex[:8].upper()}"
        if cfg.def08_migration_response_parity:
            return JSONResponse(
                status_code=200,
                content={
                    "clearance_id": clearance_id,
                    "shipment_id": payload.shipment_id,
                    "hs_code": payload.hs_code,
                    "declared_value": round(payload.declared_value_cents / 100.0, 2),
                    "duty_amount": round(duty_cents / 100.0, 2),
                    "currency": "usd",
                    "clearance_status": "APPROVED",
                },
            )
        return CustomsClearanceResponse(
            clearance_id=clearance_id,
            shipment_id=payload.shipment_id,
            hs_code=payload.hs_code,
            declared_value_cents=payload.declared_value_cents,
            customs_duty_cents=duty_cents,
            currency="USD",
            clearance_status="CLEARED",
        )

    # In V2_MIGRATION mode, intentionally alter OpenAPI schema for /api/v1/addresses/validate
    # by making a previously optional field required or removing a legacy route to demonstrate oasdiff
    if is_v2:
        # Remove /api/v1/drivers from v2 to demonstrate breaking endpoint removal in oasdiff
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", "") != "/api/v1/drivers"
        ]

    return app


app = create_app()
