"""Authentication for the Fabric Tenant Assessment.

Default mode is a delegated device-code login (MSAL public client) using
read-only scopes only. Certificate authentication is also available as an
advanced mode for managed automation.

No token is ever written to disk. No credentials are cached between runs.
"""
from __future__ import annotations

import logging
import os
import base64
import binascii
import json
import webbrowser
from dataclasses import dataclass, field
from typing import Any, Callable
from pathlib import Path

import msal

logger = logging.getLogger("fabric_assessment.auth")

# Resource-specific admin API scopes. Read-only only — never request a
# ReadWrite scope from this tool.
POWERBI_READ_ONLY_SCOPES = [
    "https://analysis.windows.net/powerbi/api/Tenant.Read.All",
    "https://analysis.windows.net/powerbi/api/Capacity.Read.All",
    "https://analysis.windows.net/powerbi/api/Dataset.Read.All",
]
FABRIC_READ_ONLY_SCOPES = [
    "https://api.fabric.microsoft.com/Tenant.Read.All",
    "https://api.fabric.microsoft.com/Workspace.Read.All",
]
KUSTO_READ_ONLY_SCOPES = ["https://api.kusto.windows.net/.default"]

# The production app registration must be owned by the partner/customer.
# The previous Microsoft first-party client is intentionally not used: Entra ID
# requires API-owner preauthorization for that client/resource combination.
PUBLIC_CLIENT_ID_ENV = "FABRIC_ASSESSMENT_CLIENT_ID"
LEGACY_FIRST_PARTY_CLIENT_ID = "1950a258-227b-4e31-a9cf-717495945fc2"

AUTHORITY_TEMPLATE = "https://login.microsoftonline.com/{tenant}"


@dataclass
class AuthResult:
    access_token: str
    fabric_access_token: str
    account: dict | None
    scopes: list[str]
    capacity_access_token: str | None = None
    _msal_app: Any = field(default=None, repr=False, compare=False)
    _msal_account: dict | None = field(default=None, repr=False, compare=False)
    _delegated: bool = field(default=True, repr=False, compare=False)


def _authority(tenant_id: str | None) -> str:
    return AUTHORITY_TEMPLATE.format(tenant=tenant_id or "organizations")


def _public_client_id(client_id: str | None) -> str:
    configured = (client_id or os.environ.get(PUBLIC_CLIENT_ID_ENV) or "").strip()
    if not configured:
        raise RuntimeError(
            f"Production authentication requires {PUBLIC_CLIENT_ID_ENV}. "
            "Set it to the Application (client) ID of your own multi-tenant "
            "Entra app registration."
        )
    if configured.lower() == LEGACY_FIRST_PARTY_CLIENT_ID:
        raise RuntimeError(
            f"{PUBLIC_CLIENT_ID_ENV} points to Microsoft's unsupported first-party "
            "client. Use the Application (client) ID of your own Entra app registration."
        )
    return configured


def login_device_code(
    tenant_id: str | None = None,
    client_id: str | None = None,
    on_code: "callable | None" = None,
) -> AuthResult:
    """Device-code login for headless environments (no local browser).

    `on_code`, if given, receives the human-readable instructions string
    (device code + verification URL) instead of printing to stdout — used by
    the local web UI to surface the code on-screen. Falls back to printing
    when no callback is supplied (CLI usage).
    """
    app = msal.PublicClientApplication(
        _public_client_id(client_id),
        authority=_authority(tenant_id),
    )
    flow = app.initiate_device_flow(scopes=POWERBI_READ_ONLY_SCOPES)
    if "user_code" not in flow:
        raise RuntimeError(f"Failed to create device flow: {flow}")
    _show_device_code(flow, on_code=on_code)
    powerbi_result = app.acquire_token_by_device_flow(flow)
    fabric_result = None
    accounts = app.get_accounts()
    if accounts:
        fabric_result = app.acquire_token_silent(
            FABRIC_READ_ONLY_SCOPES,
            account=accounts[0],
        )
    if not fabric_result or "access_token" not in fabric_result:
        fabric_flow = app.initiate_device_flow(scopes=FABRIC_READ_ONLY_SCOPES)
        if "user_code" not in fabric_flow:
            raise RuntimeError(f"Failed to create Fabric device flow: {fabric_flow}")
        _show_device_code(
            fabric_flow,
            on_code=on_code,
            prefix="Ahora autoriza el acceso de Microsoft Fabric:\n",
        )
        fabric_result = app.acquire_token_by_device_flow(fabric_flow)
    else:
        logger.info("Microsoft Fabric token acquired silently from the Power BI sign-in.")
    return _finish_pair(
        powerbi_result,
        fabric_result,
        msal_app=app,
        msal_account=accounts[0] if accounts else None,
        delegated=True,
    )


def _show_device_code(
    flow: dict,
    *,
    on_code: "callable | None" = None,
    prefix: str = "",
) -> None:
    message = prefix + flow["message"]
    if on_code:
        on_code(message)
    else:
        print(message, flush=True)  # noqa: T201 — intentional user-facing instruction
    verification_uri = flow.get("verification_uri_complete") or flow.get("verification_uri")
    if verification_uri:
        webbrowser.open(verification_uri)


def login_service_principal_certificate() -> AuthResult:
    """Advanced certificate-based confidential client credentials flow.

    Reads credentials from environment variables — never from CLI arguments.
    Expects a PEM private key and thumbprint; the private key remains in the
    customer's protected file.
    """
    client_id = os.environ.get(PUBLIC_CLIENT_ID_ENV)
    tenant_id = os.environ.get("FABRIC_ASSESSMENT_TENANT_ID")
    certificate_path = os.environ.get("FABRIC_ASSESSMENT_CERTIFICATE_PATH")
    thumbprint = os.environ.get("FABRIC_ASSESSMENT_CERTIFICATE_THUMBPRINT")
    if not all([client_id, tenant_id, certificate_path, thumbprint]):
        raise RuntimeError(
            "Certificate mode requires FABRIC_ASSESSMENT_CLIENT_ID, "
            "FABRIC_ASSESSMENT_TENANT_ID, FABRIC_ASSESSMENT_CERTIFICATE_PATH "
            "and FABRIC_ASSESSMENT_CERTIFICATE_THUMBPRINT."
        )
    try:
        private_key = Path(certificate_path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            f"Could not read the certificate private key file: {certificate_path}"
        ) from exc
    client_credential = {
        "private_key": private_key,
        "thumbprint": thumbprint,
    }
    app = msal.ConfidentialClientApplication(
        client_id,
        authority=_authority(tenant_id),
        client_credential=client_credential,
    )
    # App-only scope form for client credentials flow.
    powerbi_result = app.acquire_token_for_client(
        scopes=["https://analysis.windows.net/powerbi/api/.default"]
    )
    fabric_result = app.acquire_token_for_client(
        scopes=["https://api.fabric.microsoft.com/.default"]
    )
    return _finish_pair(
        powerbi_result,
        fabric_result,
        msal_app=app,
        delegated=False,
    )


def acquire_kusto_token(
    auth_result: AuthResult,
    on_code: Callable[[str], None] | None = None,
) -> str:
    """Acquire an Azure Data Explorer token from the existing in-memory MSAL session."""
    app = auth_result._msal_app
    if app is None:
        raise RuntimeError(
            "La sesión de autenticación no permite solicitar el token de Eventhouse."
        )

    if not auth_result._delegated:
        result = app.acquire_token_for_client(scopes=KUSTO_READ_ONLY_SCOPES)
    else:
        result = None
        if auth_result._msal_account:
            result = app.acquire_token_silent(
                KUSTO_READ_ONLY_SCOPES,
                account=auth_result._msal_account,
            )
        if not result or "access_token" not in result:
            flow = app.initiate_device_flow(scopes=KUSTO_READ_ONLY_SCOPES)
            if "user_code" not in flow:
                raise RuntimeError(f"Failed to create Eventhouse device flow: {flow}")
            _show_device_code(
                flow,
                on_code=on_code,
                prefix="Ahora autoriza el acceso de solo lectura a Eventhouse/KQL:\n",
            )
            result = app.acquire_token_by_device_flow(flow)
        else:
            logger.info("Eventhouse token acquired silently from the existing sign-in.")

    token_result = _finish(result, "Eventhouse/KQL", KUSTO_READ_ONLY_SCOPES)
    return token_result.access_token


def _finish(result: dict, resource: str, scopes: list[str]) -> AuthResult:
    if "access_token" not in result:
        raise RuntimeError(
            f"{resource} authentication failed: {result.get('error')} - "
            f"{result.get('error_description')}"
        )
    diagnostics = _token_diagnostics(result["access_token"])
    logger.info(
        "%s token tenant=%s audience=%s delegated_scopes=%s app_roles=%s",
        resource,
        diagnostics.get("tid", "<unavailable>"),
        diagnostics.get("aud", "<unavailable>"),
        diagnostics.get("scp", "<unavailable>"),
        diagnostics.get("roles", "<none>"),
    )
    return AuthResult(
        access_token=result["access_token"],
        fabric_access_token=result["access_token"],
        account=result.get("id_token_claims"),
        scopes=result.get("scope", "").split() if isinstance(result.get("scope"), str) else scopes,
        capacity_access_token=None,
    )


def _token_diagnostics(access_token: str) -> dict[str, object]:
    """Read non-secret JWT claims for troubleshooting without logging the token."""
    parts = access_token.split(".")
    if len(parts) != 3:
        return {}
    try:
        payload = parts[1] + ("=" * (-len(parts[1]) % 4))
        claims = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return {
        "aud": claims.get("aud"),
        "scp": claims.get("scp"),
        "roles": claims.get("roles"),
        "tid": claims.get("tid"),
    }


def _finish_pair(
    powerbi_result: dict,
    fabric_result: dict,
    *,
    msal_app: Any = None,
    msal_account: dict | None = None,
    delegated: bool = True,
) -> AuthResult:
    powerbi = _finish(powerbi_result, "Power BI", POWERBI_READ_ONLY_SCOPES)
    fabric = _finish(fabric_result, "Microsoft Fabric", FABRIC_READ_ONLY_SCOPES)
    return AuthResult(
        access_token=powerbi.access_token,
        fabric_access_token=fabric.access_token,
        account=powerbi.account,
        scopes=powerbi.scopes + fabric.scopes,
        capacity_access_token=None,
        _msal_app=msal_app,
        _msal_account=msal_account,
        _delegated=delegated,
    )
