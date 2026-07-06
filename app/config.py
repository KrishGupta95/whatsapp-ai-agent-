from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    whatsapp_token: str = ""
    whatsapp_verify_token: str = "changeme"
    whatsapp_api_version: str = "v20.0"
    whatsapp_phone_number_id: str = ""

    # Phase 2 — database + media storage
    database_url: str = "postgresql+psycopg://localhost:5432/aiwa"
    media_root: str = "media"
    # Base URL used to build public media links. Swap for a real domain / S3 base later.
    public_base_url: str = "http://localhost:8000"

    # Phase 3 — LLM provider (swappable behind app/llm interfaces)
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embed_model: str = "gemini-embedding-001"

    # Phase 5 — RAG: min cosine similarity for a chunk to count as grounded context (spec §11)
    rag_min_similarity: float = 0.72

    # Phase 9 — admin dashboard. Signs the login session cookie; set a real value in prod.
    session_secret: str = "dev-insecure-change-me"  # ponytail: HMAC cookie key; override via env

    # Phase 6 — escalation notifications. Empty smtp_host => emails are logged, not sent.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    alert_email_to: str = ""


settings = Settings()
