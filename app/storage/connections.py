"""SQLite persistence for multiple saved AI API connections (PySide6-free).

Non-sensitive connection metadata lives in ``ai_connections`` while API keys
are encrypted with :class:`app.storage.secrets.SecretProtector` (Windows DPAPI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import threading
from typing import Any, Mapping
import uuid

from app.ai.providers.catalog import get_provider_spec
from app.ai.providers.factory import ConnectionConfig

from .database import Database
from .secrets import SecretProtector, SecretStorageError, is_protected_secret

_KEY_ACTIVE_CONNECTION_ID = "ai.active_connection_id"
_KEY_FALLBACK_ENABLED = "ai.fallback_enabled"
_KEY_FALLBACK_CONNECTION_ID = "ai.fallback_connection_id"
_KEY_LEGACY_MIGRATED = "ai.legacy_connections_migrated"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class SavedConnection:
    """Non-sensitive metadata for a saved AI API connection."""

    id: str
    name: str
    category: str  # "online" | "local"
    provider_id: str
    model: str = ""
    base_url: str = ""
    account_id: str = ""
    has_api_key: bool = False
    options: dict[str, Any] = field(default_factory=dict)
    last_status: str = ""
    last_status_message: str = ""
    last_tested_at: str | None = None
    created_at: str = ""
    updated_at: str = ""

    def to_connection_config(self) -> ConnectionConfig:
        """Convert to runtime :class:`ConnectionConfig` (no secrets included)."""
        return ConnectionConfig(
            id=self.id,
            name=self.name,
            category=self.category,
            provider_id=self.provider_id,
            model=self.model,
            base_url=self.base_url,
            account_id=self.account_id,
            options=dict(self.options),
        )


class AIConnectionStore:
    """Thread-safe CRUD store for Online and Local AI connections."""

    def __init__(
        self,
        db: Database,
        *,
        protector: SecretProtector | None = None,
    ) -> None:
        self._db = db
        self._protector = protector or SecretProtector()
        self._lock = threading.RLock()

    # ----------------------------------------------------------- internal IO
    def _get_app_setting(self, key: str, default: Any = None) -> Any:
        row = self._db.fetchone("SELECT value_json FROM app_settings WHERE key = ?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except Exception:
            return default

    def _set_app_setting(self, key: str, value: Any) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value_json) VALUES (?, ?)",
                (key, json.dumps(value)),
            )

    @staticmethod
    def _row_to_connection(row) -> SavedConnection:
        try:
            opts = json.loads(row["options_json"] or "{}")
            if not isinstance(opts, dict):
                opts = {}
        except Exception:
            opts = {}
        return SavedConnection(
            id=str(row["id"]),
            name=str(row["name"]),
            category=str(row["category"]),
            provider_id=str(row["provider_id"]),
            model=str(row["model"] or ""),
            base_url=str(row["base_url"] or ""),
            account_id=str(row["account_id"] or ""),
            has_api_key=is_protected_secret(row["encrypted_api_key"] or ""),
            options=opts,
            last_status=str(row["last_status"] or ""),
            last_status_message=str(row["last_status_message"] or ""),
            last_tested_at=row["last_tested_at"],
            created_at=str(row["created_at"] or ""),
            updated_at=str(row["updated_at"] or ""),
        )

    # ------------------------------------------------------------------ CRUD
    def list_connections(self, category: str | None = None) -> list[SavedConnection]:
        """Return saved connections ordered by creation/update (most recent first)."""
        with self._lock:
            if category in ("online", "local"):
                rows = self._db.fetchall(
                    "SELECT * FROM ai_connections WHERE category = ? ORDER BY created_at ASC, name ASC",
                    (category,),
                )
            else:
                rows = self._db.fetchall(
                    "SELECT * FROM ai_connections ORDER BY category ASC, created_at ASC, name ASC"
                )
            return [self._row_to_connection(row) for row in rows]

    def get_connection(self, connection_id: str) -> SavedConnection | None:
        """Return metadata for ``connection_id``, or None if missing."""
        cid = (connection_id or "").strip()
        if not cid:
            return None
        with self._lock:
            row = self._db.fetchone("SELECT * FROM ai_connections WHERE id = ?", (cid,))
            return self._row_to_connection(row) if row is not None else None

    def get_api_key(self, connection_id: str) -> str:
        """Decrypt and return the API key for ``connection_id`` (empty if unset)."""
        cid = (connection_id or "").strip()
        if not cid:
            return ""
        with self._lock:
            row = self._db.fetchone(
                "SELECT encrypted_api_key FROM ai_connections WHERE id = ?",
                (cid,),
            )
            if row is None:
                return ""
            token = str(row[0] or "")
            if not token:
                return ""
            try:
                return self._protector.unprotect(token)
            except SecretStorageError:
                return ""

    def add_connection(
        self,
        *,
        name: str,
        provider_id: str,
        category: str | None = None,
        model: str = "",
        base_url: str = "",
        account_id: str = "",
        api_key: str = "",
        options: Mapping[str, Any] | None = None,
        activate: bool = False,
        last_status: str = "",
        last_status_message: str = "",
    ) -> SavedConnection:
        """Create and persist a new connection with a unique ID."""
        spec = get_provider_spec(provider_id)
        if spec is None:
            raise ValueError(f"Unknown AI provider: {provider_id!r}")

        resolved_category = spec.category
        if category is not None and category != resolved_category:
            raise ValueError(
                f"Provider {spec.display_name!r} belongs to '{resolved_category}', not '{category}'."
            )

        clean_name = (name or "").strip() or spec.display_name
        clean_model = (model or "").strip()
        clean_base_url = (base_url or "").strip() or spec.default_base_url
        clean_account_id = (account_id or "").strip()
        clean_options = dict(options or {})
        encrypted = self._protector.protect(api_key) if (api_key or "").strip() else ""

        now = _utc_now()
        conn_id = f"{spec.id}_{uuid.uuid4().hex[:10]}"
        tested_at = now if last_status else None

        with self._lock:
            with self._db.transaction() as db_conn:
                db_conn.execute(
                    """
                    INSERT INTO ai_connections (
                        id, name, category, provider_id, model, base_url, account_id,
                        encrypted_api_key, options_json, last_status, last_status_message,
                        last_tested_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        conn_id,
                        clean_name,
                        resolved_category,
                        spec.id,
                        clean_model,
                        clean_base_url,
                        clean_account_id,
                        encrypted,
                        json.dumps(clean_options),
                        str(last_status or ""),
                        str(last_status_message or ""),
                        tested_at,
                        now,
                        now,
                    ),
                )
            if activate:
                self.set_active_connection(conn_id)
        created = self.get_connection(conn_id)
        assert created is not None
        return created

    def update_connection(
        self,
        connection_id: str,
        *,
        name: str | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        account_id: str | None = None,
        api_key: str | None = None,
        clear_api_key: bool = False,
        options: Mapping[str, Any] | None = None,
        last_status: str | None = None,
        last_status_message: str | None = None,
    ) -> SavedConnection:
        """Update an existing connection without erasing its stored API key unless requested."""
        with self._lock:
            row = self._db.fetchone("SELECT * FROM ai_connections WHERE id = ?", (connection_id,))
            if row is None:
                raise KeyError(f"Connection not found: {connection_id}")

            existing = self._row_to_connection(row)
            target_provider = (provider_id or existing.provider_id).strip()
            spec = get_provider_spec(target_provider)
            if spec is None:
                raise ValueError(f"Unknown AI provider: {target_provider!r}")

            new_name = existing.name if name is None else ((name or "").strip() or spec.display_name)
            new_model = existing.model if model is None else (model or "").strip()
            new_base_url = (
                existing.base_url
                if base_url is None
                else ((base_url or "").strip() or spec.default_base_url)
            )
            new_account_id = (
                existing.account_id if account_id is None else (account_id or "").strip()
            )
            new_options = dict(existing.options) if options is None else dict(options)

            encrypted = str(row["encrypted_api_key"] or "")
            if clear_api_key:
                encrypted = ""
            elif api_key is not None and api_key.strip():
                encrypted = self._protector.protect(api_key)

            new_status = existing.last_status if last_status is None else str(last_status)
            new_msg = (
                existing.last_status_message
                if last_status_message is None
                else str(last_status_message)
            )
            now = _utc_now()
            tested_at = now if last_status is not None else existing.last_tested_at

            with self._db.transaction() as db_conn:
                db_conn.execute(
                    """
                    UPDATE ai_connections
                    SET name = ?, category = ?, provider_id = ?, model = ?, base_url = ?,
                        account_id = ?, encrypted_api_key = ?, options_json = ?,
                        last_status = ?, last_status_message = ?, last_tested_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_name,
                        spec.category,
                        spec.id,
                        new_model,
                        new_base_url,
                        new_account_id,
                        encrypted,
                        json.dumps(new_options),
                        new_status,
                        new_msg,
                        tested_at,
                        now,
                        connection_id,
                    ),
                )
        updated = self.get_connection(connection_id)
        assert updated is not None
        return updated

    def delete_connection(self, connection_id: str) -> bool:
        """Delete ``connection_id`` and its encrypted credential; clear active/fallback if referenced."""
        cid = (connection_id or "").strip()
        if not cid:
            return False
        with self._lock:
            with self._db.transaction() as db_conn:
                cur = db_conn.execute("DELETE FROM ai_connections WHERE id = ?", (cid,))
                deleted = cur.rowcount > 0
            if deleted:
                if self.get_active_connection_id() == cid:
                    self.set_active_connection(None)
                fb_enabled, fb_id = self.get_fallback_settings()
                if fb_id == cid:
                    self.set_fallback_settings(False, None)
                elif fb_enabled and not fb_id:
                    self.set_fallback_settings(False, None)
            return deleted

    def record_test_result(
        self,
        connection_id: str,
        status: str,
        message: str,
    ) -> SavedConnection | None:
        """Persist the latest test status for a saved connection."""
        with self._lock:
            if self.get_connection(connection_id) is None:
                return None
            return self.update_connection(
                connection_id,
                last_status=status,
                last_status_message=message,
            )

    # ------------------------------------------------------ active / fallback
    def get_active_connection_id(self) -> str | None:
        with self._lock:
            val = self._get_app_setting(_KEY_ACTIVE_CONNECTION_ID, None)
            if not isinstance(val, str) or not val.strip():
                return None
            if self.get_connection(val) is None:
                return None
            return val

    def get_active_connection(self) -> SavedConnection | None:
        cid = self.get_active_connection_id()
        return self.get_connection(cid) if cid else None

    def set_active_connection(self, connection_id: str | None) -> None:
        with self._lock:
            if connection_id is None:
                self._set_app_setting(_KEY_ACTIVE_CONNECTION_ID, None)
                return
            if self.get_connection(connection_id) is None:
                raise KeyError(f"Connection not found: {connection_id}")
            self._set_app_setting(_KEY_ACTIVE_CONNECTION_ID, connection_id)

    def get_fallback_settings(self) -> tuple[bool, str | None]:
        with self._lock:
            enabled = bool(self._get_app_setting(_KEY_FALLBACK_ENABLED, False))
            cid = self._get_app_setting(_KEY_FALLBACK_CONNECTION_ID, None)
            if not isinstance(cid, str) or not cid.strip() or self.get_connection(cid) is None:
                return False, None
            return enabled, cid

    def set_fallback_settings(self, enabled: bool, connection_id: str | None = None) -> None:
        with self._lock:
            cid = (connection_id or "").strip() or None
            if cid is not None and self.get_connection(cid) is None:
                raise KeyError(f"Backup connection not found: {cid}")
            if enabled and cid is None:
                enabled = False
            self._set_app_setting(_KEY_FALLBACK_ENABLED, bool(enabled))
            self._set_app_setting(_KEY_FALLBACK_CONNECTION_ID, cid)

    # ------------------------------------------------------- legacy migration
    def migrate_legacy_if_needed(
        self,
        *,
        legacy_settings: Mapping[str, Any] | None = None,
        env_groq_key: str = "",
    ) -> None:
        """One-time migration of pre-redesign provider config without making Groq mandatory."""
        with self._lock:
            if bool(self._get_app_setting(_KEY_LEGACY_MIGRATED, False)):
                return
            existing = self.list_connections()
            if existing:
                self._set_app_setting(_KEY_LEGACY_MIGRATED, True)
                return

            settings = dict(legacy_settings or {})
            legacy_provider = str(settings.get("ai.provider") or "").strip().lower()
            custom_url = str(settings.get("ai.custom_base_url") or "").strip()
            custom_model = str(settings.get("ai.custom_model") or "").strip()
            custom_key = str(settings.get("ai.custom_api_key") or "").strip()
            groq_model = str(settings.get("ai.groq_model") or "").strip() or "openai/gpt-oss-20b"
            env_key = (env_groq_key or "").strip()

            active_id: str | None = None

            if custom_url and custom_model:
                is_local = any(
                    host in custom_url.lower()
                    for host in ("localhost", "127.0.0.1", "0.0.0.0", "::1")
                )
                provider_id = "custom_local" if is_local else "custom_online"
                saved_custom = self.add_connection(
                    name="Migrated Custom API",
                    provider_id=provider_id,
                    model=custom_model,
                    base_url=custom_url,
                    api_key=custom_key,
                    activate=(legacy_provider == "custom"),
                )
                if legacy_provider == "custom":
                    active_id = saved_custom.id
                # Clear plaintext custom key from legacy app_settings once protected in ai_connections
                if custom_key:
                    self._set_app_setting("ai.custom_api_key", "")

            if env_key:
                saved_groq = self.add_connection(
                    name="Groq (from .env)",
                    provider_id="groq",
                    model=groq_model,
                    api_key=env_key,
                    activate=(active_id is None),
                )
                if active_id is None:
                    active_id = saved_groq.id

            self._set_app_setting(_KEY_LEGACY_MIGRATED, True)


def create_connection_store(
    db: Database,
    *,
    protector: SecretProtector | None = None,
) -> AIConnectionStore:
    """Factory function for :class:`AIConnectionStore`."""
    return AIConnectionStore(db, protector=protector)
