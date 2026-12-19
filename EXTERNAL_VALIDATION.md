# External Blind Validation Report (`EXTERNAL_VALIDATION.md`)

> All runs below were executed **blind** against live, explicitly public testing & open REST APIs in strict **Read-Only mode** (`read_only=True`, `allow_destructive=False`, `rate_limit_rps=5.0`, `max_requests=25`, zero load testing against third-party hosts) by [`scripts/run_external_validation.py`](scripts/run_external_validation.py).

---

## 1. Summary Across 5 Real Public REST APIs

| Public API Target | Discovery Method | Endpoints Discovered | Endpoints Tested | Requests | Avg Latency | Pass Rate | Findings | Real Issues vs. Blind Noise | Cost |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| **JSONPlaceholder** (`jsonplaceholder.typicode.com`) | Manual | 6 | 6 | 6 | 41.2 ms | **100.0%** | **0** | **0 false positives** | \$0.00 |
| **PokeAPI v2** (`pokeapi.co/api/v2`) | Manual | 4 | 4 | 4 | 46.0 ms | **100.0%** | **0** | **0 false positives** | \$0.00 |
| **DummyJSON** (`dummyjson.com`) | **Auto-discovered** `/openapi.json` | **100** | 22 *(budget-capped at 25 reqs)* | 25 | 68.9 ms | **98.4%** | **1** | **1 genuine OpenAPI contract bug**, **0 false positives** | \$0.00 |
| **Restful-Booker** (`restful-booker.herokuapp.com`) | Manual | 3 | 3 | 4 | 57.1 ms | **83.3%** | **1** | **1 genuine non-standard status quirk**, **0 false positives** | \$0.00 |
| **Swagger Petstore v3** (`petstore3.swagger.io/api/v3`) | **Auto-discovered** `openapi.json` | **19** | 8 | 23 | 60.4 ms | **71.4%** | **8** | **6 genuine contract/500/auth-spec issues**, 2 blind fallback-ID `404`s | \$0.00 |
| **Totals** | — | **132** | **43** | **62** | **54.7 ms** | — | **10** | **8 genuine external issues · 2 blind fallback-ID misses** | **\$0.00** |

---

## 2. Real External Defects Discovered Blind

1. **DummyJSON — OpenAPI Contract Violation (`GET /2fa`):**
   - Auto-discovered DummyJSON's 100-endpoint `/openapi.json` without being given a spec URL.
   - DummyJSON's OpenAPI spec declares `GET /2fa` returns a JSON `object`, but the live endpoint returns an **HTML webpage (`<!DOCTYPE html>...`)** (`Schema violations: <root> is not of type 'object'`).
2. **Swagger Petstore v3 — Live OpenAPI Schema Violations (`GET /pet/findByStatus?status=available`):**
   - Returned 5 live pet objects missing the OpenAPI-required `name` property (`11: 'name' is a required property; 15: 'name' is a required property; ...`).
3. **Swagger Petstore v3 — Unhandled `HTTP 500 Internal Server Error` (`GET /user/{id}` & `GET /user/NONEXISTENT-ID-999999`):**
   - Live server crashed with `500 Internal Server Error` instead of returning `404 Not Found`.
4. **Swagger Petstore v3 — OpenAPI Security Declaration Drift (`/pet/findByStatus`, `/pet/findByTags`, `/pet/{id}`):**
   - OpenAPI spec declares OAuth security (`petstore_auth`), yet live server responds with `400`/`404` without enforcing `401`/`403`.
5. **Restful-Booker — Non-Standard `GET` Health Status (`GET /ping`):**
   - Returned `HTTP 201 Created` on a `GET /ping` health check instead of `HTTP 200 OK` (Restful-Booker's documented QA training quirk).

---

## 3. Honest Precision Tuning (Before vs. After General OpenAPI Fixes)

Running blind external tests surfaced **two general OpenAPI precision improvements** (zero site-specific hardcoding):
1. **Unauthenticated Protected Routes:** When no credentials are supplied, protected endpoints (`auth_required=True` or `*/me`) legitimately return `401`/`403` and should not be flagged as failures.
2. **Typed Integer Negative Probes:** Path parameters declared `type: integer` in OpenAPI should be probed with a non-existent integer (`999999999`) rather than a string (`NONEXISTENT-ID-999999`), avoiding valid `400 Bad Request` type-coercion noise.

| Target | Findings Before Fix | Findings After Fix | Pass Rate Before → After |
|---|---:|---:|---|
| **DummyJSON** | 3 (2 auth noise + 1 real) | **1 (1 real, 0 noise)** | `94.8%` → **`98.4%`** |
| **Swagger Petstore v3** | 10 (4 noise + 6 real) | **8 (2 fallback-ID `404`s + 6 real)** | `64.3%` → **`71.4%`** |

### Remaining Known Blind Limitation
On shared public sandboxes where entity ID `1` has been deleted by another user (`GET /pet/1`, `GET /store/order/1` on Swagger Petstore), a read-only run without prior list extraction falls back to ID `1` and flags the resulting `404`. In authenticated staging environments or with list-first discovery, real entity IDs are extracted automatically into `ExecutionMemory`.
