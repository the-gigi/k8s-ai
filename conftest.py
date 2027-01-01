"""Shared fixtures for the k8s-ai integration tests.

They run against a live k8s-ai server and a kind cluster:

    ./create_readonly_kubeconfig.sh kind-k8s-ai
    uv run k8s-ai-server --auth-key "$K8S_AI_API_KEY"
    K8S_AI_API_KEY=... uv run pytest

Settings (environment variables):
    K8S_AI_API_KEY      API key the server accepts (default: newest key in keys.json)
    K8S_AI_CONTEXT      kube context of the test cluster (default: kind-k8s-ai)
    K8S_AI_KUBECONFIG   read-only kubeconfig to register (default: /tmp/k8s-ai-readonly-kubeconfig.yaml)
    K8S_AI_URL          A2A endpoint (default: http://localhost:9999)
    K8S_AI_ADMIN_URL    admin API (default: http://localhost:9998)

Tests that need the server are skipped when it isn't reachable.
"""

import json
import os
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parent
A2A_URL = os.getenv("K8S_AI_URL", "http://localhost:9999")
ADMIN_URL = os.getenv("K8S_AI_ADMIN_URL", "http://localhost:9998")
CONTEXT = os.getenv("K8S_AI_CONTEXT", "kind-k8s-ai")
KUBECONFIG = os.getenv("K8S_AI_KUBECONFIG", "/tmp/k8s-ai-readonly-kubeconfig.yaml")


def _api_key() -> str | None:
    if key := os.getenv("K8S_AI_API_KEY"):
        return key
    keys_file = ROOT / "keys.json"
    if keys_file.exists():
        keys = json.loads(keys_file.read_text()).get("api_keys", [])
        if keys:
            return max(keys, key=lambda k: k.get("created", ""))["key"]
    return None


def _server_up() -> bool:
    try:
        return httpx.get(f"{ADMIN_URL}/health", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="session")
def api_key() -> str:
    if not _server_up():
        pytest.skip(f"k8s-ai server not reachable at {ADMIN_URL}")
    key = _api_key()
    if not key:
        pytest.skip("set K8S_AI_API_KEY (or create keys.json with k8s-ai-server --generate-key)")
    return key


@pytest.fixture(scope="session")
def broken_web():
    """Make sure the deliberately broken test pod exists (kind clusters only)."""
    if not CONTEXT.startswith("kind-"):
        pytest.skip(f"refusing to create test workloads outside a kind cluster ({CONTEXT})")
    subprocess.run(
        ["kubectl", "--context", CONTEXT, "apply", "-f", str(ROOT / "testdata/broken-web.yaml")],
        check=True, capture_output=True,
    )
    return "broken-web"


@pytest.fixture(scope="session")
def session_token(api_key):
    """Register the test cluster with the read-only kubeconfig; delete the session afterwards."""
    if not Path(KUBECONFIG).exists():
        pytest.skip(f"{KUBECONFIG} not found; run ./create_readonly_kubeconfig.sh {CONTEXT}")
    headers = {"Authorization": f"Bearer {api_key}"}
    response = httpx.post(
        f"{ADMIN_URL}/sessions",
        headers=headers,
        json={"cluster_name": CONTEXT, "kubeconfig": Path(KUBECONFIG).read_text(), "ttl_hours": 1},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    assert data["success"], data.get("error")
    assert data["connectivity_status"] == "connected", data["connectivity_message"]
    yield data["session_token"]
    httpx.delete(f"{ADMIN_URL}/sessions/{data['session_token']}", headers=headers, timeout=10)


@pytest.fixture(scope="session")
def send(api_key):
    """Send one text message over A2A JSON-RPC and return the agent's text reply."""

    def _send(text: str, key: str | None = api_key) -> str:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        response = httpx.post(
            A2A_URL + "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": uuid.uuid4().hex,
                "method": "message/send",
                "params": {"message": {
                    "role": "user",
                    "messageId": uuid.uuid4().hex,
                    "parts": [{"kind": "text", "text": text}],
                }},
            },
            timeout=120,
        )
        response.raise_for_status()
        result = response.json()["result"]
        return "".join(p.get("text", "") for p in result.get("parts", []))

    return _send


def skill_json(reply: str) -> dict:
    """Extract the JSON payload from a successful skill reply."""
    assert "executed successfully" in reply, reply
    return json.loads(reply[reply.index("{"):])
