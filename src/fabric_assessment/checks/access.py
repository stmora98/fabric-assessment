"""Shared guidance for API access failures."""
from __future__ import annotations


def access_recommendation(error: str | None, default: str) -> str:
    """Adds licensing guidance when an API explicitly reports UserNotLicensed."""
    if error and "usernotlicensed" in error.lower():
        return (
            "Asignar al usuario una licencia válida de Power BI/Fabric (normalmente "
            "Power BI Pro, PPU o una licencia Fabric elegible), mantener el rol "
            "Fabric Administrator o Power BI Administrator y volver a autenticar."
        )
    return default
