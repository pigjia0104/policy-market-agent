"""应用配置 — 从环境变量读取，pydantic-settings 自动校验"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # DMXAPI / Claude
    DMXAPI_KEY: str = ""
    DMXAPI_BASE_URL: str = "https://www.dmxapi.cn"
    CLAUDE_MODEL: str = "claude-sonnet-4-6"

    # Brave Search
    BRAVE_API_KEY: str = ""

    # HTTP 代理（Brave Search 等外网请求用）
    HTTP_PROXY: str = ""

    # 数据库
    DATABASE_URL: str = "postgresql+asyncpg://user:pass@localhost:5432/policy_agent"

    # JWT
    JWT_SECRET: str = "change-me-in-production"
    JWT_EXPIRE_MINUTES: int = 10080  # 7 天

    # CORS
    FRONTEND_URL: str = "http://localhost:5173"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
