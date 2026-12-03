import os
from pathlib import Path

# Base paths
ROOT_DIR = Path(__file__).resolve().parent.parent
MASTERAGENT_DIR = Path(__file__).resolve().parent
ENV_PATH = ROOT_DIR / ".env"


def _load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


try:
    from pydantic_settings import BaseSettings  # type: ignore
    from pydantic import Field  # type: ignore

    class MasterAgentSettings(BaseSettings):
        # Environment & Model Config
        AZURE_OPENAI_ENDPOINT: str = Field(default="https://atharva.openai.azure.com/", alias="AZURE_OPENAI_ENDPOINT")
        AZURE_OPENAI_API_KEY: str = Field(default="", alias="AZURE_OPENAI_API_KEY")
        AZURE_OPENAI_DEPLOYMENT: str = Field(default="gpt-4o", alias="AZURE_OPENAI_DEPLOYMENT")
        AZURE_OPENAI_API_VERSION: str = Field(default="2025-01-01-preview", alias="AZURE_OPENAI_API_VERSION")
        AZURE_OPENAI_TEMPERATURE: float = Field(default=0.2, alias="AZURE_OPENAI_TEMPERATURE")
        AZURE_OPENAI_MAX_TOKENS: int = Field(default=4096, alias="AZURE_OPENAI_MAX_TOKENS")

        # Master Agent Directories
        TOOLS_DIR: Path = MASTERAGENT_DIR / "tools"
        TOOLS_JSON_PATH: Path = MASTERAGENT_DIR / "tools" / "tools.json"
        GENERATED_AGENTS_DIR: Path = MASTERAGENT_DIR / "generated_agents"
        TEMPLATES_DIR: Path = MASTERAGENT_DIR / "templates"

        class Config:
            env_file = str(ENV_PATH) if ENV_PATH.exists() else ".env"
            env_file_encoding = "utf-8"
            extra = "ignore"

except ImportError:
    _load_dotenv_file(ENV_PATH)

    class MasterAgentSettings:
        def __init__(self) -> None:
            self.AZURE_OPENAI_ENDPOINT: str = os.getenv("AZURE_OPENAI_ENDPOINT", "https://atharva.openai.azure.com/")
            self.AZURE_OPENAI_API_KEY: str = os.getenv("AZURE_OPENAI_API_KEY", "")
            self.AZURE_OPENAI_DEPLOYMENT: str = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
            self.AZURE_OPENAI_API_VERSION: str = os.getenv("AZURE_OPENAI_API_VERSION", "2025-01-01-preview")
            self.AZURE_OPENAI_TEMPERATURE: float = float(os.getenv("AZURE_OPENAI_TEMPERATURE", "0.2"))
            self.AZURE_OPENAI_MAX_TOKENS: int = int(os.getenv("AZURE_OPENAI_MAX_TOKENS", "4096"))
            self.TOOLS_DIR: Path = MASTERAGENT_DIR / "tools"
            self.TOOLS_JSON_PATH: Path = MASTERAGENT_DIR / "tools" / "tools.json"
            self.GENERATED_AGENTS_DIR: Path = MASTERAGENT_DIR / "generated_agents"
            self.TEMPLATES_DIR: Path = MASTERAGENT_DIR / "templates"

settings = MasterAgentSettings()
