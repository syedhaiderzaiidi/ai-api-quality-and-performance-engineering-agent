"""API Discovery Agent: parses OpenAPI 3.x/Swagger 2.0, Postman collections, and manual endpoints."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

from api_qa_agent.core.models import EndpointSpec, ParameterSpec
from api_qa_agent.core.policy import SafetyPolicy


class DiscoveryError(RuntimeError):
    """Raised when an API specification is malformed or cannot be loaded."""


HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
HIGH_RISK_KEYWORDS = ("auth", "login", "payment", "billing", "invoice", "customs", "delete", "status", "driver", "admin", "pod")

# Common locations real-world APIs serve their OpenAPI/Swagger spec from, tried in
# order when no explicit openapi_url/openapi_file is given and the bare /openapi.json
# convention (this project's own benchmark fixture and VAmPI's style) isn't present.
FALLBACK_SPEC_PATHS = (
    "/openapi.json",
    "/openapi.yaml",
    "/swagger.json",
    "/v3/api-docs",
    "/v2/api-docs",
    "/api-docs",
    "/api/openapi.json",
    "/api/swagger.json",
)


def _resolve_ref(doc: dict[str, Any], ref: str, depth: int = 0) -> dict[str, Any]:
    if depth > 10 or not ref.startswith("#/"):
        return {}
    node: Any = doc
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return {}
    if isinstance(node, dict):
        return resolve_schema(doc, node, depth + 1)
    return {}


def resolve_schema(doc: dict[str, Any], schema: Any, depth: int = 0) -> dict[str, Any]:
    """Recursively dereference local JSON Pointer $ref definitions in an OpenAPI schema."""
    if depth > 10 or not isinstance(schema, dict):
        return {}
    if "$ref" in schema:
        resolved = _resolve_ref(doc, schema["$ref"], depth + 1)
        merged = copy.deepcopy(resolved)
        for k, v in schema.items():
            if k != "$ref":
                merged[k] = v
        return merged

    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: resolve_schema(doc, pv, depth + 1) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            out[k] = resolve_schema(doc, v, depth + 1)
        elif k in ("anyOf", "oneOf", "allOf") and isinstance(v, list):
            out[k] = [resolve_schema(doc, item, depth + 1) for item in v]
        else:
            out[k] = copy.deepcopy(v)
    return out


def _compute_risk_score(method: str, path: str, auth_required: bool, has_body: bool) -> float:
    score = 0.35
    m = method.upper()
    if m in ("POST", "PUT", "PATCH"):
        score += 0.2
    elif m == "DELETE":
        score += 0.3
    if auth_required:
        score += 0.1
    if has_body:
        score += 0.1
    lower = path.lower()
    if any(kw in lower for kw in HIGH_RISK_KEYWORDS):
        score += 0.2
    return round(min(1.0, score), 2)


class APIDiscoveryAgent:
    """Discovers endpoints, schemas, auth requirements, and dependencies across specs and manual configs."""

    def __init__(self, policy: SafetyPolicy | None = None, http_client: httpx.AsyncClient | None = None) -> None:
        self.policy = policy
        self._client = http_client

    async def discover(
        self,
        base_url: str,
        openapi_url: str | None = None,
        openapi_file: str | None = None,
        postman_file: str | None = None,
        manual_endpoints: list[dict[str, Any]] | None = None,
    ) -> tuple[list[EndpointSpec], dict[str, Any] | None]:
        endpoints: list[EndpointSpec] = []
        raw_spec: dict[str, Any] | None = None

        if openapi_file:
            raw_spec = self._load_spec_file(openapi_file)
            endpoints.extend(self.parse_openapi(raw_spec))
        elif openapi_url:
            raw_spec = await self._fetch_spec_url(openapi_url)
            endpoints.extend(self.parse_openapi(raw_spec))
        else:
            # No explicit spec location given: try common spec paths in turn on the
            # authorized base_url, since real-world APIs serve them from many places.
            for spec_path in FALLBACK_SPEC_PATHS:
                candidate = f"{base_url.rstrip('/')}{spec_path}"
                try:
                    raw_spec = await self._fetch_spec_url(candidate)
                    endpoints.extend(self.parse_openapi(raw_spec))
                    break
                except DiscoveryError:
                    raw_spec = None

        if postman_file:
            endpoints.extend(self.parse_postman_file(postman_file))

        if manual_endpoints:
            endpoints.extend(self.parse_manual_endpoints(manual_endpoints))

        # Deduplicate by (method, path)
        unique: dict[tuple[str, str], EndpointSpec] = {}
        for ep in endpoints:
            key = (ep.method.upper(), ep.path)
            if key not in unique:
                unique[key] = ep

        inventory = list(unique.values())
        self._infer_dependencies(inventory)
        inventory.sort(key=lambda e: (-e.risk_score, e.path, e.method))
        return inventory, raw_spec

    async def _fetch_spec_url(self, url: str) -> dict[str, Any]:
        if self.policy:
            self.policy.check_url_allowed(url)
        try:
            if self._client is not None:
                resp = await self._client.get(url, timeout=10.0)
            else:
                import ssl
                try:
                    import truststore
                    verify: ssl.SSLContext | bool = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                except Exception:
                    verify = True
                async with httpx.AsyncClient(timeout=10.0, verify=verify) as client:
                    resp = await client.get(url)
            if resp.status_code != 200:
                raise DiscoveryError(f"Failed to fetch OpenAPI spec from {url}: HTTP {resp.status_code}")
            text = resp.text
        except DiscoveryError:
            raise
        except Exception as exc:
            raise DiscoveryError(f"Error fetching OpenAPI spec from {url}: {exc}") from exc
        return self._parse_yaml_or_json(text, source=url)

    def _load_spec_file(self, path: str) -> dict[str, Any]:
        p = Path(path)
        if not p.exists():
            raise DiscoveryError(f"OpenAPI specification file not found: {path}")
        return self._parse_yaml_or_json(p.read_text(encoding="utf-8"), source=path)

    @staticmethod
    def _parse_yaml_or_json(raw_text: str, source: str) -> dict[str, Any]:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            try:
                data = yaml.safe_load(raw_text)
            except yaml.YAMLError as exc:
                raise DiscoveryError(f"Malformed specification at {source}: {exc}") from exc
        if not isinstance(data, dict) or ("paths" not in data and "openapi" not in data and "swagger" not in data):
            raise DiscoveryError(f"Invalid OpenAPI/Swagger specification at {source}: missing 'paths' or version key")
        return data

    def parse_openapi(self, spec: dict[str, Any]) -> list[EndpointSpec]:
        if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
            raise DiscoveryError("Malformed OpenAPI document: 'paths' must be an object")

        global_security = bool(spec.get("security"))
        endpoints: list[EndpointSpec] = []

        for path, path_item in spec["paths"].items():
            if not isinstance(path_item, dict):
                continue
            # Skip internal telemetry endpoints from functional API test inventory
            if path.startswith("/_telemetry"):
                continue
            shared_params = path_item.get("parameters", []) if isinstance(path_item.get("parameters"), list) else []

            for method_lower, op in path_item.items():
                if method_lower.lower() not in HTTP_METHODS or not isinstance(op, dict):
                    continue
                method = method_lower.upper()
                op_params = shared_params + (op.get("parameters", []) if isinstance(op.get("parameters"), list) else [])

                params: list[ParameterSpec] = []
                auth_header_detected = False
                for p in op_params:
                    if not isinstance(p, dict):
                        continue
                    if "$ref" in p:
                        p = _resolve_ref(spec, p["$ref"])
                    pname = str(p.get("name", ""))
                    loc = str(p.get("in", "query"))
                    if loc == "header" and pname.lower() in ("authorization", "x-api-key"):
                        auth_header_detected = True
                    schema_def = resolve_schema(spec, p.get("schema", {})) if isinstance(p.get("schema"), dict) else {}
                    params.append(
                        ParameterSpec(
                            name=pname,
                            location=loc,
                            required=bool(p.get("required", loc == "path")),
                            schema_def=schema_def,
                            description=str(p.get("description", "")),
                        )
                    )

                # Request body (OpenAPI 3.x or Swagger 2.0 body param)
                req_schema: dict[str, Any] | None = None
                req_body = op.get("requestBody")
                if isinstance(req_body, dict):
                    content = req_body.get("content", {})
                    if isinstance(content, dict):
                        json_ct = content.get("application/json") or next(iter(content.values()), None)
                        if isinstance(json_ct, dict) and isinstance(json_ct.get("schema"), dict):
                            req_schema = resolve_schema(spec, json_ct["schema"])
                else:
                    for p in op_params:
                        if isinstance(p, dict) and p.get("in") == "body" and isinstance(p.get("schema"), dict):
                            req_schema = resolve_schema(spec, p["schema"])

                # Response schemas
                resp_schemas: dict[str, dict[str, Any]] = {}
                responses = op.get("responses", {})
                if isinstance(responses, dict):
                    for status_code, resp_obj in responses.items():
                        if not isinstance(resp_obj, dict):
                            continue
                        content = resp_obj.get("content", {})
                        if isinstance(content, dict) and "application/json" in content:
                            sch = content["application/json"].get("schema")
                            if isinstance(sch, dict):
                                resp_schemas[str(status_code)] = resolve_schema(spec, sch)
                        elif isinstance(resp_obj.get("schema"), dict):
                            resp_schemas[str(status_code)] = resolve_schema(spec, resp_obj["schema"])
                        # Keep bodiless statuses (e.g. 204) so they still count as documented responses.
                        resp_schemas.setdefault(str(status_code), {})

                op_security = op.get("security")
                auth_required = auth_header_detected or bool(op_security) or (
                    global_security and op_security != []
                )
                # FastAPI HTTPBearer / Header(authorization) detection
                if not auth_required and any(
                    r in responses for r in ("401", "403")
                ):
                    auth_required = True

                ep_id = f"{method}:{path}"
                endpoints.append(
                    EndpointSpec(
                        id=ep_id,
                        method=method,
                        path=path,
                        summary=str(op.get("summary", op.get("operationId", f"{method} {path}"))),
                        description=str(op.get("description", "")),
                        tags=[str(t) for t in op.get("tags", [])] if isinstance(op.get("tags"), list) else [],
                        auth_required=auth_required,
                        parameters=params,
                        request_schema=req_schema,
                        response_schemas=resp_schemas,
                        risk_score=_compute_risk_score(method, path, auth_required, req_schema is not None),
                        is_destructive=(method == "DELETE"),
                        source="openapi",
                    )
                )
        return endpoints

    def parse_postman_file(self, path: str) -> list[EndpointSpec]:
        p = Path(path)
        if not p.exists():
            raise DiscoveryError(f"Postman collection not found: {path}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise DiscoveryError(f"Malformed Postman collection JSON: {exc}") from exc
        if not isinstance(data, dict) or "item" not in data:
            raise DiscoveryError("Invalid Postman collection: missing top-level 'item' array")
        return self._walk_postman_items(data.get("item", []), parent_tag="")

    def _walk_postman_items(self, items: list[Any], parent_tag: str) -> list[EndpointSpec]:
        out: list[EndpointSpec] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if "item" in item and isinstance(item["item"], list):
                out.extend(self._walk_postman_items(item["item"], parent_tag=item.get("name", parent_tag)))
                continue
            req = item.get("request")
            if not isinstance(req, dict):
                continue
            method = str(req.get("method", "GET")).upper()
            url_obj = req.get("url", "")
            raw_url = url_obj.get("raw", "") if isinstance(url_obj, dict) else str(url_obj)
            # Normalize {{baseUrl}}/api/v1/... -> /api/v1/...
            cleaned = re.sub(r"\{\{[^}]+\}\}", "http://placeholder", raw_url)
            parsed = urlparse(cleaned)
            ep_path = parsed.path or "/"
            ep_path = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", r"{\1}", ep_path)
            headers = req.get("header", []) if isinstance(req.get("header"), list) else []
            auth_required = bool(req.get("auth")) or any(
                str(h.get("key", "")).lower() in ("authorization", "x-api-key")
                for h in headers
                if isinstance(h, dict)
            )
            out.append(
                EndpointSpec(
                    id=f"{method}:{ep_path}",
                    method=method,
                    path=ep_path,
                    summary=str(item.get("name", f"{method} {ep_path}")),
                    tags=[parent_tag] if parent_tag else ["Postman"],
                    auth_required=auth_required,
                    risk_score=_compute_risk_score(method, ep_path, auth_required, bool(req.get("body"))),
                    is_destructive=(method == "DELETE"),
                    source="postman",
                )
            )
        return out

    @staticmethod
    def parse_manual_endpoints(items: list[dict[str, Any]]) -> list[EndpointSpec]:
        out: list[EndpointSpec] = []
        for item in items:
            method = str(item.get("method", "GET")).upper()
            path = str(item.get("path", "/"))
            auth_required = bool(item.get("auth_required", False))
            out.append(
                EndpointSpec(
                    id=f"{method}:{path}",
                    method=method,
                    path=path,
                    summary=str(item.get("summary", f"{method} {path}")),
                    tags=list(item.get("tags", ["Manual"])),
                    auth_required=auth_required,
                    request_schema=item.get("request_schema"),
                    response_schemas=item.get("response_schemas", {}),
                    risk_score=_compute_risk_score(method, path, auth_required, bool(item.get("request_schema"))),
                    is_destructive=(method == "DELETE"),
                    source="manual",
                )
            )
        return out

    @staticmethod
    def _infer_dependencies(endpoints: list[EndpointSpec]) -> None:
        auth_ep = next((e.id for e in endpoints if "login" in e.path.lower() or "token" in e.path.lower()), None)
        creators: dict[str, str] = {}
        for e in endpoints:
            if e.method == "POST" and "{" not in e.path:
                seg = e.path.rstrip("/").split("/")[-1].rstrip("s")
                creators[seg] = e.id

        for e in endpoints:
            deps: list[str] = []
            if e.auth_required and auth_ep and e.id != auth_ep:
                deps.append(auth_ep)
            # Path params like {shipment_id} or {tracking_number}
            path_params = re.findall(r"\{([^}]+)\}", e.path)
            for pp in path_params:
                stem = pp.replace("_id", "").replace("_number", "").replace("tracking", "shipment")
                if stem in creators and creators[stem] != e.id:
                    deps.append(creators[stem])
            e.dependencies = list(dict.fromkeys(deps))
