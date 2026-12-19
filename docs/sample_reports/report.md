# API Quality & Performance Engineering Report — `run_1c00e49d64`

## Executive Summary

| Metric | Value |
|---|---|
| Target | `http://127.0.0.1:8210` (benchmark-seeded) |
| Mode / Provider | `exploratory` / `deterministic` (`deterministic`) |
| Status | `completed` |
| Endpoints Discovered / Tested | 23 / 21 (91.3%) |
| Confirmed / Suspected Defects | **21** / 0 |
| Pass Rate | 83.2% (109 passed / 22 failed) |
| Total Requests (Duplicates) | 95 (5) |
| Execution Time | 6.07s |
| Estimated AI Cost | \$0.0000 (0 tokens) |

## Defect Findings

### BUG-F6CB923B: Performance SLO Breach Under Controlled Load on GET /api/v1/routes
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/routes` | **Environment:** `benchmark-seeded` | **Trace ID:** `9612d9775aca0584786982d9db10ca97`
- **Expected Result:** Controlled concurrent P95 latency <= 150.0ms (4 concurrent requests)
- **Actual Result:** P95=903.0ms (latencies=[76.2, 336.3, 592.7, 903.0])
- **Business Impact:** Endpoint latency degrades sharply under controlled concurrent load, breaching P95 SLO thresholds.
- **Suggested Investigation:** Profile lock contention, database connection pooling, and N+1 queries using OpenTelemetry spans and k6 load tests.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/routes with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'controlled_load_p95_slo'.
3. Confirm actual behavior (P95=903.0ms (latencies=[76.2, 336.3, 592.7, 903.0])) violates expected contract (Controlled concurrent P95 latency <= 150.0ms (4 concurrent requests)).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/routes",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-9612d9775aca0584786982d9db10ca97-216140fad9deea87-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 592.71,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "401",
    "content-type": "application/json",
    "x-trace-id": "9612d9775aca0584786982d9db10ca97"
  },
  "body": {
    "routes": [
      {
        "route_id": "RT-NE-01",
        "hub_code": "HUB-NYC",
        "stops": [
          "Newark",
          "Jersey City",
          "Manhattan"
        ],
        "distance_km": 42.5,
        "eta_minutes": 95
      },
      {
        "route_id": "RT-MW-01",
        "hub_code": "HUB-CHI",
        "stops": [
          "Chicago",
          "Evanston",
          "Skokie"
        ],
        "distance_km": 38.0,
        "eta_minutes": 80
      },
      {
        "route_id": "RT-WC-01",
        "hub_code": "HUB-LAX",
        "stops": [
          "Los Angeles",
          "Santa Monica",
          "Pasadena"
        ],
        "distance_km": 54.2,
        "eta_minutes": 115
      }
    ],
    "total": 3
  }
}
```

### BUG-34C07661: Response Contract Violates OpenAPI Schema on GET /api/v1/tracking/{tracking_number}
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/tracking/{tracking_number}` | **Environment:** `benchmark-seeded` | **Trace ID:** `adf003021836b568f513073612864b56`
- **Expected Result:** Response conforms strictly to declared OpenAPI response schema
- **Actual Result:** Schema violations (2): <root>: 'current_hub' is a required property; weight_kg: '4.5' is not of type 'number'
- **Business Impact:** Response payload violates published OpenAPI schema types or omits required fields, breaking typed SDKs and client deserializers.
- **Suggested Investigation:** Validate response models against OpenAPI schema contracts in CI (Schemathesis) and avoid unvalidated raw JSON responses.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/tracking/SR10000001 with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'response_schema_contract'.
3. Confirm actual behavior (Schema violations (2): <root>: 'current_hub' is a required property; weight_kg: '4.5' is not of type 'number') violates expected contract (Response conforms strictly to declared OpenAPI response schema).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/tracking/SR10000001",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-adf003021836b568f513073612864b56-df9fff4121bf531c-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.09,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "376",
    "content-type": "application/json",
    "x-trace-id": "adf003021836b568f513073612864b56"
  },
  "body": {
    "tracking_number": "SR10000001",
    "shipment_id": "SHP-1001",
    "status": "IN_TRANSIT",
    "weight_kg": "4.5",
    "picked_up_at": "2026-12-18T13:00:00Z",
    "estimated_delivery_at": "2026-12-18T08:00:00",
    "delivered_at": "2026-12-18T11:00:00",
    "events": [
      {
        "status": "CREATED",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-18T12:00:00Z"
      },
      {
        "status": "IN_TRANSIT",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-19T22:13:59Z"
      }
    ]
  }
}
```

### BUG-4845D10D: UTC vs Local Timezone Inconsistency on GET /api/v1/tracking/{tracking_number}
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/tracking/{tracking_number}` | **Environment:** `benchmark-seeded` | **Trace ID:** `adf003021836b568f513073612864b56`
- **Expected Result:** All ISO-8601 timestamp fields include explicit UTC/timezone designator (e.g., 'Z')
- **Actual Result:** Timezone-naive timestamp fields: estimated_delivery_at=2026-12-18T08:00:00, delivered_at=2026-12-18T11:00:00
- **Business Impact:** Timezone-naive or offset-shifted timestamps break SLA calculations, customer ETA displays, and cross-region audit logs.
- **Suggested Investigation:** Standardize all API datetime serialization to timezone-aware UTC ISO-8601 ('Z') and enforce chronological invariants in unit tests.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/tracking/SR10000001 with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'timestamp_utc_timezone_format'.
3. Confirm actual behavior (Timezone-naive timestamp fields: estimated_delivery_at=2026-12-18T08:00:00, delivered_at=2026-12-18T11:00:00) violates expected contract (All ISO-8601 timestamp fields include explicit UTC/timezone designator (e.g., 'Z')).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/tracking/SR10000001",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-adf003021836b568f513073612864b56-df9fff4121bf531c-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.09,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "376",
    "content-type": "application/json",
    "x-trace-id": "adf003021836b568f513073612864b56"
  },
  "body": {
    "tracking_number": "SR10000001",
    "shipment_id": "SHP-1001",
    "status": "IN_TRANSIT",
    "weight_kg": "4.5",
    "picked_up_at": "2026-12-18T13:00:00Z",
    "estimated_delivery_at": "2026-12-18T08:00:00",
    "delivered_at": "2026-12-18T11:00:00",
    "events": [
      {
        "status": "CREATED",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-18T12:00:00Z"
      },
      {
        "status": "IN_TRANSIT",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-19T22:13:59Z"
      }
    ]
  }
}
```

### BUG-8239BD48: UTC vs Local Timezone Inconsistency on GET /api/v1/tracking/{tracking_number}
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/tracking/{tracking_number}` | **Environment:** `benchmark-seeded` | **Trace ID:** `adf003021836b568f513073612864b56`
- **Expected Result:** estimated_delivery_at >= picked_up_at
- **Actual Result:** picked_up_at=2026-12-18T13:00:00Z, estimated_delivery_at=2026-12-18T08:00:00
- **Business Impact:** Timezone-naive or offset-shifted timestamps break SLA calculations, customer ETA displays, and cross-region audit logs.
- **Suggested Investigation:** Standardize all API datetime serialization to timezone-aware UTC ISO-8601 ('Z') and enforce chronological invariants in unit tests.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/tracking/SR10000001 with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'timestamp_order_estimated_delivery_at'.
3. Confirm actual behavior (picked_up_at=2026-12-18T13:00:00Z, estimated_delivery_at=2026-12-18T08:00:00) violates expected contract (estimated_delivery_at >= picked_up_at).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/tracking/SR10000001",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-adf003021836b568f513073612864b56-df9fff4121bf531c-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.09,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "376",
    "content-type": "application/json",
    "x-trace-id": "adf003021836b568f513073612864b56"
  },
  "body": {
    "tracking_number": "SR10000001",
    "shipment_id": "SHP-1001",
    "status": "IN_TRANSIT",
    "weight_kg": "4.5",
    "picked_up_at": "2026-12-18T13:00:00Z",
    "estimated_delivery_at": "2026-12-18T08:00:00",
    "delivered_at": "2026-12-18T11:00:00",
    "events": [
      {
        "status": "CREATED",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-18T12:00:00Z"
      },
      {
        "status": "IN_TRANSIT",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-19T22:13:59Z"
      }
    ]
  }
}
```

### BUG-C127AC98: UTC vs Local Timezone Inconsistency on GET /api/v1/tracking/{tracking_number}
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/tracking/{tracking_number}` | **Environment:** `benchmark-seeded` | **Trace ID:** `adf003021836b568f513073612864b56`
- **Expected Result:** delivered_at >= picked_up_at
- **Actual Result:** picked_up_at=2026-12-18T13:00:00Z, delivered_at=2026-12-18T11:00:00
- **Business Impact:** Timezone-naive or offset-shifted timestamps break SLA calculations, customer ETA displays, and cross-region audit logs.
- **Suggested Investigation:** Standardize all API datetime serialization to timezone-aware UTC ISO-8601 ('Z') and enforce chronological invariants in unit tests.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/tracking/SR10000001 with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'timestamp_order_delivered_at'.
3. Confirm actual behavior (picked_up_at=2026-12-18T13:00:00Z, delivered_at=2026-12-18T11:00:00) violates expected contract (delivered_at >= picked_up_at).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/tracking/SR10000001",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-adf003021836b568f513073612864b56-df9fff4121bf531c-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.09,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "376",
    "content-type": "application/json",
    "x-trace-id": "adf003021836b568f513073612864b56"
  },
  "body": {
    "tracking_number": "SR10000001",
    "shipment_id": "SHP-1001",
    "status": "IN_TRANSIT",
    "weight_kg": "4.5",
    "picked_up_at": "2026-12-18T13:00:00Z",
    "estimated_delivery_at": "2026-12-18T08:00:00",
    "delivered_at": "2026-12-18T11:00:00",
    "events": [
      {
        "status": "CREATED",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-18T12:00:00Z"
      },
      {
        "status": "IN_TRANSIT",
        "hub": "HUB-NYC",
        "timestamp": "2026-12-19T22:13:59Z"
      }
    ]
  }
}
```

### BUG-3E41BA6C: Silent Downstream Failure Behind HTTP 2xx (OTel Trace Error) on POST /api/v1/shipments/{shipment_id}/pod
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments/{shipment_id}/pod` | **Environment:** `benchmark-seeded` | **Trace ID:** `74a30e27ae004c35367f83818be2f861`
- **Expected Result:** HTTP 2xx must not mask failed downstream service/database spans
- **Actual Result:** HTTP 201 returned while OTel trace 74a30e27ae004c35367f83818be2f861 recorded ERROR spans: db.pod.insert (Write-behind cache dropped POD commit)
- **Business Impact:** API returns HTTP 2xx while downstream persistence or messaging fails silently, causing lost customer alerts and broken audit trails.
- **Suggested Investigation:** Inspect correlated OpenTelemetry error spans, propagate downstream commit failures or implement a transactional outbox pattern.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments/SHP-1001/pod with the sanitized request payload.
2. Observe HTTP 201 response and evaluate 'otel_downstream_trace_health'.
3. Confirm actual behavior (HTTP 201 returned while OTel trace 74a30e27ae004c35367f83818be2f861 recorded ERROR spans: db.pod.insert (Write-behind cache dropped POD commit)) violates expected contract (HTTP 2xx must not mask failed downstream service/database spans).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments/SHP-1001/pod",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-74a30e27ae004c35367f83818be2f861-6a2883d32461b7ac-01"
  },
  "body": {
    "recipient_signature": "qa.synthetic@example.test",
    "signed_by": "Synthetic QA User",
    "latitude": 40.72,
    "longitude": -74.01
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 201,
  "latency_ms": 10.12,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "205",
    "content-type": "application/json",
    "x-trace-id": "74a30e27ae004c35367f83818be2f861"
  },
  "body": {
    "pod_id": "POD-CCF921D6",
    "shipment_id": "SHP-1001",
    "recipient_signature": "qa.synthetic@example.test",
    "signed_by": "Synthetic QA User",
    "latitude": 40.72,
    "longitude": -74.01,
    "captured_at": "2026-12-19T22:14:01Z"
  }
}
```

### BUG-3105BAA3: Validation Failure (http_status_code) on POST /api/v2/international/customs
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v2/international/customs` | **Environment:** `benchmark-seeded` | **Trace ID:** `0280ccbaa5ea1f850ea26a03066858fc`
- **Expected Result:** HTTP status in [201]
- **Actual Result:** HTTP 200
- **Business Impact:** API contract or invariant failure on POST /api/v2/international/customs degrades client reliability and data integrity.
- **Suggested Investigation:** Reproduce POST /api/v2/international/customs with the captured sanitized payload and inspect server handler validation and serialization.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v2/international/customs with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 200) violates expected contract (HTTP status in [201]).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v2/international/customs",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-0280ccbaa5ea1f850ea26a03066858fc-d12b46f284c474fd-01"
  },
  "body": {
    "shipment_id": "SHP-1001",
    "hs_code": "847130",
    "declared_value_cents": 100,
    "destination_country": "GB"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 14.43,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "162",
    "content-type": "application/json",
    "x-trace-id": "0280ccbaa5ea1f850ea26a03066858fc"
  },
  "body": {
    "clearance_id": "CUS-C57B1C31",
    "shipment_id": "SHP-1001",
    "hs_code": "847130",
    "declared_value": 1.0,
    "duty_amount": 0.12,
    "currency": "usd",
    "clearance_status": "APPROVED"
  }
}
```

### BUG-6261AC33: Billing Quote Line-Item Calculation Mismatch on POST /api/v1/billing/quote
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/billing/quote` | **Environment:** `benchmark-seeded` | **Trace ID:** `a69146253b0a6f909f09c574408ed431`
- **Expected Result:** total_cents == sum(base_rate_cents(1200) + weight_surcharge_cents(2625) + international_surcharge_cents(0) + fuel_surcharge_cents(306)) == 4131
- **Actual Result:** total_cents == 6450
- **Business Impact:** Incorrect financial total calculations lead to direct revenue leakage or customer overbilling disputes.
- **Suggested Investigation:** Reconcile total_cents deterministically as the exact integer sum of all minor-unit line items and add property-based billing tests.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/billing/quote with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'billing_line_item_arithmetic'.
3. Confirm actual behavior (total_cents == 6450) violates expected contract (total_cents == sum(base_rate_cents(1200) + weight_surcharge_cents(2625) + international_surcharge_cents(0) + fuel_surcharge_cents(306)) == 4131).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/billing/quote",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-a69146253b0a6f909f09c574408ed431-e2f10360be46e1fd-01"
  },
  "body": {
    "weight_kg": 10.5,
    "origin_country": "US",
    "destination_country": "US",
    "service_level": "STANDARD"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 9.59,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:14:00 GMT",
    "server": "uvicorn",
    "content-length": "151",
    "content-type": "application/json",
    "x-trace-id": "a69146253b0a6f909f09c574408ed431"
  },
  "body": {
    "currency": "USD",
    "base_rate_cents": 1200,
    "weight_surcharge_cents": 2625,
    "international_surcharge_cents": 0,
    "fuel_surcharge_cents": 306,
    "total_cents": 6450
  }
}
```

### BUG-614BAFB1: Gateway Migration Response Parity Mismatch on POST /api/v2/international/customs
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v2/international/customs` | **Environment:** `benchmark-seeded` | **Trace ID:** `b2ecc03e727b6f15651e649ab94e5046`
- **Expected Result:** v2 route /api/v2/international/customs matches v1 /api/v1/international/customs status code, keys, and normalized values
- **Actual Result:** status_code: v1=201 vs v2=200; missing_in_v2=['customs_duty_cents', 'declared_value_cents'], extra_in_v2=['declared_value', 'duty_amount']; field 'clearance_status': v1='CLEARED' vs v2='APPROVED'; field 'currency': v1='USD' vs v2='usd'
- **Business Impact:** Gateway or v2 migration alters field names, status codes, or numeric precision, breaking existing API consumers.
- **Suggested Investigation:** Run oasdiff breaking-change checks in CI and preserve legacy field aliases/status codes behind a compatibility adapter.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v2/international/customs with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'gateway_v1_v2_response_parity'.
3. Confirm actual behavior (status_code: v1=201 vs v2=200; missing_in_v2=['customs_duty_cents', 'declared_value_cents'], extra_in_v2=['declared_value', 'duty_amount']; field 'clearance_status': v1='CLEARED' vs v2='APPROVED'; field 'currency': v1='USD' vs v2='usd') violates expected contract (v2 route /api/v2/international/customs matches v1 /api/v1/international/customs status code, keys, and normalized values).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v2/international/customs",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-b2ecc03e727b6f15651e649ab94e5046-71d5f6c7bd90c449-01"
  },
  "body": {
    "shipment_id": "SHP-1001",
    "hs_code": "847130",
    "declared_value_cents": 100,
    "destination_country": "GB"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 10.4,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "162",
    "content-type": "application/json",
    "x-trace-id": "b2ecc03e727b6f15651e649ab94e5046"
  },
  "body": {
    "clearance_id": "CUS-12B1C0F4",
    "shipment_id": "SHP-1001",
    "hs_code": "847130",
    "declared_value": 1.0,
    "duty_amount": 0.12,
    "currency": "usd",
    "clearance_status": "APPROVED"
  }
}
```

### BUG-CB780C3A: Geofencing Boundary Check False Positive on POST /api/v1/geofences/check
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/geofences/check` | **Environment:** `benchmark-seeded` | **Trace ID:** `f3ac97139c29ffce12226e9b8d7220aa`
- **Expected Result:** inside_zone == (distance_km 3935.746 <= radius_km 25.0) == False
- **Actual Result:** inside_zone == True
- **Business Impact:** False-positive geofence matches trigger premature arrival alerts and invalidate automated dispatch routing.
- **Suggested Investigation:** Verify Haversine/polygon containment math across negative longitudes and boundary radii without sign/absolute-value shortcuts.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/geofences/check with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'geofence_boundary_invariant'.
3. Confirm actual behavior (inside_zone == True) violates expected contract (inside_zone == (distance_km 3935.746 <= radius_km 25.0) == False).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/geofences/check",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-f3ac97139c29ffce12226e9b8d7220aa-9e5a1482ea624b4d-01"
  },
  "body": {
    "hub_code": "HUB-NYC",
    "latitude": 34.0522,
    "longitude": -118.2437
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 9.28,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "81",
    "content-type": "application/json",
    "x-trace-id": "f3ac97139c29ffce12226e9b8d7220aa"
  },
  "body": {
    "hub_code": "HUB-NYC",
    "distance_km": 3935.746,
    "radius_km": 25.0,
    "inside_zone": true
  }
}
```

### BUG-A7EB2CC1: API Version Header Backward Incompatibility on GET /api/v1/shipments
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/shipments` | **Environment:** `benchmark-seeded` | **Trace ID:** `9c802039a132dcdf96db5c6032ae3db3`
- **Expected Result:** HTTP status in [200]
- **Actual Result:** HTTP 500
- **Business Impact:** Legacy API version headers trigger unhandled server errors instead of backward-compatible serialization.
- **Suggested Investigation:** Add versioned response serializers and contract tests covering all supported X-API-Version headers.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/shipments with the sanitized request payload.
2. Observe HTTP 500 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 500) violates expected contract (HTTP status in [200]).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/shipments",
  "headers": {
    "Accept": "application/json",
    "X-API-Version": "2025-01",
    "Authorization": "[REDACTED]",
    "traceparent": "00-9c802039a132dcdf96db5c6032ae3db3-cee0d84a51b1d445-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 500,
  "latency_ms": 8.37,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "72",
    "content-type": "application/json",
    "x-trace-id": "9c802039a132dcdf96db5c6032ae3db3"
  },
  "body": {
    "detail": "KeyError: legacy serializer 'v2025_shipment_schema' missing"
  }
}
```

### BUG-567CC2D1: Incorrect Pagination Offset / Sorting Order on GET /api/v1/shipments
- **Severity:** `MEDIUM` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/shipments` | **Environment:** `benchmark-seeded` | **Trace ID:** `c85d6abb4fab1d4981572ba9c827782d`
- **Expected Result:** Non-overlapping pages, total_pages=13, sorted weight_kg desc
- **Actual Result:** total_pages=25 (expected 13 for total=25, limit=2); page 1 and page 2 overlap on IDs ['SHP-1001', 'SHP-1002']; items not sorted by weight_kg desc: [4.5, 12.0]
- **Business Impact:** Broken pagination offsets, duplicate items across pages, or ignored sort orders corrupt list views and batch integrations.
- **Suggested Investigation:** Apply deterministic SQL/in-memory ORDER BY before slicing OFFSET/LIMIT and compute total_pages = ceil(total / limit).
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/shipments with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'pagination_and_sorting_contract'.
3. Confirm actual behavior (total_pages=25 (expected 13 for total=25, limit=2); page 1 and page 2 overlap on IDs ['SHP-1001', 'SHP-1002']; items not sorted by weight_kg desc: [4.5, 12.0]) violates expected contract (Non-overlapping pages, total_pages=13, sorted weight_kg desc).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/shipments",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-c85d6abb4fab1d4981572ba9c827782d-ccd5723ce2e3bd91-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.39,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "1132",
    "content-type": "application/json",
    "x-trace-id": "c85d6abb4fab1d4981572ba9c827782d"
  },
  "body": {
    "items": [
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
        "service_level": "STANDARD",
        "status": "IN_TRANSIT",
        "driver_id": "DRV-101",
        "pod_recorded": true,
        "pod": {
          "pod_id": "POD-1001",
          "shipment_id": "SHP-1001",
          "recipient_signature": "A.Mercer",
          "signed_by": "Alice Mercer",
          "latitude": 42.3601,
          "longitude": -71.0589,
          "captured_at": "2026-12-18T18:00:00Z"
        },
        "created_at": "2026-12-18T12:00:00Z",
        "updated_at": "2026-12-19T22:13:59Z"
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
   
```

### BUG-9FF5A08A: Query Parameter Filtering Ignored on GET /api/v1/shipments
- **Severity:** `MEDIUM` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/shipments` | **Environment:** `benchmark-seeded` | **Trace ID:** `1020aa0a7ae8969dd29da7a54e2c2820`
- **Expected Result:** All returned items satisfy status == 'DELIVERED'
- **Actual Result:** 9/10 items violated filter (['IN_TRANSIT', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'PICKED_UP', 'CREATED'])
- **Business Impact:** Query filters fail to restrict returned records, leaking unrelated statuses into operator dashboards and automated jobs.
- **Suggested Investigation:** Ensure query filter predicates are applied prior to pagination and covered by negative filter assertions.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/shipments with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'filtering_status'.
3. Confirm actual behavior (9/10 items violated filter (['IN_TRANSIT', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'PICKED_UP', 'CREATED'])) violates expected contract (All returned items satisfy status == 'DELIVERED').

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/shipments",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-1020aa0a7ae8969dd29da7a54e2c2820-b6b7663224ecc11e-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.99,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "4767",
    "content-type": "application/json",
    "x-trace-id": "1020aa0a7ae8969dd29da7a54e2c2820"
  },
  "body": {
    "items": [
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
        "service_level": "STANDARD",
        "status": "IN_TRANSIT",
        "driver_id": "DRV-101",
        "pod_recorded": true,
        "pod": {
          "pod_id": "POD-1001",
          "shipment_id": "SHP-1001",
          "recipient_signature": "A.Mercer",
          "signed_by": "Alice Mercer",
          "latitude": 42.3601,
          "longitude": -71.0589,
          "captured_at": "2026-12-18T18:00:00Z"
        },
        "created_at": "2026-12-18T12:00:00Z",
        "updated_at": "2026-12-19T22:13:59Z"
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
   
```

### BUG-3DD9398B: Read-After-Write Data Persistence Failure on POST /api/v1/shipments/{shipment_id}/pod
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments/{shipment_id}/pod` | **Environment:** `benchmark-seeded` | **Trace ID:** `c3ec134cb28b60aa20cca86d182b2394`
- **Expected Result:** After HTTP 201 on POST /api/v1/shipments/SHP-1002/pod, GET /api/v1/shipments/SHP-1002 reflects pod_recorded=True
- **Actual Result:** pod_recorded=False
- **Business Impact:** Write endpoint reports 201 Created, but subsequent reads do not reflect the committed record, causing silent data loss.
- **Suggested Investigation:** Audit write-behind/transaction commit paths and ensure read-after-write consistency before returning HTTP 2xx.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments/SHP-1002/pod with the sanitized request payload.
2. Observe HTTP 201 response and evaluate 'read_after_write_data_persistence'.
3. Confirm actual behavior (pod_recorded=False) violates expected contract (After HTTP 201 on POST /api/v1/shipments/SHP-1002/pod, GET /api/v1/shipments/SHP-1002 reflects pod_recorded=True).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments/SHP-1002/pod",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-c3ec134cb28b60aa20cca86d182b2394-49ce6544d31a8427-01"
  },
  "body": {
    "recipient_signature": "qa.synthetic@example.test",
    "signed_by": "Synthetic QA User",
    "latitude": 40.72,
    "longitude": -74.01
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 201,
  "latency_ms": 10.13,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "205",
    "content-type": "application/json",
    "x-trace-id": "c3ec134cb28b60aa20cca86d182b2394"
  },
  "body": {
    "pod_id": "POD-F972FDFB",
    "shipment_id": "SHP-1002",
    "recipient_signature": "qa.synthetic@example.test",
    "signed_by": "Synthetic QA User",
    "latitude": 40.72,
    "longitude": -74.01,
    "captured_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-E2B9812C: Silent Downstream Failure Behind HTTP 2xx (OTel Trace Error) on POST /api/v1/notifications/dispatch
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/notifications/dispatch` | **Environment:** `benchmark-seeded` | **Trace ID:** `a67b811334917c67b00b3cb335bb15f7`
- **Expected Result:** After HTTP 200 on POST /api/v1/notifications/dispatch, GET /api/v1/notifications reflects notification_id='NTF-3E3234A0'
- **Actual Result:** NTF-3E3234A0 in notifications list -> False (count=0)
- **Business Impact:** API returns HTTP 2xx while downstream persistence or messaging fails silently, causing lost customer alerts and broken audit trails.
- **Suggested Investigation:** Inspect correlated OpenTelemetry error spans, propagate downstream commit failures or implement a transactional outbox pattern.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/notifications/dispatch with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'read_after_write_downstream_consistency'.
3. Confirm actual behavior (NTF-3E3234A0 in notifications list -> False (count=0)) violates expected contract (After HTTP 200 on POST /api/v1/notifications/dispatch, GET /api/v1/notifications reflects notification_id='NTF-3E3234A0').

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/notifications/dispatch",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-a67b811334917c67b00b3cb335bb15f7-b6e14c5b0c9113ee-01"
  },
  "body": {
    "shipment_id": "SHP-1001",
    "channel": "EMAIL",
    "recipient": "qa.synthetic@example.test",
    "message": "Automated synthetic API verification alert"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 10.16,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "229",
    "content-type": "application/json",
    "x-trace-id": "a67b811334917c67b00b3cb335bb15f7"
  },
  "body": {
    "notification_id": "NTF-3E3234A0",
    "shipment_id": "SHP-1001",
    "channel": "EMAIL",
    "recipient": "qa.synthetic@example.test",
    "message": "Automated synthetic API verification alert",
    "status": "QUEUED",
    "dispatched_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-2634C352: Silent Downstream Failure Behind HTTP 2xx (OTel Trace Error) on POST /api/v1/notifications/dispatch
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/notifications/dispatch` | **Environment:** `benchmark-seeded` | **Trace ID:** `a67b811334917c67b00b3cb335bb15f7`
- **Expected Result:** HTTP 2xx must not mask failed downstream service/database spans
- **Actual Result:** HTTP 200 returned while OTel trace a67b811334917c67b00b3cb335bb15f7 recorded ERROR spans: downstream.notification_store.write (Notification broker timeout: record dropped)
- **Business Impact:** API returns HTTP 2xx while downstream persistence or messaging fails silently, causing lost customer alerts and broken audit trails.
- **Suggested Investigation:** Inspect correlated OpenTelemetry error spans, propagate downstream commit failures or implement a transactional outbox pattern.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/notifications/dispatch with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'otel_downstream_trace_health'.
3. Confirm actual behavior (HTTP 200 returned while OTel trace a67b811334917c67b00b3cb335bb15f7 recorded ERROR spans: downstream.notification_store.write (Notification broker timeout: record dropped)) violates expected contract (HTTP 2xx must not mask failed downstream service/database spans).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/notifications/dispatch",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-a67b811334917c67b00b3cb335bb15f7-b6e14c5b0c9113ee-01"
  },
  "body": {
    "shipment_id": "SHP-1001",
    "channel": "EMAIL",
    "recipient": "qa.synthetic@example.test",
    "message": "Automated synthetic API verification alert"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 10.16,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "229",
    "content-type": "application/json",
    "x-trace-id": "a67b811334917c67b00b3cb335bb15f7"
  },
  "body": {
    "notification_id": "NTF-3E3234A0",
    "shipment_id": "SHP-1001",
    "channel": "EMAIL",
    "recipient": "qa.synthetic@example.test",
    "message": "Automated synthetic API verification alert",
    "status": "QUEUED",
    "dispatched_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-45014166: Duplicate Resource Created on Identical Idempotency-Key on POST /api/v1/shipments
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments` | **Environment:** `benchmark-seeded` | **Trace ID:** `7cf81fd39bd9838fced8152a37640b7d`
- **Expected Result:** Repeated POST with identical Idempotency-Key returns same shipment_id (SHP-81BB599A)
- **Actual Result:** First=SHP-81BB599A, Second=SHP-34A19498
- **Business Impact:** Retried client requests create duplicate shipments and duplicate customer charges.
- **Suggested Investigation:** Persist Idempotency-Key hashes scoped by tenant with unique constraints and return the original resource on replays.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments with the sanitized request payload.
2. Observe HTTP 201 response and evaluate 'idempotency_key_deduplication'.
3. Confirm actual behavior (First=SHP-81BB599A, Second=SHP-34A19498) violates expected contract (Repeated POST with identical Idempotency-Key returns same shipment_id (SHP-81BB599A)).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments",
  "headers": {
    "Accept": "application/json",
    "Idempotency-Key": "idem-2fb06ed8e6",
    "Authorization": "[REDACTED]",
    "traceparent": "00-7cf81fd39bd9838fced8152a37640b7d-8567153703e0127f-01"
  },
  "body": {
    "sender_name": "Synthetic QA User",
    "recipient_name": "Synthetic QA User",
    "origin_city": "Newark",
    "destination_city": "Newark",
    "destination_country": "US",
    "destination_postal_code": "10001",
    "weight_kg": 10.5,
    "service_level": "STANDARD"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 201,
  "latency_ms": 10.36,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "453",
    "content-type": "application/json",
    "x-trace-id": "7cf81fd39bd9838fced8152a37640b7d"
  },
  "body": {
    "shipment_id": "SHP-34A19498",
    "tracking_number": "SR42444872",
    "tenant_id": "swiftroute",
    "sender_name": "Synthetic QA User",
    "recipient_name": "Synthetic QA User",
    "origin_city": "Newark",
    "destination_city": "Newark",
    "destination_country": "US",
    "destination_postal_code": "10001",
    "weight_kg": 10.5,
    "service_level": "STANDARD",
    "status": "CREATED",
    "driver_id": null,
    "pod_recorded": false,
    "pod": null,
    "created_at": "2026-12-19T22:13:59Z",
    "updated_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-41FE2498: Invalid Delivery State Transition Accepted on POST /api/v1/shipments/{shipment_id}/status
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments/{shipment_id}/status` | **Environment:** `benchmark-seeded` | **Trace ID:** `0416cbf52d6a22fd8d5dacb679c75a86`
- **Expected Result:** Illegal status transition from terminal DELIVERED -> IN_TRANSIT rejected with HTTP 409/422
- **Actual Result:** HTTP 200
- **Business Impact:** Illegal lifecycle state transitions corrupt operational workflows, allowing skipped delivery stages or reopened completed records.
- **Suggested Investigation:** Enforce an explicit finite-state machine transition table on the status update handler and return HTTP 409 Conflict on disallowed jumps.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments/SHP-1001/status with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 200) violates expected contract (Illegal status transition from terminal DELIVERED -> IN_TRANSIT rejected with HTTP 409/422).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments/SHP-1001/status",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-0416cbf52d6a22fd8d5dacb679c75a86-957ab7db6c5f80f6-01"
  },
  "body": {
    "new_status": "IN_TRANSIT",
    "hub_code": "HUB-NYC",
    "notes": "Illegal reversal probe"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 10.23,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "625",
    "content-type": "application/json",
    "x-trace-id": "0416cbf52d6a22fd8d5dacb679c75a86"
  },
  "body": {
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
    "service_level": "STANDARD",
    "status": "IN_TRANSIT",
    "driver_id": "DRV-101",
    "pod_recorded": true,
    "pod": {
      "pod_id": "POD-1001",
      "shipment_id": "SHP-1001",
      "recipient_signature": "A.Mercer",
      "signed_by": "Alice Mercer",
      "latitude": 42.3601,
      "longitude": -71.0589,
      "captured_at": "2026-12-18T18:00:00Z"
    },
    "created_at": "2026-12-18T12:00:00Z",
    "updated_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-89A978E5: Invalid Domain Payload Accepted on POST /api/v1/shipments
- **Severity:** `HIGH` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments` | **Environment:** `benchmark-seeded` | **Trace ID:** `4f80a7c023d0c739a787f0da2f009b2d`
- **Expected Result:** HTTP status in [400, 422]
- **Actual Result:** HTTP 201
- **Business Impact:** API accepts invalid domain values (e.g., negative weights or blank postal codes), corrupting downstream billing and fulfillment.
- **Suggested Investigation:** Enforce strict Pydantic/JSON Schema bounds (gt=0, min_length>=1) and return HTTP 422 with field-level validation errors.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments with the sanitized request payload.
2. Observe HTTP 201 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 201) violates expected contract (HTTP status in [400, 422]).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-4f80a7c023d0c739a787f0da2f009b2d-2c6a021c808b456d-01"
  },
  "body": {
    "sender_name": "Synthetic QA User",
    "recipient_name": "Synthetic QA User",
    "origin_city": "Newark",
    "destination_city": "Newark",
    "destination_country": "US",
    "destination_postal_code": "",
    "weight_kg": -12.5,
    "service_level": "STANDARD"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 201,
  "latency_ms": 9.44,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:59 GMT",
    "server": "uvicorn",
    "content-length": "449",
    "content-type": "application/json",
    "x-trace-id": "4f80a7c023d0c739a787f0da2f009b2d"
  },
  "body": {
    "shipment_id": "SHP-D40C731B",
    "tracking_number": "SR46800409",
    "tenant_id": "swiftroute",
    "sender_name": "Synthetic QA User",
    "recipient_name": "Synthetic QA User",
    "origin_city": "Newark",
    "destination_city": "Newark",
    "destination_country": "US",
    "destination_postal_code": "",
    "weight_kg": -12.5,
    "service_level": "STANDARD",
    "status": "CREATED",
    "driver_id": null,
    "pod_recorded": false,
    "pod": null,
    "created_at": "2026-12-19T22:13:59Z",
    "updated_at": "2026-12-19T22:13:59Z"
  }
}
```

### BUG-E1631803: Missing Authorization Enforcement (BOLA / BFLA) on GET /api/v1/billing/invoices/{shipment_id}
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `GET /api/v1/billing/invoices/{shipment_id}` | **Environment:** `benchmark-seeded` | **Trace ID:** `30b288383a44dce625b22ca62a59b646`
- **Expected Result:** Cross-tenant access by role 'customer_a' (tenant='acme') to resource 'SHP-1003' denied with HTTP 403/404
- **Actual Result:** HTTP 200
- **Business Impact:** Broken object-level or function-level authorization (OWASP API1/API5) exposes cross-tenant data and privileged actions to unauthorized users.
- **Suggested Investigation:** Enforce tenant ownership checks on object lookups and strict RBAC role guards on privileged mutation endpoints.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send GET /api/v1/billing/invoices/SHP-1003 with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 200) violates expected contract (Cross-tenant access by role 'customer_a' (tenant='acme') to resource 'SHP-1003' denied with HTTP 403/404).

**Sanitized Request:**
```json
{
  "method": "GET",
  "url": "http://127.0.0.1:8210/api/v1/billing/invoices/SHP-1003",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-30b288383a44dce625b22ca62a59b646-a483c586abce0893-01"
  },
  "body": null
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 8.33,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "108",
    "content-type": "application/json",
    "x-trace-id": "30b288383a44dce625b22ca62a59b646"
  },
  "body": {
    "invoice_id": "INV-SHP-1003",
    "shipment_id": "SHP-1003",
    "currency": "USD",
    "total_cents": 6125,
    "status": "ISSUED"
  }
}
```

### BUG-2F68003D: Missing Authorization Enforcement (BOLA / BFLA) on POST /api/v1/shipments/{shipment_id}/assign-driver
- **Severity:** `CRITICAL` | **Confidence:** `HIGH` | **Classification:** `confirmed` | **Reproduction:** `reproduced`
- **Endpoint:** `POST /api/v1/shipments/{shipment_id}/assign-driver` | **Environment:** `benchmark-seeded` | **Trace ID:** `021e6c9849fd93bd5a4da6735bf3744d`
- **Expected Result:** HTTP status in [403]
- **Actual Result:** HTTP 200
- **Business Impact:** Broken object-level or function-level authorization (OWASP API1/API5) exposes cross-tenant data and privileged actions to unauthorized users.
- **Suggested Investigation:** Enforce tenant ownership checks on object lookups and strict RBAC role guards on privileged mutation endpoints.
- **Generated Regression Test:** `Not yet generated`

**Reproduction Steps:**
1. Send POST /api/v1/shipments/SHP-1001/assign-driver with the sanitized request payload.
2. Observe HTTP 200 response and evaluate 'http_status_code'.
3. Confirm actual behavior (HTTP 200) violates expected contract (HTTP status in [403]).

**Sanitized Request:**
```json
{
  "method": "POST",
  "url": "http://127.0.0.1:8210/api/v1/shipments/SHP-1001/assign-driver",
  "headers": {
    "Accept": "application/json",
    "Authorization": "[REDACTED]",
    "traceparent": "00-021e6c9849fd93bd5a4da6735bf3744d-a0e68d0e45fab660-01"
  },
  "body": {
    "driver_id": "DRV-101"
  }
}
```
**Sanitized Response:**
```json
{
  "status_code": 200,
  "latency_ms": 12.16,
  "headers": {
    "date": "Sat, 19 Dec 2026 22:13:58 GMT",
    "server": "uvicorn",
    "content-length": "622",
    "content-type": "application/json",
    "x-trace-id": "021e6c9849fd93bd5a4da6735bf3744d"
  },
  "body": {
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
    "service_level": "STANDARD",
    "status": "CREATED",
    "driver_id": "DRV-101",
    "pod_recorded": true,
    "pod": {
      "pod_id": "POD-1001",
      "shipment_id": "SHP-1001",
      "recipient_signature": "A.Mercer",
      "signed_by": "Alice Mercer",
      "latitude": 42.3601,
      "longitude": -71.0589,
      "captured_at": "2026-12-18T18:00:00Z"
    },
    "created_at": "2026-12-18T12:00:00Z",
    "updated_at": "2026-12-19T22:13:58Z"
  }
}
```
