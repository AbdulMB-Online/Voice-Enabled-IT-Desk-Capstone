"""Model settings for tests: what a config file would hold, with made-up clouds and keys."""

from typing import Any

import yaml

KEYS = {
    "DESK_AZURE__ENDPOINT": "https://desk.example",
    "DESK_AZURE__API_KEY": "azure-key-for-tests",
    "DESK_BEDROCK__API_KEY": "bedrock-key-for-tests",
}
URL = "http://127.0.0.1:8770"

_ROLE: dict[str, Any] = {
    "deadline_seconds": 6,
    "fallback_reserve_seconds": 2.5,
    "attempts": 2,
    "max_output_tokens": 2000,
    "models": [
        {"provider": "azure", "model": "small", "effort": "low"},
        {"provider": "bedrock", "model": "anthropic.claude-haiku-5-5", "effort": "low"},
    ],
}
MODELS: dict[str, Any] = {
    "azure": {
        size: {"model": f"gpt-{size}", "deployment": f"gpt-{size}"}
        for size in ("small", "medium", "large")
    },
    "bedrock": {"region": "us-east-2", "sign_in": "api_key"},
    "models": {
        "shortest_try_seconds": 0.5,
        "probe_seconds": 20,
        "recordings_folder": "no-recordings",
        "recording": {"deadline_seconds": 30, "attempts": 3},
        "backoff": {"base_seconds": 0.25, "cap_seconds": 2},
        "cooldown": {"limits_in_a_row": 3, "rest_seconds": 30},
        "breaker": {
            "failures_in_a_row": 3,
            "window": 10,
            "failure_rate": 0.5,
            "open_seconds": 30,
        },
        "roles": {role: _ROLE for role in ("conversation", "triage", "critic", "summary")},
    },
}
MODELS_YAML = yaml.safe_dump(MODELS)

# What a live call needs besides.
VOICE_READY = {
    **KEYS,
    "DESK_VOICE__VENDORS_APPROVED": "true",
    "DESK_VOICE__DEEPGRAM__API_KEY": "deepgram-key-for-tests",
    "DESK_VOICE__AZURE__API_KEY": "speech-key-for-tests",
    "DESK_VOICE__AZURE__REGION": "eastus",
}


# What real incident emails need besides. No address or number here belongs to anyone.
MESSAGES_READY = {
    "DESK_NOTIFIER__REAL_MESSAGES": "true",
    "DESK_NOTIFIER__TEST_ADDRESS": "test-list@example.com",
    "DESK_NOTIFIER__ON_CALL_PHONE": "+15005550006",
    "DESK_NOTIFIER__CLICKSEND__USERNAME": "clicksend-user-for-tests",
    "DESK_NOTIFIER__CLICKSEND__API_KEY": "clicksend-key-for-tests",
    "DESK_NOTIFIER__CLICKSEND__SENDER_ID": "1",
}
