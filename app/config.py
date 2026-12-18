from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./data/replay.db"

    api_token: str = ""
    max_submission_bytes: int = 10 * 1024 * 1024
    max_html_bytes: int = 8 * 1024 * 1024
    render_concurrency: int = 2

    ldap_url: str = ""
    ldap_starttls: bool = False
    ldap_base_dn: str = ""
    ldap_bind_dn: str = ""
    ldap_bind_password: str = ""
    ldap_user_filter: str = "(|(uid={username})(mail={username}))"
    ldap_name_attr: str = "displayName"
    ldap_timeout_seconds: float = 5.0
    ldap_ca_cert: str = ""

    session_secret: str = ""
    session_cookie_secure: bool = False
    session_max_age_seconds: int = 8 * 60 * 60

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
