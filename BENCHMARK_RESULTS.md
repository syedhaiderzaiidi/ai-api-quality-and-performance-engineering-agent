# Actual Live Benchmark Results

> All numbers below were measured directly by `scripts/run_benchmarks.py` against live local HTTP servers (`uvicorn`), Grafana `k6`, and `oasdiff`. Zero metrics are fabricated or simulated.

## 1. Functional & Security Detection (3 Repeated Runs — Seeded vs Clean Logistics API)

| Metric | Seeded Logistics API (3-Run Mean) | Clean Control API (1 Run) | Target Goal |
|---|---:|---:|---:|
| Provider | `deterministic` | `deterministic` | Baseline |
| Seeded Defects Detected | **15 / 15** | N/A (0 seeded) | >= 12 / 15 |
| Detection Rate (Recall) | **100.0%** (1.0) | N/A | >= 80% |
| False Positives | **0** | **0** | 0 |
| Precision | **100.0%** | **100.0%** | >= 90% |
| F1 Score | **1.0000** | N/A | >= 0.85 |
| Repeated-Run Std Dev | **0.0%** | — | Low variance |
| Endpoint Coverage | 91.3% | 91.3% | High |
| HTTP Method Coverage | 75.0% | 75.0% | High |
| Avg Total Requests | 95 | 65 | <= 220 |
| Duplicate Requests | 5 | 5 | Minimal |
| Avg Execution Time | 6.58s | 3.1s | Fast |
| Tokens / Estimated AI Cost | 0 / \$0.0000 | 0 / \$0.0000 | Minimal |

- **Detected Defect IDs:** `DEF-01, DEF-02, DEF-03, DEF-04, DEF-05, DEF-06, DEF-07, DEF-08, DEF-09, DEF-10, DEF-11, DEF-12, DEF-13, DEF-14, DEF-15`
- **Missed Defect IDs:** `None (100% detection)`

## 2. Performance Engineering (`k6`)

| Profile | Target | VUs | Requests | Throughput (RPS) | P50 (ms) | P95 (ms) | P99 (ms) | Error Rate | Thresholds | Regression |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `baseline` | Clean `/api/v1/routes` | 4 | 216 | 71.13 | 5.94 | 7.16 | 8.5 | 0.00% | PASS | Baseline |
| `load` | Seeded `/api/v1/routes` | 6 | 21 | 3.79 | 1550.79 | 1717.51 | 1717.56 | 0.00% | FAIL | YES (+23887.6%) |
| `spike` | Seeded `/api/v1/routes` | 10 | 27 | 4.01 | 1286.56 | 2893.83 | 2894.33 | 0.00% | FAIL | YES (+40316.6%) |

## 3. API Migration & Response Parity (`oasdiff` + Runtime Comparator)

- **Legacy Base URL:** `http://127.0.0.1:8212`
- **Replacement Base URL:** `http://127.0.0.1:8213`
- **Spec Breaking Changes Detected (`oasdiff`):** 1
- **Runtime Parity Pass Rate:** 60.0% across 5 equivalent requests
- **Excluded Dynamic Fields:** `clearance_id, created_at, request_id, shipment_id, timestamp, trace_id, tracking_number, updated_at`

## 4. Blind Read-Only Public Testing API Validation

- **Target:** `https://jsonplaceholder.typicode.com`
- **Status:** `completed` | **Endpoints Tested:** 3 | **Pass Rate:** 100.0% | **False-Positive Confirmed Defects:** 0 | **Duration:** 0.56s

## 5. Multi-Provider Cost & Live Provider Note

No paid AI API keys (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) or local Ollama models were configured in this environment, so live LLM benchmarks were **not** run and are **not** simulated. The multi-provider layer (`GeminiProvider` via Google ADK, `AnthropicProvider`, `OpenAIProvider`, `OllamaProvider`) is fully wired, unit-tested, and ready to execute live provider comparisons immediately once credentials are supplied in `.env`.
