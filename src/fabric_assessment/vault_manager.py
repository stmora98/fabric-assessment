"""Azure Key Vault integration for secrets management.

Provides secure credential loading, rotation, and fallback strategies for
production deployments. Supports managed identity and service principal auth.
"""

import os
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import asyncio

logger = logging.getLogger(__name__)


@dataclass
class VaultConfig:
    """Configuration for Key Vault access."""
    vault_url: str
    use_managed_identity: bool = True
    tenant_id: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    fallback_to_env: bool = True


class VaultManager:
    """Manages secrets from Azure Key Vault with rotation and fallback."""

    def __init__(self, config: VaultConfig):
        self.config = config
        self.cache: Dict[str, tuple[str, datetime]] = {}
        self.cache_ttl = timedelta(minutes=55)  # Rotate before 1h expiry
        self._client = None
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize Key Vault client (lazy loading)."""
        if self._initialized:
            return

        try:
            from azure.identity import ManagedIdentityCredential, ClientSecretCredential
            from azure.keyvault.secrets import SecretClient

            if self.config.use_managed_identity:
                credential = ManagedIdentityCredential()
                logger.info("Initialized Key Vault with managed identity")
            else:
                credential = ClientSecretCredential(
                    tenant_id=self.config.tenant_id,
                    client_id=self.config.client_id,
                    client_secret=self.config.client_secret
                )
                logger.info(f"Initialized Key Vault with service principal {self.config.client_id}")

            self._client = SecretClient(
                vault_url=self.config.vault_url,
                credential=credential
            )
            self._initialized = True
        except ImportError:
            logger.warning("azure-identity/azure-keyvault not installed. Using env vars only.")
            self._initialized = False

    async def get_secret(self, secret_name: str, force_refresh: bool = False) -> str:
        """Retrieve a secret from Key Vault with caching and fallback.

        Args:
            secret_name: Name of the secret (e.g., 'fabric-client-secret')
            force_refresh: Ignore cache and fetch fresh from vault

        Returns:
            Secret value (string)

        Raises:
            ValueError: If secret not found and no fallback available
        """
        if not force_refresh:
            cached_value, cache_time = self.cache.get(secret_name, (None, None))
            if cached_value and datetime.utcnow() - cache_time < self.cache_ttl:
                logger.debug(f"Cache hit for secret '{secret_name}'")
                return cached_value

        await self.initialize()

        value = None

        if self._initialized and self._client:
            try:
                secret = self._client.get_secret(secret_name)
                value = secret.value
                logger.info(f"Retrieved secret '{secret_name}' from Key Vault")
                self.cache[secret_name] = (value, datetime.utcnow())
                return value
            except Exception as e:
                logger.warning(f"Failed to fetch '{secret_name}' from Key Vault: {e}")

        if self.config.fallback_to_env:
            env_var = secret_name.upper().replace("-", "_")
            value = os.environ.get(env_var)
            if value:
                logger.info(f"Retrieved secret '{secret_name}' from env var {env_var}")
                self.cache[secret_name] = (value, datetime.utcnow())
                return value

        raise ValueError(
            f"Secret '{secret_name}' not found in Key Vault or env vars. "
            f"Set {secret_name.upper().replace('-', '_')} environment variable as fallback."
        )

    async def get_secret_json(self, secret_name: str) -> Dict[str, Any]:
        """Retrieve and parse a JSON secret.

        Useful for service principal credentials stored as JSON blob.

        Args:
            secret_name: Name of the JSON secret

        Returns:
            Parsed JSON dict

        Raises:
            json.JSONDecodeError: If secret is not valid JSON
        """
        value = await self.get_secret(secret_name)
        try:
            return json.loads(value)
        except json.JSONDecodeError as e:
            logger.error(f"Secret '{secret_name}' is not valid JSON: {e}")
            raise

    async def rotate_secret(self, secret_name: str) -> None:
        """Force refresh of a cached secret."""
        if secret_name in self.cache:
            del self.cache[secret_name]
        await self.get_secret(secret_name, force_refresh=True)

    async def clear_cache(self) -> None:
        """Clear all cached secrets."""
        self.cache.clear()
        logger.info("Cleared secret cache")

    async def get_multiple(self, *secret_names: str) -> Dict[str, str]:
        """Retrieve multiple secrets in parallel.

        Args:
            *secret_names: Variable number of secret names

        Returns:
            Dict mapping secret_name -> value
        """
        tasks = [self.get_secret(name) for name in secret_names]
        values = await asyncio.gather(*tasks)
        return dict(zip(secret_names, values))

    async def health_check(self) -> bool:
        """Verify Key Vault connectivity.

        Returns:
            True if vault is reachable, False otherwise
        """
        try:
            await self.initialize()
            if self._initialized and self._client:
                _ = self._client.get_secret("health-check-dummy")
            return True
        except Exception as e:
            logger.warning(f"Key Vault health check failed: {e}")
            return False


class SecureAssessmentConfig:
    """Loads assessment config with secrets from Key Vault."""

    def __init__(self, vault_manager: VaultManager):
        self.vault = vault_manager

    async def load_fabric_credentials(self) -> Dict[str, str]:
        """Load Fabric/Power BI credentials from vault.

        Expected secrets:
        - fabric-tenant-id: Azure tenant ID
        - fabric-client-id: Service principal client ID
        - fabric-client-secret: Service principal secret

        Returns:
            Dict with tenant_id, client_id, client_secret
        """
        secrets = await self.vault.get_multiple(
            "fabric-tenant-id",
            "fabric-client-id",
            "fabric-client-secret"
        )
        return {
            "tenant_id": secrets["fabric-tenant-id"],
            "client_id": secrets["fabric-client-id"],
            "client_secret": secrets["fabric-client-secret"]
        }

    async def load_storage_credentials(self) -> Dict[str, str]:
        """Load Azure Storage credentials from vault.

        Expected secrets:
        - storage-account-name: Storage account name
        - storage-account-key: Storage account key (or SAS token)

        Returns:
            Dict with account_name, account_key
        """
        secrets = await self.vault.get_multiple(
            "storage-account-name",
            "storage-account-key"
        )
        return {
            "account_name": secrets["storage-account-name"],
            "account_key": secrets["storage-account-key"]
        }

    async def load_appinsights_config(self) -> Dict[str, str]:
        """Load Application Insights config from vault.

        Expected secrets:
        - appinsights-connection-string: Connection string for telemetry

        Returns:
            Dict with connection_string
        """
        conn_str = await self.vault.get_secret("appinsights-connection-string")
        return {"connection_string": conn_str}

    async def audit_log_access(self, secret_name: str, reason: str = "") -> None:
        """Log when a secret was accessed (for audit trail).

        In production, send to Azure Audit Logs or SIEM.

        Args:
            secret_name: Name of secret accessed
            reason: Why the secret was needed
        """
        timestamp = datetime.utcnow().isoformat()
        logger.warning(
            f"[AUDIT] Secret accessed: {secret_name} | Reason: {reason} | Time: {timestamp}"
        )
