"""
Post-decision automation for SecAgents GitHub Actions Human Approval Gate.

Handles BOTH reviewer decisions via DECISION=approved|rejected:
  - approved: runs inside `human-approval-gate` after "Approve and deploy"
  - rejected: runs inside `human-rejection-notify` after "Reject"

Actions:
  1. Creates a Jira ticket via Jira Cloud REST API v3 (if Jira secrets are set).
  2. Sends a Slack Block Kit notification via Incoming Webhook (if configured).
  3. Writes decision details, Jira link, and Slack status to $GITHUB_STEP_SUMMARY.

Never fails if Jira or Slack secrets are not yet configured — logs a clear
notice so the workflow completes cleanly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PRIORITY_MAP = {
    "CRITICAL": "Highest",
    "HIGH": "High",
    "MEDIUM": "Medium",
    "LOW": "Low",
    "INFO": "Lowest",
    "UNKNOWN": "Medium",
}


def normalize_decision(raw: str | None) -> str:
    return "rejected" if str(raw or "").strip().lower() == "rejected" else "approved"


def load_summary(path: Path = Path("reports/secagents-summary.json")) -> dict[str, Any]:
    if not path.is_file():
        return {
            "overall_risk": os.environ.get("FALLBACK_RISK", "UNKNOWN"),
            "critical_count": int(os.environ.get("FALLBACK_CRITICAL", "0") or 0),
            "high_count": int(os.environ.get("FALLBACK_HIGH", "0") or 0),
            "medium_count": int(os.environ.get("FALLBACK_MEDIUM", "0") or 0),
            "low_count": int(os.environ.get("FALLBACK_LOW", "0") or 0),
            "total_findings": 0,
            "owasp_score": None,
            "cves": [],
            "kev_hits": [],
            "top_findings": [],
            "compliance_gaps": [],
            "containment_actions": [],
            "generated_files": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _adf_paragraph(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _adf_bullet_list(items: list[str]) -> dict[str, Any]:
    return {
        "type": "bulletList",
        "content": [
            {"type": "listItem", "content": [_adf_paragraph(item[:250])]}
            for item in items
        ],
    }


def build_jira_payload(
    summary: dict[str, Any],
    project_key: str,
    issue_type: str,
    repo: str,
    sha: str,
    actor: str,
    run_url: str,
    decision: str = "approved",
) -> dict[str, Any]:
    """Build a Jira Cloud REST API v3 payload using Atlassian Document Format (ADF)."""
    decision = normalize_decision(decision)
    risk = str(summary.get("overall_risk", "UNKNOWN")).upper()
    short_sha = sha[:8] if sha else "n/a"

    if decision == "rejected":
        prefix = "[SecAgents][REJECTED]"
        lead_text = (
            f"REJECTED at GitHub Human Approval Gate by @{actor}. "
            "Remediation is required before release."
        )
        decision_label = "gate-rejected"
    else:
        prefix = "[SecAgents]"
        lead_text = f"Approved via GitHub Human Approval Gate by @{actor}."
        decision_label = "gate-approved"

    issue_summary = (
        f"{prefix} {risk} security findings in {repo} ({short_sha}) — "
        f"C:{summary.get('critical_count', 0)} H:{summary.get('high_count', 0)} "
        f"M:{summary.get('medium_count', 0)} L:{summary.get('low_count', 0)}"
    )[:240]

    content: list[dict[str, Any]] = [
        _adf_paragraph(lead_text),
        _adf_bullet_list(
            [
                f"Repository: {repo}",
                f"Commit: {sha or 'n/a'}",
                f"Decision: {decision.upper()}",
                f"Overall Risk: {risk}",
                (
                    f"Findings — Critical: {summary.get('critical_count', 0)}, "
                    f"High: {summary.get('high_count', 0)}, "
                    f"Medium: {summary.get('medium_count', 0)}, "
                    f"Low: {summary.get('low_count', 0)}"
                ),
                f"OWASP AI Posture Score: {summary.get('owasp_score') if summary.get('owasp_score') is not None else 'n/a'}",
                f"CISA KEV Hits: {', '.join(summary.get('kev_hits', [])) or 'None'}",
                f"Reports Attached in Actions: {', '.join(f.upper() for f in summary.get('generated_files', [])) or 'n/a'}",
            ]
        ),
    ]

    top_findings = [
        f"[{f.get('severity', 'INFO')}] {(f.get('id', '') + ' - ') if f.get('id') else ''}{f.get('title', '')}"
        for f in summary.get("top_findings", [])[:10]
    ]
    if top_findings:
        content.append(_adf_paragraph("Top Findings:"))
        content.append(_adf_bullet_list(top_findings))

    gaps = [str(g) for g in summary.get("compliance_gaps", [])[:8]]
    if gaps:
        content.append(_adf_paragraph("Compliance Gaps:"))
        content.append(_adf_bullet_list(gaps))

    actions = [str(a) for a in summary.get("containment_actions", [])[:8]]
    if actions:
        content.append(_adf_paragraph("Proposed Containment Actions (manual review):"))
        content.append(_adf_bullet_list(actions))

    if run_url:
        content.append(
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "Full reports (MD, JSON, DOCX, XLSX, PDF, PPTX): "},
                    {
                        "type": "text",
                        "text": run_url,
                        "marks": [{"type": "link", "attrs": {"href": run_url}}],
                    },
                ],
            }
        )

    return {
        "fields": {
            "project": {"key": project_key},
            "summary": issue_summary,
            "issuetype": {"name": issue_type or "Bug"},
            "priority": {"name": PRIORITY_MAP.get(risk, "Medium")},
            "labels": ["secagents", "security-assessment", decision_label, f"risk-{risk.lower()}"],
            "description": {"type": "doc", "version": 1, "content": content},
        }
    }


def create_jira_ticket(
    summary: dict[str, Any],
    repo: str,
    sha: str,
    actor: str,
    run_url: str,
    decision: str = "approved",
) -> dict[str, str] | None:
    """Create a Jira Cloud ticket if all required env vars are configured."""
    base_url = os.environ.get("JIRA_BASE_URL", "").strip().rstrip("/")
    email = os.environ.get("JIRA_EMAIL", "").strip()
    token = os.environ.get("JIRA_API_TOKEN", "").strip()
    project_key = os.environ.get("JIRA_PROJECT_KEY", "").strip()
    issue_type = os.environ.get("JIRA_ISSUE_TYPE", "Bug").strip() or "Bug"

    if not all((base_url, email, token, project_key)):
        missing = [
            name
            for name, val in (
                ("JIRA_BASE_URL", base_url),
                ("JIRA_EMAIL", email),
                ("JIRA_API_TOKEN", token),
                ("JIRA_PROJECT_KEY", project_key),
            )
            if not val
        ]
        print(f"[info] Jira ticket skipped — missing GitHub secret(s)/var(s): {', '.join(missing)}")
        return None

    import httpx

    payload = build_jira_payload(
        summary, project_key, issue_type, repo, sha, actor, run_url, decision=decision
    )
    endpoint = f"{base_url}/rest/api/3/issue"
    resp = httpx.post(
        endpoint,
        auth=(email, token),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Jira API returned HTTP {resp.status_code}: {resp.text[:400]}")

    body = resp.json()
    key = str(body.get("key", ""))
    browse_url = f"{base_url}/browse/{key}" if key else base_url
    print(f"[info] Created Jira ticket ({decision}): {key} ({browse_url})")
    return {"key": key, "url": browse_url}


def build_slack_payload(
    summary: dict[str, Any],
    repo: str,
    sha: str,
    actor: str,
    run_url: str,
    jira_info: dict[str, str] | None,
    decision: str = "approved",
) -> dict[str, Any]:
    """Build a Slack Block Kit message payload for approved or rejected decisions."""
    decision = normalize_decision(decision)
    risk = str(summary.get("overall_risk", "UNKNOWN")).upper()
    short_sha = sha[:8] if sha else "n/a"
    files_list = ", ".join(f.upper() for f in summary.get("generated_files", [])) or "MD, JSON, DOCX, XLSX, PDF, PPTX"

    if decision == "rejected":
        header_text = f"SecAgents Gate REJECTED — {risk} Risk"
        actor_label = "*Rejected by:*"
        fallback_text = f"SecAgents assessment REJECTED for {repo} ({short_sha}) — Risk: {risk}"
    else:
        header_text = f"SecAgents Approval Passed — {risk} Risk"
        actor_label = "*Approved by:*"
        fallback_text = f"SecAgents assessment approved for {repo} ({short_sha}) — Risk: {risk}"

    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": header_text,
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Repository:*\n`{repo}`"},
                {"type": "mrkdwn", "text": f"{actor_label}\n`@{actor}`"},
                {"type": "mrkdwn", "text": f"*Commit:*\n`{short_sha}`"},
                {
                    "type": "mrkdwn",
                    "text": (
                        f"*Findings:*\nC: `{summary.get('critical_count', 0)}` | "
                        f"H: `{summary.get('high_count', 0)}` | "
                        f"M: `{summary.get('medium_count', 0)}` | "
                        f"L: `{summary.get('low_count', 0)}`"
                    ),
                },
                {"type": "mrkdwn", "text": f"*CISA KEV:*\n`{', '.join(summary.get('kev_hits', [])) or 'None'}`"},
                {"type": "mrkdwn", "text": f"*Reports:*\n{files_list}"},
            ],
        },
    ]

    top_findings = summary.get("top_findings", [])[:5]
    if top_findings:
        lines = "\n".join(
            f"• *[{f.get('severity', 'INFO')}]* {f.get('title', '')[:120]}"
            for f in top_findings
        )
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Top Findings:*\n{lines}"}})

    links: list[str] = []
    if jira_info and jira_info.get("url"):
        links.append(f"<{jira_info['url']}|Jira Ticket {jira_info.get('key', '')}>")
    if run_url:
        links.append(f"<{run_url}|Download All Reports & View Run>")
    if links:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": " | ".join(links)}})

    return {
        "text": fallback_text,
        "blocks": blocks,
    }


def send_slack_notification(
    summary: dict[str, Any],
    repo: str,
    sha: str,
    actor: str,
    run_url: str,
    jira_info: dict[str, str] | None,
    decision: str = "approved",
) -> bool:
    """Send a Slack notification if SLACK_WEBHOOK_URL is configured."""
    webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not webhook:
        print("[info] Slack notification skipped — SLACK_WEBHOOK_URL secret is not set.")
        return False

    import httpx

    payload = build_slack_payload(summary, repo, sha, actor, run_url, jira_info, decision=decision)
    resp = httpx.post(webhook, json=payload, timeout=30)
    if not (200 <= resp.status_code < 300):
        raise RuntimeError(f"Slack webhook returned HTTP {resp.status_code}: {resp.text[:300]}")
    print(f"[info] Sent Slack notification ({decision}).")
    return True


def write_summary_and_outputs(
    summary: dict[str, Any],
    repo: str,
    sha: str,
    actor: str,
    jira_info: dict[str, str] | None,
    slack_ok: bool,
    decision: str = "approved",
) -> None:
    decision = normalize_decision(decision)
    gh_out = os.environ.get("GITHUB_OUTPUT", "")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as handle:
            handle.write(f"jira_issue_key={jira_info['key'] if jira_info else ''}\n")
            handle.write(f"jira_issue_url={jira_info['url'] if jira_info else ''}\n")
            handle.write(f"slack_notified={'true' if slack_ok else 'false'}\n")

    gh_sum = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if gh_sum:
        if decision == "rejected":
            heading = "## Human Approval Gate — Rejected (FAIL)"
            actor_line = f"- **Rejected by:** `@{actor}` (or required reviewer)"
        else:
            heading = "## Human Approval Gate — Approved (PASS)"
            actor_line = f"- **Approved by:** `@{actor}`"

        jira_line = (
            f"[{jira_info['key']}]({jira_info['url']})"
            if jira_info
            else "_Skipped (configure `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT_KEY`)_"
        )
        slack_line = "Sent" if slack_ok else "_Skipped (configure `SLACK_WEBHOOK_URL`)_"
        lines = [
            heading,
            "",
            actor_line,
            f"- **Repository:** `{repo}`",
            f"- **Commit:** `{sha}`",
            f"- **Overall Risk:** `{summary.get('overall_risk', 'UNKNOWN')}`",
            (
                f"- **Counts:** Critical `{summary.get('critical_count', 0)}` | "
                f"High `{summary.get('high_count', 0)}` | "
                f"Medium `{summary.get('medium_count', 0)}` | "
                f"Low `{summary.get('low_count', 0)}`"
            ),
            f"- **Jira Ticket:** {jira_line}",
            f"- **Slack Notification:** {slack_line}",
            "",
        ]
        with open(gh_sum, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))


def main() -> int:
    summary = load_summary()
    repo = os.environ.get("REPO_NAME") or os.environ.get("GITHUB_REPOSITORY", "")
    sha = os.environ.get("COMMIT_SHA") or os.environ.get("GITHUB_SHA", "")
    actor = os.environ.get("APPROVED_BY") or os.environ.get("GITHUB_ACTOR", "unknown")
    run_url = os.environ.get("RUN_URL", "")
    decision = normalize_decision(os.environ.get("DECISION", "approved"))

    jira_info = create_jira_ticket(summary, repo, sha, actor, run_url, decision=decision)
    slack_ok = send_slack_notification(summary, repo, sha, actor, run_url, jira_info, decision=decision)
    write_summary_and_outputs(summary, repo, sha, actor, jira_info, slack_ok, decision=decision)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
