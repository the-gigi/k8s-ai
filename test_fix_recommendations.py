"""Integration tests for kubernetes_fix_recommendations (see conftest.py for setup)."""

from conftest import skill_json


def test_image_pull_failure_recommendations(send, session_token, broken_web):
    data = skill_json(send(
        f"kubernetes_fix_recommendations: session_token={session_token}, issue_type=pending_pods, namespace=default"
    ))
    assert data["overall_severity"] == "high"
    issues = {r["issue"]: r for r in data["fix_recommendations"]}
    image_pull = issues["Image pull failures"]
    assert image_pull["detailed_analysis"][0]["image"] == "nginx:does-not-exist-1.0"
    assert any(broken_web in c for c in image_pull["kubectl_commands"])
    # broken-web is scheduled, so it must not be reported as a scheduling problem
    assert "Pods stuck in Pending state" not in issues
    assert data["cluster_health"]["unscheduled_pods"] == 0


def test_resource_name_filters_to_one_pod(send, session_token, broken_web):
    data = skill_json(send(
        f"kubernetes_fix_recommendations: session_token={session_token}, issue_type=general, "
        "resource_name=no-such-pod, namespace=default"
    ))
    assert data["resource_name"] == "no-such-pod"
    assert data["cluster_health"]["total_pods"] == 0
    assert data["fix_recommendations"] == []
