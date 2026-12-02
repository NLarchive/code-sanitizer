"""Evidence-based attribution. A recommendation is not a causal proof."""

import hashlib
import json
from urllib.error import HTTPError, URLError
from .errors import ProviderConfigurationError, ProviderHTTPError


def inference_issue(exc):
    if isinstance(exc, ProviderConfigurationError):
        return {
            "category": "configuration",
            "code": "PROVIDER_CONFIGURATION",
            "action": "inspect_deployment_provider_settings",
            "model_upgrade": False,
        }
    if isinstance(exc, (HTTPError, ProviderHTTPError)):
        status = exc.code if isinstance(exc, HTTPError) else exc.status
        code = {
            429: "GATEWAY_BUSY",
            503: "GATEWAY_UNAVAILABLE",
            504: "GATEWAY_TIMEOUT",
            401: "GATEWAY_AUTH",
            403: "GATEWAY_AUTH",
            400: "GATEWAY_REQUEST_REJECTED",
            404: "GATEWAY_ROUTE_MISSING",
        }.get(status, "GATEWAY_HTTP_ERROR")
        return {
            "category": "inference",
            "code": code,
            "http_status": status,
            "action": "inspect_gateway_or_request_configuration",
            "model_upgrade": False,
        }
    if isinstance(exc, (TimeoutError, URLError, ConnectionError)):
        return {
            "category": "inference",
            "code": "TRANSPORT_FAILURE",
            "action": "inspect_gateway_connectivity_and_timeouts",
            "model_upgrade": False,
        }
    message = str(exc)
    if "finish_reason='length'" in message:
        return {
            "category": "configuration",
            "code": "OUTPUT_BUDGET_EXHAUSTED",
            "action": "split_work_or_adjust_context_output_and_thinking_budget",
            "model_upgrade": False,
        }
    if "finish_reason=" in message:
        return {
            "category": "model_response",
            "code": "INCOMPLETE_RESPONSE",
            "action": "inspect_finish_reason_and_response",
            "model_upgrade": False,
        }
    if any(
        term in message.lower()
        for term in (
            "stream",
            "json",
            "transport",
            "usage",
            "completion choice",
            "loaded model",
        )
    ):
        return {
            "category": "inference",
            "code": "PROTOCOL_FAILURE",
            "action": "inspect_gateway_protocol_and_client",
            "model_upgrade": False,
        }
    if isinstance(exc, ValueError):
        return {
            "category": "configuration",
            "code": "INVALID_REQUEST",
            "action": "correct_request",
            "model_upgrade": False,
        }
    return {
        "category": "unknown",
        "code": "UNCLASSIFIED_FAILURE",
        "action": "investigate_before_attribution",
        "model_upgrade": False,
    }


def assess_attempts(attempts, *, coverage_complete, tools_ready, graph_valid):
    """Require three comparable consecutive complete responses with same failures.

    Caller-supplied history is evidence, not trusted proof of model causality.
    """
    if not coverage_complete or not graph_valid:
        return {
            "category": "system",
            "action": "update_graph_or_requirement_checks",
            "recommend_model_upgrade": False,
        }
    if not tools_ready:
        return {
            "category": "tool",
            "action": "restore_required_validation_tools",
            "recommend_model_upgrade": False,
        }
    window = attempts[-3:]
    if any(a.get("inference_issue") for a in window):
        return {
            "category": "inference_or_configuration",
            "action": "resolve_inference_issue_before_model_comparison",
            "recommend_model_upgrade": False,
        }
    required = (
        "spec_sha256",
        "contract_sha256",
        "validator_sha256",
        "model",
        "generation_config_sha256",
    )
    comparable = len(window) == 3 and all(
        all(a.get(k) for k in required)
        and a.get("finish_reason") == "stop"
        and a.get("failures")
        for a in window
    )
    if comparable:
        first = window[0]
        comparable = all(
            all(a[k] == first[k] for k in required)
            and sorted(a["failures"]) == sorted(first["failures"])
            for a in window
        )
    return {
        "category": "model_candidate" if comparable else "unresolved",
        "action": "compare_another_model_on_frozen_contract_and_tests"
        if comparable
        else "collect_comparable_validated_attempts",
        "recommend_model_upgrade": comparable,
        "causality": "candidate_only_not_proven",
    }


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
