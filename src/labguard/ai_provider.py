"""OpenAI-compatible Chat Completions client for LabGuard's text evidence."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .ai_evidence import AdviceValidationError, ReviewAdvice, validate_ai_advice

MAX_RESPONSE_BYTES = 256 * 1024
PROMPT = """你为实验室本地核查提供中文辅助建议。只依据输入 JSON 中的可见线索和参考摘录。
不要确认违规或安全，不编造来源或证据。没有证据时说明需人工核对。
保留每条线索的观察状态。candidate 表示候选，uncertain 表示证据不足。
避免把少数线索的状态概括为全部。只使用已给出的位置和时间，缺失时说明需要核对。
请返回一个 JSON 对象，格式为
{"summary":"概述","evidence_ids":[],"reference_ids":[],"uncertainties":[],"suggested_checks":[]}。
只输出该 JSON 对象，不输出 Markdown、解释或额外字段。编号须逐字复制输入中的 id，去重。
uncertainties 和 suggested_checks 都是字符串数组，各给 1 至 4 项，每项尽量不超过 80 个字。
summary 尽量不超过 150 字，最多引用 5 条最相关的证据。先给重点线索，再给需要人工核对的事项。"""
CORRECTIONS = {
    "invalid_json": "上一回复 JSON 无法解析。只返回完整、可解析的 JSON 对象。",
    "truncated_content": "上一回复被截断。缩短摘要与各条核查项，确保 JSON 对象完整结束。",
    "invalid_evidence_ids": "上一回复的证据编号不符合要求。只从下列允许的证据编号中逐字复制，勿重复。",
    "invalid_reference_ids": "上一回复的条款编号不符合要求。只从下列允许的条款编号中逐字复制，勿重复。",
    "invalid_schema": "上一回复的字段或类型不符合要求。只按示例的五个字段输出。",
    "empty_content": "上一回复没有内容。请直接给出简短的 JSON 对象。",
}


class ProviderError(RuntimeError):
    def __init__(self, code: str, validation_code: str | None = None):
        super().__init__(code)
        self.validation_code = validation_code


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def completion_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ProviderError("invalid_api_url") from None
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parsed.hostname or (parsed.scheme != "https" and not (loopback and parsed.scheme == "http"))
        or parsed.username is not None or parsed.query or parsed.fragment
        or "\\" in value or any(char.isspace() or ord(char) < 32 for char in value)
        or port == 0
    ):
        raise ProviderError("invalid_api_url")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


@dataclass(frozen=True)
class ProviderSettings:
    url: str
    key: str = field(repr=False)
    model: str = "deepseek-flash"
    fallbacks: tuple[ProviderSettings, ...] = ()

    @classmethod
    def from_env(cls) -> ProviderSettings | None:
        explicit_url = os.environ.get("DEEPSEEK_API_URL", "").strip()
        explicit_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        explicit_model = os.environ.get("DEEPSEEK_MODEL", "").strip() or "deepseek-flash"
        has_provider_keys = any(
            os.environ.get(name, "").strip()
            for name in ("DEEPSEEK_SDU_API_KEY", "DEEPSEEK_OFFICIAL_API_KEY", "LABGUARD_OFFICIAL_KEY")
        )
        if explicit_url and explicit_key and not has_provider_keys:
            if not explicit_key.isascii() or any(char.isspace() or ord(char) < 32 for char in explicit_key):
                raise ProviderError("invalid_api_key")
            return cls(completion_url(explicit_url), explicit_key, explicit_model)

        from .deepseek_vision import resolve_deepseek_targets
        from .detection import DetectionUnavailable

        try:
            targets = resolve_deepseek_targets()
        except DetectionUnavailable as error:
            raise ProviderError(str(error)) from None
        if not targets:
            return None
        primary, *rest = targets
        return cls(
            url=primary.url,
            key=primary.key,
            model=primary.model,
            fallbacks=tuple(cls(item.url, item.key, item.model) for item in rest),
        )


def _request_advice_single(settings: ProviderSettings, context: dict, *, correction: str | None = None) -> ReviewAdvice:
    instruction = PROMPT
    if correction:
        evidence = ", ".join(item["id"] for item in context["evidence"]) or "无"
        references = ", ".join(item["id"] for item in context["references"]) or "无"
        instruction += f"\n{CORRECTIONS[correction]} 证据编号 {evidence}。条款编号 {references}。"
    payload = {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
        "max_tokens": 3200 if correction else 2400,
        "stream": False,
    }
    host = urlsplit(settings.url).hostname
    if host == "api.deepseek.com":
        payload["response_format"] = {"type": "json_object"}
    if host == "api.deepseek.com" or (
        host == "xplt.sdu.edu.cn" and settings.model.lower().startswith("sdu-ai/deepseek-")
    ):
        payload["thinking"] = {"type": "disabled"}
    request = Request(
        settings.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {settings.key}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(ProxyHandler({}), RejectRedirect).open(request, timeout=60) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        code = {
            401: "upstream_auth_failed", 403: "upstream_auth_failed",
            402: "upstream_insufficient_balance", 429: "upstream_rate_limited",
        }.get(error.code, "upstream_http_error")
        error.close()
        raise ProviderError(code) from None
    except TimeoutError:
        raise ProviderError("upstream_timeout") from None
    except URLError as error:
        code = "upstream_timeout" if isinstance(error.reason, TimeoutError) else "upstream_unreachable"
        raise ProviderError(code) from None
    except (OSError, HTTPException, ValueError):
        raise ProviderError("upstream_unreachable") from None

    try:
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AdviceValidationError("response_too_large")
        choice = json.loads(raw)["choices"][0]
        content = choice["message"]["content"]
        if choice.get("finish_reason") == "length":
            raise AdviceValidationError("truncated_content")
        if content is None or (isinstance(content, str) and not content.strip()):
            raise AdviceValidationError("empty_content")
        if not isinstance(content, str):
            raise AdviceValidationError("invalid_envelope")
        advice = validate_ai_advice(content, context)
        if len(settings.key) >= 8 and settings.key in advice.model_dump_json():
            raise AdviceValidationError("credential_in_response")
        return advice
    except AdviceValidationError as error:
        raise ProviderError("invalid_ai_response", error.code) from None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError("invalid_ai_response", "invalid_envelope") from None


def request_advice(settings: ProviderSettings, context: dict, *, correction: str | None = None) -> ReviewAdvice:
    last_error: ProviderError | None = None
    for target in (settings, *settings.fallbacks):
        try:
            return _request_advice_single(target, context, correction=correction)
        except ProviderError as error:
            last_error = error
    assert last_error is not None
    raise last_error
