"""Static checks on the exported n8n workflow, so a broken export fails CI."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = json.loads((ROOT / "workflows" / "lead-automation.json").read_text(encoding="utf-8"))
SETUP_JS = (ROOT / "n8n" / "setup.js").read_text(encoding="utf-8")
NODES = {node["name"]: node for node in WORKFLOW["nodes"]}


def targets(name: str, output: int = 0) -> list[str]:
    return [c["node"] for c in WORKFLOW["connections"][name]["main"][output]]


def test_node_names_and_ids_are_unique():
    assert len(NODES) == len(WORKFLOW["nodes"])
    assert len({n["id"] for n in WORKFLOW["nodes"]}) == len(WORKFLOW["nodes"])


def test_connections_reference_existing_nodes():
    for source, outputs in WORKFLOW["connections"].items():
        assert source in NODES
        for output in outputs["main"]:
            for connection in output:
                assert connection["node"] in NODES


def test_expressions_reference_existing_nodes():
    referenced = set(re.findall(r"\$\('([^']+)'\)", json.dumps(WORKFLOW)))
    assert referenced <= set(NODES)


def test_happy_path_order():
    assert targets("Lead form webhook") == ["Config"]
    assert targets("Config") == ["Score lead with AI"]
    assert targets("Score lead with AI") == ["Save lead"]
    assert targets("Save lead") == ["Ask operator for approval"]
    assert targets("Ask operator for approval") == ["Wait for approval"]
    assert targets("Approved?") == ["Send reply to lead"]
    assert targets("Send reply to lead") == ["Mark replied"]


def test_reply_to_lead_is_only_reachable_after_valid_approval():
    """Every path to the lead email passes the wait, the token check and the decision check."""
    parents: dict[str, set[str]] = {}
    for source, outputs in WORKFLOW["connections"].items():
        for index, output in enumerate(outputs["main"]):
            for connection in output:
                parents.setdefault(connection["node"], set()).add(f"{source}#{index}")
    assert parents["Send reply to lead"] == {"Approved?#0"}
    assert parents["Approved?"] == {"Valid approval link?#0"}
    assert parents["Valid approval link?"] == {"Wait for approval#0"}
    assert targets("Valid approval link?", 1) == ["Mark link invalid or expired"]
    assert targets("Approved?", 1) == ["Mark rejected"]


def test_approval_requires_token_from_database():
    condition = NODES["Valid approval link?"]["parameters"]["conditions"]["conditions"][0]
    assert condition["leftValue"] == "={{ $json.body?.token ?? '' }}"
    assert "$('Save lead').item.json.approval_token" in condition["rightValue"]
    email_text = NODES["Ask operator for approval"]["parameters"]["text"]
    assert email_text.count("approval_token") == 2
    assert "decision=approve" in email_text and "decision=reject" in email_text


def test_links_go_to_confirmation_page_and_resume_needs_post():
    """A GET (e.g. a mail scanner prefetching links) must never resume the execution."""
    email_text = NODES["Ask operator for approval"]["parameters"]["text"]
    assert email_text.count("$('Config').item.json.approvalPageUrl") == 2
    assert email_text.count("encodeURIComponent($execution.resumeUrl)") == 2
    assert NODES["Wait for approval"]["parameters"]["httpMethod"] == "POST"
    decision = NODES["Approved?"]["parameters"]["conditions"]["conditions"][0]
    assert decision["leftValue"] == "={{ $json.body.decision }}"


def test_no_env_access_needed():
    assert "$env" not in json.dumps(WORKFLOW)
    names = {a["name"] for a in NODES["Config"]["parameters"]["assignments"]["assignments"]}
    assert names == {"operatorEmail", "mailFrom", "approvalPageUrl"}
    for name in names:
        assert name in SETUP_JS


def test_wait_has_a_time_limit():
    params = NODES["Wait for approval"]["parameters"]
    assert params["resume"] == "webhook"
    assert params["limitWaitTime"] is True


@pytest.mark.parametrize("name", [n for n, node in NODES.items() if "postgres" in node["type"]])
def test_sql_uses_parameters_not_string_interpolation(name):
    params = NODES[name]["parameters"]
    assert "{{" not in params["query"]
    assert params["options"]["queryReplacement"].startswith("={{ [")


def test_status_updates_only_touch_waiting_leads():
    for name in ("Mark replied", "Mark rejected", "Mark link invalid or expired"):
        assert "status = 'awaiting_approval'" in NODES[name]["parameters"]["query"]


def test_no_secrets_in_export_and_all_credentials_provisioned():
    dumped = json.dumps(WORKFLOW).lower()
    for needle in ("password", 'apikey":', "sk-", 'secret":'):
        assert needle not in dumped
    used = {
        cred["id"] for node in WORKFLOW["nodes"] for cred in node.get("credentials", {}).values()
    }
    provisioned = set(re.findall(r'id: "([A-Za-z0-9]+)"', SETUP_JS))
    assert used == provisioned


def test_webhook_requires_header_auth():
    webhook = NODES["Lead form webhook"]
    assert webhook["parameters"]["authentication"] == "headerAuth"
    assert webhook["parameters"]["path"] == "lead"
