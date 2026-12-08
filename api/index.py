"""Vercel Python Serverless entrypoint for Sanad API.

AC-35.3: Fetches Azure Key Vault secrets in parallel once per cold start using
explicit ClientSecretCredential when service principal env vars are present
(avoiding DefaultAzureCredential's slow probe chain on Vercel).
"""

from __future__ import annotations

import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

logger = logging.getLogger("sanad.vercel")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "api"))
os.environ.setdefault("SANAD_REPO_ROOT", str(ROOT))

_kv_ms = 0.0
kv_uri = os.environ.get("SANAD_KEY_VAULT_URI")
if kv_uri:
    _kv_started = time.perf_counter()
    from azure.identity import ClientSecretCredential, DefaultAzureCredential
    from azure.keyvault.secrets import SecretClient

    tenant_id = os.environ.get("AZURE_TENANT_ID")
    client_id = os.environ.get("AZURE_CLIENT_ID")
    client_secret = os.environ.get("AZURE_CLIENT_SECRET")
    if tenant_id and client_id and client_secret:
        credential = ClientSecretCredential(
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret,
        )
    else:
        credential = DefaultAzureCredential()

    client = SecretClient(vault_url=kv_uri, credential=credential)
    secret_map = {
        "database-url": "SANAD_DATABASE_URL",
        "reviewer-pw": "SANAD_DEMO_REVIEWER_PASSWORD",
        "facility-pw": "SANAD_DEMO_MOCK_FACILITY_PASSWORD",
        "azure-openai-key": "SANAD_AZURE_OPENAI_API_KEY",
    }
    missing = [(kv, env) for kv, env in secret_map.items() if not os.environ.get(env)]

    def _fetch(item: tuple[str, str]) -> tuple[str, str | None]:
        kv_name, env_name = item
        try:
            return env_name, client.get_secret(kv_name).value
        except Exception as exc:  # noqa: BLE001
            logger.warning("Key Vault lookup failed for %s: %s", kv_name, type(exc).__name__)
            return env_name, None

    if missing:
        with ThreadPoolExecutor(max_workers=len(missing)) as pool:
            for env_name, value in pool.map(_fetch, missing):
                if value:
                    os.environ[env_name] = value
    _kv_ms = round((time.perf_counter() - _kv_started) * 1000, 1)

if not os.environ.get("SANAD_DATABASE_URL"):
    logger.warning("SANAD_DATABASE_URL is unset; falling back to /tmp/sanad.db (ephemeral)")
    os.environ["SANAD_DATABASE_URL"] = "sqlite:////tmp/sanad.db"

from sanad_api.main import create_app

app = create_app()
app.state.kv_cold_ms = _kv_ms
