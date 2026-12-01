"""Fabric Tenant Assessment — read-only assessment toolkit for Microsoft Fabric tenants.

See README.md for usage. This package never performs write operations against a
customer tenant; collection calls are read-only. Fabric/Power BI inventory uses
GET, while Eventhouse uses the Kusto read-only query endpoint.
"""

__version__ = "2.0.0-rc.6"
