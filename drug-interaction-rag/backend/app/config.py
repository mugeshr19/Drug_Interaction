"""Application and AWS configuration via pydantic-settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    app_name: str = "Drug Interaction RAG API"
    debug: bool = False
    secret_key: str = "change-me-in-production"

    # AWS
    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    # Bedrock
    bedrock_llm_model_id: str = "us.anthropic.claude-sonnet-4-6"  # cross-region inference profile
    bedrock_embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    bedrock_knowledge_base_id: str = ""

    # S3
    s3_bucket_name: str = "drug-interaction-docs"

    # Vector store: "faiss" (local dev) | "bedrock_kb" (managed AWS) | "opensearch" (AOSS)
    vector_store_type: str = "faiss"
    faiss_index_path: str = "data/processed/faiss_index"

    # OpenSearch Serverless (used when vector_store_type == "opensearch")
    opensearch_endpoint: str = ""
    opensearch_index: str = "drug-interactions"

    # PostgreSQL
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/drug_rag"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 3600

    # API behaviour
    api_version: str = "v1"
    rate_limit_per_minute: int = 30
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    log_level: str = "INFO"
    log_json: bool = True          # False → human-readable dev output


settings = Settings()
