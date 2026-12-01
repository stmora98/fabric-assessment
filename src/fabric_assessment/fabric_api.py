"""Thin, read-only wrappers over the Fabric / Power BI Admin REST APIs.

Every function here issues a single HTTP GET (paginated where the API
supports it). Nothing in this module ever issues POST/PUT/PATCH/DELETE.
"""
from __future__ import annotations

import logging
import email.utils
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

import requests

logger = logging.getLogger("fabric_assessment.fabric_api")

FABRIC_API_BASE = "https://api.fabric.microsoft.com/v1"
POWERBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"


class FabricApiError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        url: str,
        status_code: int | None = None,
        attempts: int = 0,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status_code = status_code
        self.attempts = attempts
        self.retryable = retryable


@dataclass
class FabricClient:
    access_token: str
    fabric_access_token: str | None = None
    capacity_access_token: str | None = None
    timeout_seconds: int = 60
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0
    # Minimum delay (seconds) enforced before every GET, regardless of retries.
    # Used to run the technical (Nivel 2) pass gently during off-peak windows
    # instead of bursting requests against production Fabric/Power BI APIs.
    min_request_interval_seconds: float = 0.0
    _last_request_at: float = field(default=0.0, init=False, repr=False)

    def _throttle(self) -> None:
        if self.min_request_interval_seconds <= 0:
            return
        elapsed = time.time() - self._last_request_at
        remaining = self.min_request_interval_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)
        self._last_request_at = time.time()

    def _headers(self, url: str) -> dict:
        if (
            url.startswith(POWERBI_API_BASE)
            and (
                url.endswith("/workloads")
                or "/groups/" in url and "/datasets" in url
            )
            and self.capacity_access_token
        ):
            token = self.capacity_access_token
        else:
            token = self.fabric_access_token if url.startswith(FABRIC_API_BASE) else self.access_token
        if not token:
            raise FabricApiError("No hay token disponible para la API solicitada.", url=url)
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _get(self, url: str, params: dict | None = None) -> dict:
        last_error: Exception | None = None
        last_status: int | None = None
        retryable_statuses = {408, 429, 500, 502, 503, 504}
        for attempt in range(1, self.max_retries + 1):
            try:
                self._throttle()
                resp = requests.get(
                    url, headers=self._headers(url), params=params, timeout=self.timeout_seconds
                )
                last_status = resp.status_code
                if resp.status_code in retryable_statuses:
                    if attempt == self.max_retries:
                        break
                    delay = self._retry_delay(resp, attempt)
                    logger.warning(
                        "GET %s returned %s (attempt %s/%s), retrying in %.1fs",
                        url, resp.status_code, attempt, self.max_retries, delay,
                    )
                    time.sleep(delay)
                    continue
                if resp.status_code >= 400:
                    challenge = resp.headers.get("WWW-Authenticate")
                    body = resp.text.strip().replace("\n", " ")
                    body_detail = f"; body: {body[:500]}" if body else ""
                    detail = (
                        (f"; WWW-Authenticate: {challenge}" if challenge else "")
                        + body_detail
                    )
                    raise FabricApiError(
                        f"GET {url} returned HTTP {resp.status_code}{detail}",
                        url=url,
                        status_code=resp.status_code,
                        attempts=attempt,
                        retryable=False,
                    )
                try:
                    return resp.json()
                except ValueError as exc:
                    raise FabricApiError(
                        f"GET {url} returned invalid JSON",
                        url=url,
                        status_code=resp.status_code,
                        attempts=attempt,
                    ) from exc
            except requests.RequestException as exc:  # noqa: PERF203
                last_error = exc
                if attempt == self.max_retries:
                    break
                delay = min(self.retry_backoff_seconds * (2 ** (attempt - 1)), 30)
                logger.warning(
                    "GET %s failed (attempt %s/%s), retrying in %.1fs: %s",
                    url, attempt, self.max_retries, delay, exc,
                )
                time.sleep(delay)
        retryable = last_status in retryable_statuses or (
            last_status is None and last_error is not None
        )
        detail = f": {last_error}" if last_error else ""
        status_detail = f" (HTTP {last_status})" if last_status else ""
        raise FabricApiError(
            f"GET {url} failed after {self.max_retries} attempts{status_detail}{detail}",
            url=url,
            status_code=last_status,
            attempts=self.max_retries,
            retryable=retryable,
        )

    def _retry_delay(self, response: requests.Response, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                return max(0.0, min(float(retry_after), 120.0))
            except ValueError:
                try:
                    retry_at = email.utils.parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    return max(0.0, min(
                        (retry_at - datetime.now(timezone.utc)).total_seconds(), 120.0
                    ))
                except (TypeError, ValueError, OverflowError):
                    logger.warning("Invalid Retry-After header from %s: %r", response.url, retry_after)
        return min(self.retry_backoff_seconds * (2 ** (attempt - 1)), 30)

    def _get_paginated(self, url: str, params: dict | None = None, items_key: str = "value") -> list[dict]:
        items: list[dict] = []
        next_url: str | None = url
        next_params = dict(params or {})
        while next_url:
            data = self._get(next_url, next_params)
            items.extend(data.get(items_key, []))
            next_url = data.get("continuationUri") or data.get("@odata.nextLink")
            next_params = {}  # continuation URLs are already fully qualified
        return items

    # ---- Capacity ----------------------------------------------------

    def list_capacities(self) -> list[dict]:
        """List capacities using Fabric first and the Power BI admin route as fallback.

        Some tenants expose the capacity inventory only through the Power BI
        admin API even when the rest of the Fabric admin surface is available.
        """
        try:
            return self._get_paginated(
                f"{FABRIC_API_BASE}/admin/capacities",
                items_key="capacities",
            )
        except FabricApiError as exc:
            if exc.status_code != 404:
                raise
            return self._get_paginated(
                f"{POWERBI_API_BASE}/admin/capacities",
                items_key="value",
            )

    def get_capacity_workloads(self, capacity_id: str) -> dict:
        """GET .../admin/capacities/{id}/workloads — enabled workloads/SKU features."""
        return self._get(f"{POWERBI_API_BASE}/admin/capacities/{capacity_id}/workloads")

    def list_workspace_datasets(self, workspace_id: str) -> list[dict]:
        """List Power BI semantic models in a workspace using the delegated token."""
        return self._get_paginated(
            f"{POWERBI_API_BASE}/groups/{workspace_id}/datasets",
            items_key="value",
        )

    # ---- Workspaces ----------------------------------------------------

    def list_workspaces(self) -> list[dict]:
        """GET /v1/admin/workspaces — full workspace inventory (all types)."""
        return self._get_paginated(
            f"{FABRIC_API_BASE}/admin/workspaces",
            items_key="workspaces",
        )

    def list_workspace_items(self, workspace_id: str) -> list[dict]:
        """GET /v1/admin/workspaces/{id}/items — items in a workspace."""
        return self._get_paginated(f"{FABRIC_API_BASE}/workspaces/{workspace_id}/items")

    def list_kql_databases(self, workspace_id: str) -> list[dict]:
        """List KQL databases visible to the signed-in user in a workspace."""
        return self._get_paginated(
            f"{FABRIC_API_BASE}/workspaces/{workspace_id}/kqlDatabases"
        )

    def list_workspace_items_admin(self, workspace_id: str) -> list[dict]:
        """Read Power BI artifacts through the tenant-admin workspace endpoint.

        This fallback does not expose every Fabric-native item type, but avoids
        requiring a Viewer assignment when the Fabric Core items endpoint returns
        401 for an otherwise visible workspace.
        """
        data = self._get(
            f"{POWERBI_API_BASE}/admin/groups/{workspace_id}",
            params={"$expand": "reports,datasets,dataflows,dashboards,workbooks"},
        )
        item_types = (
            ("reports", "Report"),
            ("datasets", "SemanticModel"),
            ("dataflows", "Dataflow"),
            ("dashboards", "Dashboard"),
            ("workbooks", "Workbook"),
        )
        items: list[dict] = []
        for collection_name, item_type in item_types:
            for item in data.get(collection_name, []) or []:
                items.append(
                    {
                        "id": item.get("id") or item.get("objectId") or "",
                        "displayName": item.get("name") or item.get("displayName") or "",
                        "type": item_type,
                        "source": "powerbi_admin",
                    }
                )
        return items

    def get_workspace_users(self, workspace_id: str) -> list[dict]:
        """GET .../admin/groups/{id}/users — role assignments for a workspace."""
        return self._get_paginated(f"{POWERBI_API_BASE}/admin/groups/{workspace_id}/users")

    # ---- Domains ----------------------------------------------------

    def list_domains(self) -> list[dict]:
        """GET /v1/admin/domains — Fabric domains and sub-domains."""
        return self._get_paginated(f"{FABRIC_API_BASE}/admin/domains", items_key="domains")

    # ---- Tenant settings / governance ----------------------------------------------------

    def get_tenant_settings(self) -> list[dict]:
        """GET .../admin/tenantsettings — all tenant switches (export, sharing,
        endorsement, audit log, etc.).

        Fabric is the canonical endpoint. Some tenants still expose the
        legacy Power BI route, so a 404 falls back without masking other
        authorization or transport failures.
        """
        try:
            data = self._get(f"{FABRIC_API_BASE}/admin/tenantsettings")
        except FabricApiError as exc:
            if exc.status_code != 404:
                raise
            data = self._get(f"{POWERBI_API_BASE}/admin/tenantsettings")
        return data.get("tenantSettings", [])

    def get_delegated_tenant_setting_overrides(self) -> list[dict]:
        """GET delegated tenant setting overrides configured by capacity admins."""
        return self._get_paginated(
            f"{FABRIC_API_BASE}/admin/capacities/delegatedTenantSettingOverrides"
        )

    # ---- Connectivity ----------------------------------------------------

    def list_gateways(self) -> list[dict]:
        """GET .../admin/gateways — on-premises/VNet data gateways registered."""
        return self._get_paginated(f"{POWERBI_API_BASE}/admin/gateways")

    def list_datasources(self, gateway_id: str) -> list[dict]:
        return self._get_paginated(f"{POWERBI_API_BASE}/admin/gateways/{gateway_id}/datasources")

    # ---- Activity / audit (governance, lifecycle) ----------------------------------------------------

    def get_activity_events(self, start_datetime: str, end_datetime: str) -> list[dict]:
        """GET .../admin/activityevents — audit log events (bounded window).

        Used for lifecycle/governance checks (e.g. audit logging enabled and
        actually producing events). Only ever read, never filtered/exported
        beyond aggregate counts in the report.
        """
        params = {"startDateTime": f"'{start_datetime}'", "endDateTime": f"'{end_datetime}'"}
        return self._get_paginated(
            f"{POWERBI_API_BASE}/admin/activityevents",
            params=params,
            items_key="activityEventEntities",
        )

    # ---- ALM / lifecycle maturity ----------------------------------------------------

    def discover_git_connections(self) -> list[dict]:
        """GET /v1/admin/workspaces/discoverGitConnections — workspaces with an
        active Git (Azure DevOps/GitHub) connection, tenant-wide."""
        return self._get_paginated(f"{FABRIC_API_BASE}/admin/workspaces/discoverGitConnections")

    def list_deployment_pipelines(self) -> list[dict]:
        """GET .../admin/pipelines — deployment pipelines (dev/test/prod
        promotion) visible to the tenant admin."""
        return self._get_paginated(f"{POWERBI_API_BASE}/admin/pipelines")

    # ---- Technical health (Nivel 2) ----------------------------------------------------
    #
    # "Get Refreshables" is a tenant-wide admin endpoint that returns
    # aggregate refresh health for every dataset and dataflow the admin can
    # see: refresh count, failure count, average/median duration, size, and
    # last refresh timestamp. It only exposes metadata/statistics — never the
    # underlying business data — and uses the same Capacity.Read.All /
    # Tenant.Read.All scopes already required for Nivel 1, so no additional
    # consent is needed to enable the technical pass.

    def list_refreshables(self, top: int = 5000) -> list[dict]:
        """GET /v1.0/myorg/admin/capacities/refreshables — tenant-wide refresh
        health (datasets + dataflows): refresh counts/failures, average and
        median duration, size, and last refresh time.
        """
        params = {
            "$top": top,
            "$expand": "capacity,group",
        }
        return self._get_paginated(
            f"{POWERBI_API_BASE}/admin/capacities/refreshables", params=params
        )
