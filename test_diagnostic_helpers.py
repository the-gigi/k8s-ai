"""Unit tests for the diagnostic helpers and skill-call parsing; no cluster needed."""

from types import SimpleNamespace as NS

from k8s_ai.server.diagnostic_executor import K8sDiagnosticExecutor, container_problems, is_unscheduled


def make_pod(node_name=None, scheduled=None, waiting=None, terminated=None):
    state = NS(waiting=waiting, terminated=terminated)
    conditions = [] if scheduled is None else [NS(type="PodScheduled", status="True" if scheduled else "False")]
    return NS(
        spec=NS(node_name=node_name, containers=[NS(name="app", image="nginx:nope")]),
        status=NS(conditions=conditions, container_statuses=[NS(name="app", image="nginx:nope", state=state)]),
    )


def test_container_problems_reports_image_pull_backoff():
    pod = make_pod(node_name="n1", waiting=NS(reason="ImagePullBackOff", message="Back-off pulling image"))
    assert container_problems(pod) == [{
        "container": "app", "image": "nginx:nope", "reason": "ImagePullBackOff", "message": "Back-off pulling image",
    }]


def test_container_problems_ignores_clean_exit_and_running():
    assert container_problems(make_pod(terminated=NS(reason="Completed", exit_code=0, message=None))) == []
    assert container_problems(make_pod()) == []


def test_is_unscheduled():
    assert is_unscheduled(make_pod(scheduled=False))
    assert is_unscheduled(make_pod())
    assert not is_unscheduled(make_pod(node_name="n1"))
    assert not is_unscheduled(make_pod(scheduled=True))


def test_parse_skill_call():
    call = K8sDiagnosticExecutor().parse_skill_call(
        "kubernetes_diagnose_issue: session_token=tok, issue_description=pods not starting, namespace=default"
    )
    assert call["skill_id"] == "kubernetes_diagnose_issue"
    assert call["parameters"] == {"session_token": "tok", "issue_description": "pods not starting", "namespace": "default"}


def test_free_text_is_not_a_skill_call():
    assert K8sDiagnosticExecutor().parse_skill_call("What can you do?") is None
