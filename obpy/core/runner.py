"""单个 combo 的配置执行器。"""

from __future__ import annotations

import time
from typing import Any

from .config import Config, RequestSpec
from .extractor import extract_values
from .http_client import HttpClient, HttpError
from .models import CheckResult, Combo, Proxy, RequestTrace
from .template import EvalError, eval_condition, render, render_text
from .transforms import DecodeError, apply_chain
from .util import json_safe, mask_url, sanitize_text


class RunnerError(RuntimeError):
    pass


_RESULT_LABELS = {
    "paid": "有效付费",
    "free": "免费无效",
    "invalid": "无效",
    "error": "错误",
    "retry": "重试",
    "valid": "有效",
    "hit": "命中",
}


def _build_custom_output(config: Config, context: dict[str, Any],
                         extracted: dict[str, Any]) -> Any:
    """按配置的 output 规则，把提取字段组装成 JSON 或字符串。"""
    spec = config.output or {}
    if not spec:
        return None
    fmt = str(spec.get("format") or "json").lower()
    fields = [str(item) for item in (spec.get("fields") or []) if str(item).strip()]
    names = fields or list(extracted.keys())
    if fmt == "json":
        return {name: context.get(name, extracted.get(name)) for name in names}
    template = str(spec.get("template") or "").strip()
    if template:
        return render_text(template, context)
    return "\n".join(f"{name}={render_text(context.get(name, extracted.get(name)), context)}"
                     for name in names)


class ConfigRunner:
    def __init__(self, config: Config):
        self.config = config
        self.defaults = config.request_defaults

    def init_shared(self, run_id: str = "") -> dict[str, Any]:
        context: dict[str, Any] = {
            "config": self.config,
            "config_name": self.config.name,
            "run_id": run_id,
        }
        for key, value in self.config.shared_variables.items():
            context[key] = render(value, context)
        return context

    def new_context(self, combo: Combo, shared: dict[str, Any] | None = None, run_id: str = "") -> dict[str, Any]:
        shared = shared or {}
        context: dict[str, Any] = {
            "username": combo.username,
            "password": combo.password,
            "user": combo.username,
            "pass": combo.password,
            "combo": combo,
            "run_id": run_id,
            "run": shared,
            **shared,
        }
        for key, value in self.config.variables.items():
            context[key] = render(value, context)
        return context

    async def run(
        self,
        combo: Combo,
        client: HttpClient,
        proxy: Proxy | None = None,
        *,
        shared: dict[str, Any] | None = None,
        run_id: str = "",
        rate_limiter: Any = None,
    ) -> CheckResult:
        started = time.perf_counter()
        context = self.new_context(combo, shared=shared, run_id=run_id)
        traces: list[RequestTrace] = []
        responses: dict[str, Any] = {}
        extracted_all: dict[str, Any] = {}
        request_meta: list[dict[str, Any]] = []

        def build(status: str, label: str = "", reason: str = "", error: str = "",
                  error_kind: str = "", decode_details: dict[str, Any] | None = None) -> CheckResult:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            details = {
                "config": self.config.name,
                "extracted": _mask_secrets(extracted_all),
                "requests": request_meta,
                "decoded": decode_details or {},
            }
            custom_output = _build_custom_output(self.config, context, extracted_all)
            if custom_output is not None:
                details["output"] = _mask_secrets(custom_output)
            details = json_safe(details)
            result = CheckResult(
                combo=combo,
                status=status,
                label=label or _RESULT_LABELS.get(status, status),
                reason=sanitize_text(reason, 1000),
                details=details,
                proxy=proxy.masked if proxy else "",
                elapsed_ms=elapsed_ms,
                requests=traces,
                error=sanitize_text(error, 1000),
                error_kind=error_kind,
                config_name=self.config.name,
                config_sha256=self.config.sha256,
                run_id=run_id,
                hit=status.lower() in set(self.config.hit_statuses),
            )
            return result

        for spec in self.config.requests:
            try:
                request_kwargs = self._render_request(spec, context)
            except EvalError as exc:
                return build("error", "配置表达式错误", str(exc), error_kind="config")

            timeout = spec.timeout if spec.timeout is not None else float(self.defaults["timeout"])
            verify_tls = spec.verify_tls if spec.verify_tls is not None else bool(self.defaults["verify_tls"])
            follow_redirects = (
                spec.follow_redirects
                if spec.follow_redirects is not None
                else bool(self.defaults["follow_redirects"])
            )
            retries = int(spec.retries if spec.retries is not None else self.defaults["retries"])
            retry_delay = float(spec.retry_delay if spec.retry_delay is not None else self.defaults["retry_delay"])
            impersonate = spec.impersonate if spec.impersonate is not None else self.defaults.get("impersonate")
            http_version = spec.http_version if spec.http_version is not None else self.defaults.get("http_version")

            last_error: Exception | None = None
            response = None
            for attempt in range(max(0, retries) + 1):
                try:
                    if rate_limiter is not None:
                        await rate_limiter.wait()
                    response = await client.request(
                        spec.method,
                        request_kwargs["url"],
                        headers=request_kwargs["headers"],
                        body=request_kwargs["body"],
                        body_type=spec.body_type,
                        params=request_kwargs["params"],
                        timeout=timeout,
                        verify_tls=verify_tls,
                        follow_redirects=follow_redirects,
                        impersonate=str(impersonate) if impersonate else None,
                        http_version=str(http_version) if http_version else None,
                        max_body=spec.max_body,
                    )
                    break
                except HttpError as exc:
                    last_error = exc
                    # 代理连接/超时不在同一个死代理上重试，直接返回给引擎换代理。
                    if exc.kind in ("proxy", "timeout", "tls"):
                        return build(
                            "retry",
                            "请求失败",
                            str(exc),
                            error=str(exc),
                            error_kind=exc.kind,
                        )
                    if attempt < retries:
                        await _sleep(retry_delay * (attempt + 1))
                        continue
                    return build(
                        "retry",
                        "请求失败",
                        str(exc),
                        error=str(exc),
                        error_kind=exc.kind or "network",
                    )
            if response is None:
                return build("retry", "请求失败", str(last_error or "未知网络错误"),
                             error=str(last_error or ""), error_kind="network")

            trace = RequestTrace(
                method=spec.method,
                url=request_kwargs["url"],
                status_code=response.status_code,
                elapsed_ms=response.elapsed_ms,
                response_preview=response.preview(1600),
                http_version=response.http_version,
            )
            traces.append(trace)
            responses[spec.id] = response
            context["response"] = {
                "status_code": response.status_code,
                "headers": response.headers,
                "text": sanitize_text(response.text, 4000),
                "elapsed_ms": response.elapsed_ms,
                "url": mask_url(response.url),
                "http_version": response.http_version,
            }
            context["http_status"] = response.status_code
            context["body"] = response.text
            context["content"] = response.content
            request_meta.append({
                "id": spec.id,
                "method": spec.method,
                "url": mask_url(request_kwargs["url"]),
                "status_code": response.status_code,
                "elapsed_ms": response.elapsed_ms,
                "http_version": response.http_version,
                "response": response.preview(600),
            })

            # 解码链
            decode_steps: list[dict[str, Any]] = []
            try:
                decoded, decode_steps = apply_chain(response.text, response.content, spec.decode, context)
            except DecodeError as exc:
                trace.decoded_preview = ""
                result_status = (spec.on_decode_error or "error").lower()
                if result_status not in ("error", "retry", "invalid"):
                    result_status = "error"
                return build(
                    result_status,
                    "响应解码失败",
                    str(exc),
                    error=str(exc),
                    error_kind="decode",
                    decode_details={"error": str(exc), "preview": response.preview(600)},
                )
            trace.decoded_preview = sanitize_text(_preview_decoded(decoded), 2000)
            context["decoded"] = decoded
            context["data"] = decoded
            context[spec.id] = decoded
            if spec.save_response:
                context["saved_response"] = {"status": response.status_code, "headers": response.headers,
                                             "text": response.text}

            # 提取
            try:
                extracted = extract_values(decoded, spec.extract, context)
            except Exception as exc:  # noqa: BLE001
                return build("error", "字段提取失败", str(exc), error=str(exc), error_kind="config")
            context.update(extracted)
            extracted_all.update(extracted)

            # 断言 / 提前结束规则
            for check in spec.checks:
                try:
                    condition = check.get("if")
                    triggered = eval_condition(str(condition), context) if condition else True
                    if not triggered:
                        continue
                    status = str(check.get("result") or "invalid").lower()
                    if status == "hit":
                        status = "paid" if "paid" in self.config.hit_statuses else "valid"
                    label = render_text(check.get("label") or _RESULT_LABELS.get(status, status), context)
                    reason = render_text(check.get("reason") or "", context)
                    details = render(check.get("details") or {}, context)
                    if details:
                        extracted_all["check_details"] = details
                    stop = check.get("stop", True)
                    if stop:
                        return build(status, label, reason)
                    extracted_all["unstopped_check"] = {
                        "result": status, "label": label, "reason": reason
                    }
                except EvalError as exc:
                    return build("error", "规则表达式错误", str(exc), error=str(exc), error_kind="config")

        # 全局分类规则
        for rule in self.config.classify:
            try:
                condition = rule.get("if")
                matched = eval_condition(str(condition), context) if condition else True
                if not matched:
                    continue
                status = str(rule.get("result") or self.config.default_result).lower()
                if status == "hit":
                    status = "paid" if "paid" in self.config.hit_statuses else "valid"
                label = render_text(rule.get("label") or _RESULT_LABELS.get(status, status), context)
                reason = render_text(rule.get("reason") or "", context)
                details = render(rule.get("details") or {}, context)
                if details:
                    extracted_all["classify_details"] = details
                return build(status, label, reason)
            except EvalError as exc:
                return build("error", "分类表达式错误", str(exc), error=str(exc), error_kind="config")

        return build(self.config.default_result, self.config.default_label)

    def _render_request(self, spec: RequestSpec, context: dict[str, Any]) -> dict[str, Any]:
        url = render_text(spec.url, context)
        headers: dict[str, str] = {}
        for key, value in (spec.headers or {}).items():
            rendered = render(value, context)
            if rendered is None:
                continue
            headers[str(key)] = str(rendered)
        body = render(spec.body, context)
        params = render(spec.params or {}, context)
        return {"url": url, "headers": headers, "body": body, "params": params}


def _preview_decoded(data: Any) -> str:
    if isinstance(data, bytes):
        return data[:500].hex()
    if isinstance(data, (dict, list)):
        import json

        return json.dumps(data, ensure_ascii=False, default=str)[:1000]
    return "" if data is None else str(data)[:1000]


_SECRET_KEYS = {
    "password", "passwd", "pwd", "api_key", "_key", "token", "access_token",
    "refresh_token", "authorization", "secret", "cookie", "session",
}


def _mask_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: ("***" if str(key).lower() in _SECRET_KEYS else _mask_secrets(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask_secrets(item) for item in value]
    return value


async def _sleep(seconds: float) -> None:
    import asyncio

    if seconds > 0:
        await asyncio.sleep(seconds)
