"""Provider configuration. Importing this module never requires a configured API key."""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

DEFAULT_PROVIDER = os.getenv("DEFAULT_PROVIDER", "deepseek").strip().lower()
MAX_TOOL_ROUNDS = int(os.getenv("MAX_TOOL_ROUNDS", "6"))
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.1"))
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "2000"))
API_TIMEOUT = float(os.getenv("API_TIMEOUT", "60"))
PROVIDERS = {
    "deepseek": ("https://api.deepseek.com", "deepseek-flash"),
    "openai": ("https://api.openai.com/v1", ""),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", ""),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", ""),
}

@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    api_key: str = field(repr=False)
    base_url: str
    model: str
    send_temperature: bool = True
    token_parameter: str = "max_tokens"
    disable_thinking: bool = True

    def missing(self):
        fields = []
        if not self.api_key.strip():
            fields.append("API_KEY")
        if not self.base_url.strip():
            fields.append("BASE_URL")
        if not self.model.strip():
            fields.append("MODEL")
        return fields

    def snapshot(self):
        return {
            "provider": self.provider, "base_url": self.base_url,
            "configured_model": self.model,
            "temperature": TEMPERATURE if self.send_temperature else None,
            "requested_temperature": TEMPERATURE,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "token_parameter": self.token_parameter, "max_tool_rounds": MAX_TOOL_ROUNDS,
            "timeout": API_TIMEOUT, "max_retries": 0,
            "parameter_handling": (
                [] if self.send_temperature else
                ["temperature explicitly omitted by provider configuration; comparison is not temperature-controlled"]
            ),
            "extra_body": (
                {"thinking": {"type": "disabled"}} if self.provider == "deepseek" and self.disable_thinking else
                {"enable_thinking": False} if self.provider == "qwen" and self.disable_thinking else {}
            ),
        }

def get_provider_config(provider_name=None):
    name = (provider_name or DEFAULT_PROVIDER).strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown provider: {name}")
    prefix = name.upper()
    base, model = PROVIDERS[name]
    cfg = ProviderConfig(
        name, os.getenv(f"{prefix}_API_KEY", ""),
        os.getenv(f"{prefix}_BASE_URL", base).strip(),
        os.getenv(f"{prefix}_MODEL", model).strip(),
        os.getenv(f"{prefix}_SEND_TEMPERATURE", "true").lower() == "true",
        os.getenv(f"{prefix}_TOKEN_PARAMETER", "max_tokens").strip(),
        os.getenv(f"{prefix}_DISABLE_THINKING", "true").lower() == "true",
    )
    if cfg.base_url:
        parsed = urlsplit(cfg.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(f"{prefix}_BASE_URL must be an HTTP(S) URL without credentials, query or fragment")
    if cfg.token_parameter not in {"max_tokens", "max_completion_tokens"}:
        raise ValueError(f"{prefix}_TOKEN_PARAMETER must be max_tokens or max_completion_tokens")
    if MAX_TOOL_ROUNDS < 1 or MAX_OUTPUT_TOKENS < 1 or API_TIMEOUT <= 0 or not 0 <= TEMPERATURE <= 2:
        raise ValueError("Invalid shared generation limits")
    return cfg

def redact(value):
    """Remove known environment keys and common authorization patterns before persistence."""
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if str(k).lower() in {
            "api_key", "authorization", "password", "client_secret", "access_token", "refresh_token", "cookie", "secret"
        } else redact(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        for name, secret in os.environ.items():
            if ("API_KEY" in name.upper() or "API_TOKEN" in name.upper()) and secret:
                value = value.replace(secret, "[REDACTED]")
        return re.sub(r"(?i)Bearer\s+[^\s,;]+", "Bearer [REDACTED], value)
    return value
