from pathlib import Path

from pydantic import Field, field_validator

from src.config import BaseConfig


class InceptionSettings(BaseConfig):
    INCEPTION_API_KEY: str = Field(default="")
    INCEPTION_API_URL: str = Field(default="https://api.inceptionlabs.ai/v1")


class MemoryAgentLogSettings(BaseConfig):
    MEMORY_AGENT_LOG_DIR: Path = Path("logs")
    MEMORY_AGENT_LOG_FILENAME: str = Field(default="memory-agent-local.jsonl", min_length=1, max_length=255)

    @field_validator("MEMORY_AGENT_LOG_FILENAME")
    @classmethod
    def validate_memory_agent_log_filename(cls, filename: str) -> str:
        if filename in {".", ".."} or "/" in filename or "\\" in filename:
            raise ValueError("MEMORY_AGENT_LOG_FILENAME must be a filename, not a path")
        if not filename.endswith(".jsonl"):
            raise ValueError("MEMORY_AGENT_LOG_FILENAME must end with .jsonl")
        return filename


inception_settings = InceptionSettings()
memory_agent_log_settings = MemoryAgentLogSettings()
