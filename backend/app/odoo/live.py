"""Live Odoo adapter.

Protocol is chosen from the server version: Odoo 19+ uses the JSON-2 API
(`/json/2/<model>/<method>`, bearer API key); older versions use the external
XML-RPC API (`/xmlrpc/2/*`). Credentials come from the environment only and are
never returned by any method.

NOTE: prepared for real integration but not yet run against a real Odoo server."""
from __future__ import annotations

import asyncio
import xmlrpc.client
from datetime import date
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import Settings
from .base import OdooAdapter, OdooError, ResourceSpec, get_spec, validate_write


class _TimeoutTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout: float, https: bool) -> None:
        super().__init__()
        self._timeout = timeout
        self._https = https

    def make_connection(self, host):
        conn = super().make_connection(host) if self._https else xmlrpc.client.Transport.make_connection(self, host)
        conn.timeout = self._timeout
        return conn


def _m2o(value: Any) -> Any:
    """Odoo many2one comes back as [id, display_name] (XML-RPC) or a dict/id (JSON-2)."""
    if value is False or value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return value[1]
    if isinstance(value, dict):
        return value.get("display_name") or value.get("name") or value.get("id")
    return value


class LiveOdooAdapter(OdooAdapter):
    mode = "live"

    def __init__(self, settings: Settings) -> None:
        url = settings.odoo_url.strip().rstrip("/")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise OdooError("ODOO_URL must be an http(s) URL.", code="bad_config")
        if not settings.odoo_db or not settings.odoo_username or settings.odoo_api_key is None:
            raise OdooError(
                "Live mode needs ODOO_URL, ODOO_DB, ODOO_USERNAME and ODOO_API_KEY in ai-hq/.env.",
                code="bad_config",
            )
        self._url = url
        self._https = parsed.scheme == "https"
        self._db = settings.odoo_db
        self._username = settings.odoo_username
        self._secret = settings.odoo_api_key
        self._timeout = settings.odoo_timeout_s
        self._allow_write = settings.odoo_allow_write
        self._forced_protocol = settings_protocol(settings)
        self._version: str | None = None
        self._major: int | None = None
        self._protocol: str | None = None
        self._uid: int | None = None
        self._field_cache: dict[str, set[str]] = {}
        self._lock = asyncio.Lock()

    # ----- connection ------------------------------------------------------
    async def _connect(self) -> None:
        async with self._lock:
            if self._protocol is not None:
                return
            version = await self._detect_version()
            self._version = version
            try:
                self._major = int(str(version).split(".")[0].replace("saas~", ""))
            except ValueError:
                self._major = None
            if self._forced_protocol in ("xmlrpc", "json2"):
                self._protocol = self._forced_protocol
            else:
                self._protocol = "json2" if (self._major or 0) >= 19 else "xmlrpc"
            if self._protocol == "xmlrpc":
                self._uid = await self._xmlrpc_authenticate()

    async def _detect_version(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(f"{self._url}/web/version")
                if r.status_code == 200:
                    v = r.json().get("version")
                    if v:
                        return str(v)
        except (httpx.HTTPError, ValueError):
            pass
        try:
            info = await self._in_thread(lambda: self._proxy("common").version())
        except Exception as exc:
            raise OdooError(f"Could not reach Odoo at {self._url}: {type(exc).__name__}.", code="unreachable") from exc
        return str(info.get("server_version", "unknown"))

    def _proxy(self, service: str) -> xmlrpc.client.ServerProxy:
        return xmlrpc.client.ServerProxy(
            f"{self._url}/xmlrpc/2/{service}",
            transport=_TimeoutTransport(self._timeout, self._https),
            allow_none=True,
        )

    async def _in_thread(self, fn):
        return await asyncio.wait_for(asyncio.to_thread(fn), timeout=self._timeout + 5)

    async def _xmlrpc_authenticate(self) -> int:
        secret = self._secret.get_secret_value()
        try:
            uid = await self._in_thread(
                lambda: self._proxy("common").authenticate(self._db, self._username, secret, {})
            )
        except Exception as exc:
            raise OdooError(f"Odoo authentication call failed: {type(exc).__name__}.", code="unreachable") from exc
        if not uid:
            raise OdooError("Odoo rejected the configured credentials.", code="auth")
        return int(uid)

    async def _call(self, model: str, method: str, args: list, kwargs: dict[str, Any]) -> Any:
        await self._connect()
        if self._protocol == "json2":
            return await self._call_json2(model, method, args, kwargs)
        secret = self._secret.get_secret_value()
        try:
            return await self._in_thread(
                lambda: self._proxy("object").execute_kw(self._db, self._uid, secret, model, method, args, kwargs)
            )
        except xmlrpc.client.Fault as exc:
            raise OdooError(f"Odoo refused {model}.{method}: {str(exc.faultString)[:300]}", code="fault") from exc
        except OdooError:
            raise
        except Exception as exc:
            raise OdooError(f"Odoo call {model}.{method} failed: {type(exc).__name__}.", code="unreachable") from exc

    async def _call_json2(self, model: str, method: str, args: list, kwargs: dict[str, Any]) -> Any:
        # JSON-2 takes named arguments only; map the positional ones we use.
        body = dict(kwargs)
        if method in ("search_read", "search_count") and args:
            body["domain"] = args[0]
        elif method == "write" and len(args) == 2:
            body["ids"], body["vals"] = args[0], args[1]
        elif method == "create" and args:
            body["vals_list"] = args[0] if isinstance(args[0], list) else [args[0]]
        headers = {
            "Authorization": f"bearer {self._secret.get_secret_value()}",
            "X-Odoo-Database": self._db,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.post(f"{self._url}/json/2/{model}/{method}", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise OdooError(f"Odoo call {model}.{method} failed: {type(exc).__name__}.", code="unreachable") from exc
        if r.status_code in (401, 403):
            raise OdooError("Odoo rejected the configured API key.", code="auth")
        if r.status_code >= 400:
            try:
                message = r.json().get("message", "")
            except ValueError:
                message = ""
            raise OdooError(f"Odoo refused {model}.{method} ({r.status_code}): {message[:300]}", code="fault")
        return r.json()

    async def _existing_fields(self, spec: ResourceSpec) -> set[str]:
        if spec.model not in self._field_cache:
            fields = await self._call(spec.model, "fields_get", [], {"attributes": ["type"]})
            self._field_cache[spec.model] = set(fields)
        return self._field_cache[spec.model]

    # ----- OdooAdapter -----------------------------------------------------
    async def info(self) -> dict[str, Any]:
        base = {"mode": "live", "url": self._url, "database": self._db, "writes_enabled": self._allow_write}
        try:
            await self._connect()
        except OdooError as exc:
            return {**base, "connected": False, "error": str(exc)}
        return {**base, "connected": True, "server_version": self._version, "protocol": self._protocol}

    def _domain(self, spec: ResourceSpec, search, state, date_from, date_to) -> list:
        domain: list = [list(c) for c in spec.domain]
        if search:
            terms = [[f, "ilike", search] for f in spec.search_fields]
            domain += ["|"] * (len(terms) - 1) + terms
        if state and spec.state_field:
            domain.append([spec.state_field, "=", state])
        if spec.date_field and date_from:
            domain.append([spec.date_field, ">=", date_from.isoformat()])
        if spec.date_field and date_to:
            domain.append([spec.date_field, "<=", date_to.isoformat()])
        return domain

    def _normalise(self, spec: ResourceSpec, row: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"id": row.get("id")}
        for name, odoo_field in spec.fields.items():
            value = _m2o(row.get(odoo_field))
            mapping = spec.value_maps.get(name)
            if mapping and isinstance(value, str):
                value = mapping.get(value, value)
            if name == "status" and isinstance(value, bool):
                value = "active" if value else "archived"
            out[name] = value
        return out

    async def search(self, resource, *, search=None, state=None, date_from=None, date_to=None,
                     limit=50, offset=0):
        spec = get_spec(resource)
        existing = await self._existing_fields(spec)
        fields = [f for f in spec.fields.values() if f in existing]
        rows = await self._call(
            spec.model,
            "search_read",
            [self._domain(spec, search, state, date_from, date_to)],
            {"fields": fields, "limit": int(limit), "offset": int(offset), "order": spec.order},
        )
        return [self._normalise(spec, r) for r in rows]

    async def count(self, resource: str) -> int:
        spec = get_spec(resource)
        return int(await self._call(spec.model, "search_count", [[list(c) for c in spec.domain]], {}))

    async def write(self, resource, operation, record_id, values):
        validate_write(resource, operation, record_id, values)
        if not self._allow_write:
            raise OdooError("Odoo writes are disabled (ODOO_ALLOW_WRITE=false).", code="writes_disabled")
        spec = get_spec(resource)
        odoo_values = {spec.fields[k]: v for k, v in values.items()}
        if operation == "create":
            created = await self._call(spec.model, "create", [[odoo_values]], {})
            new_id = created[0] if isinstance(created, list) else created
            return {"id": new_id, "operation": "create"}
        await self._call(spec.model, "write", [[record_id], odoo_values], {})
        return {"id": record_id, "operation": "update"}


def settings_protocol(settings: Settings) -> str:
    return getattr(settings, "odoo_protocol", "auto")


def parse_date(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None
