"""Integration tests for the k8s-ai diagnostic skills over A2A (see conftest.py for setup)."""

import httpx

from conftest import A2A_URL, ADMIN_URL, skill_json


def test_admin_health(api_key):
    assert httpx.get(f"{ADMIN_URL}/health").json()["status"] == "healthy"


def test_agent_card_is_public_and_documents_session_token(api_key):
    card = httpx.get(f"{A2A_URL}/.well-known/agent-card.json").json()
    assert card["name"] == "k8s-ai Diagnostic Agent"
    skill = card["skills"][0]
    assert skill["id"] == "kubernetes_diagnostics"
    assert "session_token is required" in skill["description"]


def test_requests_without_api_key_are_rejected(api_key):
    response = httpx.post(f"{A2A_URL}/", json={"jsonrpc": "2.0", "id": "1", "method": "message/send"})
    assert response.status_code == 401


def test_sessions_are_listed_for_their_owner(api_key, session_token):
    sessions = httpx.get(f"{ADMIN_URL}/sessions/mine", headers={"Authorization": f"Bearer {api_key}"}).json()
    mine = [s for s in sessions["sessions"] if s["session_token"] == session_token]
    assert len(mine) == 1 and mine[0]["is_expired"] is False


def test_free_text_gets_usage_help(send):
    reply = send("What diagnostic capabilities do you have?")
    assert "kubernetes_diagnose_issue" in reply
    assert "session_token" in reply


def test_session_token_is_required(send):
    reply = send("kubernetes_diagnose_issue: issue_description=anything, namespace=default")
    assert "session_token parameter is required" in reply


def test_invalid_session_token_is_rejected(send):
    reply = send("kubernetes_diagnose_issue: session_token=bogus, issue_description=anything, namespace=default")
    assert "Invalid or expired session token" in reply


def test_diagnose_issue_finds_image_pull_failure(send, session_token, broken_web):
    data = skill_json(send(
        f"kubernetes_diagnose_issue: session_token={session_token}, "
        "issue_description=a pod is not running, namespace=default"
    ))
    assert data["health_status"] != "healthy"
    issues = [i for i in data["identified_issues"] if i["pod"] == broken_web]
    assert any(i.get("reason") in ("ImagePullBackOff", "ErrImagePull") for i in issues), issues
    assert any("nginx:does-not-exist-1.0" in a for a in data["recommended_actions"]), data["recommended_actions"]
    # The pod is scheduled; it's an image problem, not a scheduling one
    assert not any("scheduling" in a for a in data["recommended_actions"])


def test_diagnose_issue_all_namespaces(send, session_token):
    data = skill_json(send(
        f"kubernetes_diagnose_issue: session_token={session_token}, issue_description=overview, namespace=all"
    ))
    assert data["cluster_data"]["pod_count"] > 1  # kube-system pods are included


def test_pod_health(send, session_token, broken_web):
    data = skill_json(send(f"kubernetes_resource_health: session_token={session_token}, resource_type=pods, namespace=default"))
    assert data["resource_type"] == "pod"
    assert any(i["resource"] == broken_web for i in data["issues_found"])


def test_deployment_health(send, session_token):
    data = skill_json(send(f"kubernetes_resource_health: session_token={session_token}, resource_type=deployment, namespace=kube-system"))
    names = [c["deployment"] for c in data["detailed_checks"]]
    assert "coredns" in names
    assert data["health_status"] == "healthy"


def test_node_health(send, session_token):
    data = skill_json(send(f"kubernetes_resource_health: session_token={session_token}, resource_type=node"))
    assert data["cluster_data"]["total_resources"] >= 1
    assert all(c["ready"] for c in data["detailed_checks"])


def test_unsupported_resource_type(send, session_token):
    reply = send(f"kubernetes_resource_health: session_token={session_token}, resource_type=service")
    assert "not supported yet" in reply


def test_cluster_wide_log_analysis_reports_warnings(send, session_token, broken_web):
    data = skill_json(send(f"kubernetes_analyze_logs: session_token={session_token}, log_source=cluster-wide, time_range=2h, namespace=default"))
    assert data["error_summary"]["warning_count"] >= 1
    assert data["recommendations"] != ["No significant issues in log patterns"]


def test_pod_log_analysis(send, session_token, broken_web):
    data = skill_json(send(f"kubernetes_analyze_logs: session_token={session_token}, log_source={broken_web}, namespace=default"))
    pod_logs = data["pod_logs"]
    assert pod_logs["pod"] == broken_web
    # The container never started, so its logs can't be read
    assert pod_logs["containers"][0]["available"] is False
