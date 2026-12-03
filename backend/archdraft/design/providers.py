"""Small provider adapters: bounded calls, exact prompts and credential-free evidence."""

import asyncio
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from archdraft.config import ConfigError
from archdraft.design.contracts import PromptEvidence


class ModelFailure(RuntimeError):
    """Provider/schema failure safe to show in run evidence."""


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    key_env: str
    fallbacks: tuple[str, ...] = ()


def configurations() -> dict[str, ModelConfig]:
    backups = tuple(
        x.strip()
        for x in os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").split(",")
        if x.strip()
    )
    return {
        "A": ModelConfig(
            "gemini", os.getenv("GEMINI_MODEL", "gemini-3.8-flash"), "GOOGLE_API_KEY", backups
        ),
        "B": ModelConfig("groq", os.getenv("QWEN_MODEL", "qwen/qwen3.8-27b"), "GROQ_API_KEY"),
        "C": ModelConfig(
            "openrouter",
            os.getenv("NEMOTRON_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free"),
            "OPENROUTER_API_KEY",
        ),
    }


def check_configuration(configs: dict[str, ModelConfig]) -> None:
    missing = [c.key_env for c in configs.values() if not os.getenv(c.key_env)]
    if missing:
        raise ConfigError("Missing backend credentials: " + ", ".join(missing))
    if not configs["C"].model.endswith(":free"):
        raise ConfigError("The Nemotron branch requires an OpenRouter :free model endpoint.")


def redact(text: str) -> str:
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        secret = os.getenv(name)
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop explanatory metadata to keep shared schemas within free-tier token limits."""

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: (
                    {name: walk(field) for name, field in v.items()}
                    if k in {"properties", "$defs", "definitions"}
                    else walk(v)
                )
                for k, v in value.items()
                if k not in {"title", "description", "default"}
            }
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    return walk(schema)


def prompt_messages(
    instructions: str, payload: dict[str, Any], schema: dict[str, Any]
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": instructions.strip()
            + "\n\nOUTPUT JSON SCHEMA:\n"
            + json.dumps(schema, separators=(",", ":"), ensure_ascii=False),
        },
        {"role": "user", "content": json.dumps(payload, separators=(",", ":"), ensure_ascii=False)},
    ]


def fingerprint(messages: list[dict[str, str]]) -> str:
    return hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=headers, data=json.dumps(body).encode())
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def retry_delay(headers: dict[str, str], detail: str) -> float:
    """Respect provider token-bucket reset advice, within one bounded wait."""
    lowered = {k.lower(): v for k, v in headers.items()}
    hint = lowered.get("retry-after") or lowered.get("x-ratelimit-reset-tokens")
    match = re.search(r"try again in ([\d.]+)(ms|s|m)", detail, re.I)
    try:
        if hint:
            delay = float(hint.rstrip("s"))
        elif match:
            delay = float(match[1]) * {"ms": 0.001, "s": 1, "m": 60}[match[2].lower()]
        else:
            delay = 2.0
    except ValueError:
        delay = 2.0
    return min(60.0, max(1.0, delay + 0.5))


class ProviderClient:
    async def call(
        self,
        config: ModelConfig,
        branch: str,
        stage: str,
        messages: list[dict[str, str]],
        output: type[BaseModel],
        evidence: list[PromptEvidence],
    ) -> BaseModel:
        schema = compact_schema(output.model_json_schema())
        models = list(dict.fromkeys((config.model, *config.fallbacks)))
        attempt = 0
        last_error = "No response"
        for index, model in enumerate(models):
            tries = 1 if index < len(models) - 1 else 4
            rate_limited = False
            for retry in range(tries):
                # Token reservations may still exceed the bucket after its first reset.
                # Allow two extra waits for 429s, keeping malformed responses at two tries.
                if retry >= 2 and not rate_limited:
                    break
                rate_limited = False
                attempt += 1
                body, url, headers = self._request(config, model, messages, schema)
                record = PromptEvidence(
                    branch=branch,
                    stage=stage,
                    requested_model=model,
                    attempt=attempt,
                    prompt_hash=fingerprint(messages),
                    messages=messages,
                    response_schema=schema,
                    request_body=body,
                )
                evidence.append(record)
                started = time.monotonic()
                try:
                    response = await asyncio.to_thread(_post, url, headers, body)
                    text, actual, finish, usage = self._unpack(config.provider, model, response)
                    record.response = redact(text)
                    record.actual_model = actual
                    record.usage = usage
                    if finish not in ("stop", "STOP"):
                        raise ModelFailure("Generation did not finish normally: " + str(finish))
                    cleaned = text.strip()
                    if cleaned.startswith("```"):
                        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned)
                    answer = output.model_validate_json(cleaned)
                    return answer
                except urllib.error.HTTPError as exc:
                    record.error = f"{config.provider} returned HTTP {exc.code}"
                    try:
                        detail = json.loads(exc.read()).get("error", {}).get("message", "")
                    except (ValueError, AttributeError):
                        detail = ""
                    if detail:
                        record.error += ": " + redact(str(detail))[:600]
                    last_error = record.error
                    rate_limited = exc.code == 429
                    retryable = exc.code in {408, 429, 500, 502, 503, 504}
                    if not retryable:
                        raise ModelFailure(record.error) from exc
                    if retry < tries - 1:
                        delay = retry_delay(dict(exc.headers or {}), str(detail))
                        await asyncio.sleep(delay)
                except (ValueError, TimeoutError, OSError) as exc:
                    record.error = redact(f"{type(exc).__name__}: {exc}")[:600]
                    last_error = record.error
                    if retry < tries - 1:
                        await asyncio.sleep(1)
                except ModelFailure as exc:
                    record.error = str(exc)
                    last_error = record.error
                finally:
                    record.elapsed_ms = int((time.monotonic() - started) * 1000)
        raise ModelFailure(last_error)

    def _request(
        self,
        config: ModelConfig,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
    ) -> tuple[dict[str, Any], str, dict[str, str]]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "ArchDraft-FunctionalDesign/1.0",
        }
        if config.provider == "gemini":
            headers["x-goog-api-key"] = os.environ[config.key_env]
            body = {
                "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
                "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
                "generationConfig": {
                    "maxOutputTokens": 12000,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                    "thinkingConfig": {"thinkingLevel": "LOW"},
                },
            }
            return (
                body,
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers,
            )
        headers["Authorization"] = "Bearer " + os.environ[config.key_env]
        body = {"model": model, "messages": messages, "max_tokens": 10000}
        if config.provider == "groq":
            # Keep prompt+output reservations under the 8K TPM free allowance for small runs.
            estimate = len(json.dumps(messages, ensure_ascii=False)) // 3
            if estimate > 6500:
                raise ModelFailure(
                    "This input exceeds the Groq free-tier request budget. "
                    "Use a smaller functional requirement set."
                )
            body.update(
                max_completion_tokens=(
                    900
                    if "complete" in schema.get("properties", {})
                    else min(4096, max(1024, 7400 - estimate))
                ),
                reasoning_effort="none",
                reasoning_format="hidden",
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "architecture_artifact",
                        "strict": False,
                        "schema": schema,
                    },
                },
            )
            del body["max_tokens"]
            return body, "https://api.groq.com/openai/v1/chat/completions", headers
        body.update(reasoning={"enabled": False}, provider={"allow_fallbacks": False})
        return body, "https://openrouter.ai/api/v1/chat/completions", headers

    def _unpack(
        self, provider: str, model: str, response: dict[str, Any]
    ) -> tuple[str, str, str, dict[str, Any]]:
        if provider == "gemini":
            candidate = response.get("candidates", [{}])[0]
            text = "".join(
                p.get("text", "")
                for p in candidate.get("content", {}).get("parts", [])
                if not p.get("thought")
            )
            return (
                text,
                response.get("modelVersion", model),
                candidate.get("finishReason", ""),
                response.get("usageMetadata", {}),
            )
        choice = response.get("choices", [{}])[0]
        return (
            choice.get("message", {}).get("content") or "",
            response.get("model", model),
            choice.get("finish_reason", ""),
            response.get("usage", {}),
        )
