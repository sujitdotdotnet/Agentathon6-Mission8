"""
GitHub Actions MCP client for the SecAgents Security Assessment server.

Connects to the SecAgents Streamable HTTP MCP endpoint in a single session so
follow-up tools (summary, findings, correlation, critic review, compliance,
and report generation) inspect the assessment that was just executed.

Environment variables:
  SECAGENTS_MCP_URL       MCP endpoint URL (default: https://secagents-mcp.onrender.com/mcp)
  SECAGENTS_API_KEY       Authentication token (stored as a GitHub Actions secret)
  SECAGENTS_AUTH_HEADER   Header name (default: Authorization)
  SECAGENTS_AUTH_PREFIX   Header value prefix (default: "Bearer ")
  REPO_URL                Full GitHub repository URL (e.g. https://github.com/owner/repo)
  IS_PRIVATE              "true" if repository is private (sends local file snapshot)
  DEMO_MODE               "true" to run the built-in demo scenario instead of the repo
  GITHUB_OUTPUT           GitHub Actions output file path (optional locally)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_MCP_URL = "https://secagents-mcp.onrender.com/mcp"
EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "results", "node_modules", ".mypy_cache", ".pytest_cache"}
EXCLUDED_FILES = {"uv.lock", "package-lock.json", "poetry.lock", "pnpm-lock.yaml", "secagents-report.md", "secagents-report.json"}
MAX_FILE_BYTES = 120_000
MAX_TOTAL_BYTES = 600_000
SEVERITY_RANK = {"NONE": 0, "INFO": 1, "LOW": 2, "MEDIUM": 3, "HIGH": 4, "CRITICAL": 5}


def _is_excluded_path(path: Path) -> bool:
    for part in path.parts:
        if part in EXCLUDED_DIRS:
            return True
    name = path.name
    if name == ".env" or name.startswith(".env.") or name in EXCLUDED_FILES:
        return True
    if name.endswith((".pem", ".key", ".p12", ".pfx", ".pyc")):
        return True
    return False


def build_headers(
    api_key: str | None = None,
    auth_header: str | None = None,
    auth_prefix: str | None = None,
) -> dict[str, str]:
    """Build authentication headers without ever printing secret values."""
    token = (os.environ.get("SECAGENTS_API_KEY", "") if api_key is None else api_key).strip()
    if not token:
        return {}
    header = (os.environ.get("SECAGENTS_AUTH_HEADER", "Authorization") if auth_header is None else auth_header).strip()
    if not header:
        header = "Authorization"
    if auth_prefix is None:
        raw_prefix = os.environ.get("SECAGENTS_AUTH_PREFIX", "").strip()
        if raw_prefix.lower() == "none":
            prefix = ""
        elif raw_prefix:
            prefix = raw_prefix if raw_prefix.endswith(" ") else f"{raw_prefix} "
        else:
            prefix = "Bearer " if header.lower() == "authorization" else ""
    else:
        prefix = auth_prefix
    return {header: f"{prefix}{token}"}


def collect_workspace_payload(root: Path = Path(".")) -> dict[str, Any]:
    """Collect safe, non-secret repository files for private repos or file-based schemas."""
    payload: dict[str, Any] = {}
    total_bytes = 0

    req_file = root / "requirements.txt"
    if req_file.is_file() and not _is_excluded_path(req_file):
        text = req_file.read_text(encoding="utf-8", errors="ignore")[:MAX_FILE_BYTES]
        payload["requirements_txt"] = text
        total_bytes += len(text.encode("utf-8"))

    dockerfile = root / "Dockerfile"
    if dockerfile.is_file() and not _is_excluded_path(dockerfile):
        text = dockerfile.read_text(encoding="utf-8", errors="ignore")[:MAX_FILE_BYTES]
        payload["dockerfile"] = text
        total_bytes += len(text.encode("utf-8"))

    yaml_parts: list[str] = []
    source_files: dict[str, str] = {}

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_excluded_path(rel):
            continue
        if rel.name in {"requirements.txt", "Dockerfile"}:
            continue
        suffix = rel.suffix.lower()
        if suffix not in {".py", ".yaml", ".yml", ".toml", ".json"}:
            continue
        size = path.stat().st_size
        if size == 0 or size > MAX_FILE_BYTES or total_bytes + size > MAX_TOTAL_BYTES:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        total_bytes += len(content.encode("utf-8"))
        posix_rel = rel.as_posix()
        if suffix in {".yaml", ".yml"}:
            yaml_parts.append(f"# --- {posix_rel} ---\n{content}")
        else:
            source_files[posix_rel] = content

    if yaml_parts:
        payload["config_yaml"] = "\n\n".join(yaml_parts)
    if source_files:
        payload["source_files"] = source_files
    return payload


def _schema_props(schema: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    props = schema.get("properties")
    return props if isinstance(props, dict) else {}


def _find_prop(props: dict[str, Any], candidates: tuple[str, ...]) -> str | None:
    lower_map = {k.lower(): k for k in props}
    for cand in candidates:
        if cand in props:
            return cand
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return None


def build_assessment_args(
    schema: dict[str, Any] | None,
    repo_url: str,
    is_private: bool = False,
    demo_mode: bool = False,
    workspace_root: Path = Path("."),
) -> dict[str, Any]:
    """Build arguments for run_assessment matched to its live MCP input schema."""
    props = _schema_props(schema)

    if demo_mode:
        demo_key = _find_prop(props, ("demo", "use_demo", "demo_mode"))
        return {demo_key or "demo": True}

    repo_key = _find_prop(
        props,
        ("github_url", "repo_url", "github_repo", "repository_url", "repo", "url"),
    )
    if not is_private and repo_url and (repo_key is not None or not props):
        return {repo_key or "repo_url": repo_url}

    collected = collect_workspace_payload(workspace_root)
    if not props:
        return collected

    args: dict[str, Any] = {}
    field_candidates: dict[str, tuple[str, ...]] = {
        "requirements_txt": ("requirements_txt", "requirements", "requirements_content", "deps"),
        "dockerfile": ("dockerfile", "dockerfile_content", "docker_file"),
        "config_yaml": ("config_yaml", "system_config", "config", "yaml_config", "config_text"),
        "source_files": ("source_files", "files", "code_files", "sources", "source_code"),
    }
    for data_key, candidates in field_candidates.items():
        if data_key not in collected:
            continue
        matched = _find_prop(props, candidates)
        if not matched:
            continue
        prop_type = str(props[matched].get("type", "")).lower()
        value = collected[data_key]
        if data_key == "source_files" and prop_type == "string":
            value = "\n\n".join(f"# === {k} ===\n{v}" for k, v in value.items())
        args[matched] = value

    if not args and repo_key and repo_url:
        args[repo_key] = repo_url
    return args


def build_report_args(schema: dict[str, Any] | None, fmt: str) -> dict[str, Any]:
    """Build arguments for generate_report matched to its live MCP input schema."""
    props = _schema_props(schema)
    fmt_key = _find_prop(props, ("format", "report_format", "output_format", "export_format")) or "format"
    if fmt_key in props and isinstance(props[fmt_key].get("enum"), list):
        enum_vals = props[fmt_key]["enum"]
        for val in enum_vals:
            if str(val).lower() == fmt.lower():
                return {fmt_key: val}
            if fmt.lower() == "markdown" and str(val).lower() in {"md", "markdown"}:
                return {fmt_key: val}
    return {fmt_key: fmt}


def build_findings_args(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Return empty dict unless get_findings explicitly requires parameters."""
    if not isinstance(schema, dict):
        return {}
    required = schema.get("required") or []
    props = _schema_props(schema)
    args: dict[str, Any] = {}
    for req in required:
        spec = props.get(req, {})
        if isinstance(spec.get("enum"), list) and spec["enum"]:
            args[req] = spec["enum"][0]
        elif str(spec.get("type", "")).lower() == "string":
            args[req] = "all"
    return args


def extract_text(result: Any) -> str:
    """Extract concatenated text blocks from an MCP CallToolResult."""
    if result is None:
        return ""
    blocks = getattr(result, "content", None) or []
    texts: list[str] = []
    for block in blocks:
        text = getattr(block, "text", None)
        if text:
            texts.append(str(text))
    if texts:
        return "\n".join(texts).strip()
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return json.dumps(structured, indent=2)
    return ""


def _parse_json_candidates(text: str) -> list[Any]:
    parsed: list[Any] = []
    stripped = text.strip()
    if not stripped:
        return parsed
    try:
        parsed.append(json.loads(stripped))
        return parsed
    except Exception:
        pass
    for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", stripped, re.IGNORECASE):
        chunk = match.group(1).strip()
        try:
            parsed.append(json.loads(chunk))
        except Exception:
            continue
    return parsed


def _walk_json_metrics(obj: Any, seen_findings: set[str], counts: dict[str, int], risks: list[str]) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            lk = key.lower()
            if lk in {"overall_risk", "risk_rating", "risk_level", "overall_severity"} and isinstance(value, str):
                norm = value.strip().upper()
                for label in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", "NONE"):
                    if label in norm:
                        risks.append(label)
                        break
            elif lk in {"critical_count", "critical", "num_critical"} and isinstance(value, int) and not isinstance(value, bool):
                counts["CRITICAL"] = max(counts["CRITICAL"], value)
            elif lk in {"high_count", "high", "num_high"} and isinstance(value, int) and not isinstance(value, bool):
                counts["HIGH"] = max(counts["HIGH"], value)
            elif lk in {"severity_counts", "by_severity", "counts_by_severity"} and isinstance(value, dict):
                for sk, sv in value.items():
                    if isinstance(sv, int) and not isinstance(sv, bool):
                        skey = sk.strip().upper()
                        if skey in counts:
                            counts[skey] = max(counts[skey], sv)
            elif lk == "severity" and isinstance(value, str):
                sval = value.strip().upper()
                if sval in {"CRITICAL", "HIGH"}:
                    finding_id = str(
                        obj.get("id")
                        or obj.get("finding_id")
                        or obj.get("cve")
                        or obj.get("cve_id")
                        or obj.get("title")
                        or obj.get("name")
                        or json.dumps(obj, sort_keys=True)
                    )
                    seen_findings.add(f"{sval}::{finding_id}")

        for value in obj.values():
            if isinstance(value, (dict, list)):
                _walk_json_metrics(value, seen_findings, counts, risks)
    elif isinstance(obj, list):
        for item in obj:
            _walk_json_metrics(item, seen_findings, counts, risks)


def _extract_text_metrics(text: str, counts: dict[str, int], risks: list[str]) -> None:
    risk_match = re.search(
        r"(?:overall[\s_-]*risk|risk[\s_-]*(?:rating|level))\s*[:=|*\-]+\s*\*{0,2}(CRITICAL|HIGH|MEDIUM|LOW|INFO|NONE)\b",
        text,
        re.IGNORECASE,
    )
    if risk_match:
        risks.append(risk_match.group(1).upper())

    for sev in ("CRITICAL", "HIGH"):
        for pattern in (
            rf"\b{sev}\b\s*(?:findings?|issues?|vulnerabilities|cves?)?\s*[:=|*\-]+\s*\**(\d+)\b",
            rf"\**(\d+)\**\s+{sev}\b",
        ):
            for match in re.finditer(pattern, text, re.IGNORECASE):
                counts[sev] = max(counts[sev], int(match.group(1)))


def evaluate_findings(payloads: list[str]) -> dict[str, Any]:
    """Derive overall risk rating, CRITICAL/HIGH counts, and blocking status."""
    seen_findings: set[str] = set()
    counts: dict[str, int] = {"CRITICAL": 0, "HIGH": 0}
    risks: list[str] = []

    for text in payloads:
        if not text:
            continue
        parsed_any = False
        for obj in _parse_json_candidates(text):
            parsed_any = True
            _walk_json_metrics(obj, seen_findings, counts, risks)
        if not parsed_any:
            _extract_text_metrics(text, counts, risks)

    seen_crit = sum(1 for item in seen_findings if item.startswith("CRITICAL::"))
    seen_high = sum(1 for item in seen_findings if item.startswith("HIGH::"))
    counts["CRITICAL"] = max(counts["CRITICAL"], seen_crit)
    counts["HIGH"] = max(counts["HIGH"], seen_high)

    if risks:
        overall_risk = max(risks, key=lambda r: SEVERITY_RANK.get(r, 0))
    elif counts["CRITICAL"] > 0:
        overall_risk = "CRITICAL"
    elif counts["HIGH"] > 0:
        overall_risk = "HIGH"
    else:
        overall_risk = "UNKNOWN"

    has_blocking = (
        counts["CRITICAL"] > 0
        or counts["HIGH"] > 0
        or overall_risk in {"CRITICAL", "HIGH"}
    )
    return {
        "overall_risk": overall_risk,
        "critical_count": counts["CRITICAL"],
        "high_count": counts["HIGH"],
        "has_blocking_findings": has_blocking,
    }


def write_github_outputs(summary_eval: dict[str, Any], output_path: str | None = None) -> None:
    """Write assessment metrics to GITHUB_OUTPUT when running in GitHub Actions."""
    path = os.environ.get("GITHUB_OUTPUT", "") if output_path is None else output_path
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"overall_risk={summary_eval['overall_risk']}\n")
        handle.write(f"critical_count={summary_eval['critical_count']}\n")
        handle.write(f"high_count={summary_eval['high_count']}\n")
        handle.write(f"has_blocking_findings={'true' if summary_eval['has_blocking_findings'] else 'false'}\n")


def _get_streamable_http_client():
    try:
        from mcp.client.streamable_http import streamablehttp_client  # type: ignore
        return streamablehttp_client
    except ImportError:
        from mcp.client.streamable_http import streamable_http_client  # type: ignore
        return streamable_http_client


async def _safe_call(session: Any, tool_name: str, args: dict[str, Any], available: set[str]) -> str:
    if tool_name not in available:
        return ""
    try:
        result = await session.call_tool(tool_name, args)
        return extract_text(result)
    except Exception as exc:
        print(f"[warn] Tool '{tool_name}' failed: {exc}", file=sys.stderr)
        return f"_(Tool `{tool_name}` returned an error: {exc})_"


async def _run_session(
    mcp_url: str,
    headers: dict[str, str],
    repo_url: str,
    is_private: bool,
    demo_mode: bool,
) -> tuple[dict[str, str], dict[str, Any]]:
    from mcp import ClientSession

    client_cm = _get_streamable_http_client()
    try:
        ctx = client_cm(mcp_url, headers=headers, timeout=60, sse_read_timeout=360)
    except TypeError:
        ctx = client_cm(mcp_url, headers=headers)

    async with ctx as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tool_schemas: dict[str, dict[str, Any]] = {}
            for tool in getattr(listed, "tools", []):
                name = getattr(tool, "name", "")
                schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
                if name:
                    tool_schemas[name] = schema
            available = set(tool_schemas.keys())
            print(f"[info] Connected to MCP server. Tools available: {len(available)}")

            if "run_assessment" not in available:
                raise RuntimeError(f"Tool 'run_assessment' not found. Available tools: {sorted(available)}")

            run_args = build_assessment_args(
                tool_schemas.get("run_assessment"),
                repo_url=repo_url,
                is_private=is_private,
                demo_mode=demo_mode,
            )
            print(f"[info] Calling run_assessment with argument keys: {sorted(run_args.keys())}")
            run_text = extract_text(await session.call_tool("run_assessment", run_args))

            summary_text = await _safe_call(session, "get_assessment_summary", {}, available)
            findings_text = await _safe_call(
                session,
                "get_findings",
                build_findings_args(tool_schemas.get("get_findings")),
                available,
            )
            correlation_text = await _safe_call(session, "get_correlation", {}, available)
            critic_text = await _safe_call(session, "get_critic_review", {}, available)
            compliance_text = await _safe_call(session, "get_compliance", {}, available)

            md_report = await _safe_call(
                session,
                "generate_report",
                build_report_args(tool_schemas.get("generate_report"), "markdown"),
                available,
            )
            json_report = await _safe_call(
                session,
                "generate_report",
                build_report_args(tool_schemas.get("generate_report"), "json"),
                available,
            )

    sections = {
        "run": run_text,
        "summary": summary_text,
        "findings": findings_text,
        "correlation": correlation_text,
        "critic": critic_text,
        "compliance": compliance_text,
        "md_report": md_report,
        "json_report": json_report,
    }
    eval_result = evaluate_findings([summary_text, json_report, findings_text, run_text, md_report])
    return sections, eval_result


def render_markdown_report(repo_url: str, sections: dict[str, str], eval_result: dict[str, Any]) -> str:
    gate_badge = "ACTION REQUIRED (CRITICAL/HIGH detected)" if eval_result["has_blocking_findings"] else "PASS (No CRITICAL/HIGH findings)"
    parts = [
        "# SecAgents Security Assessment Report",
        "",
        f"- **Repository:** {repo_url}",
        f"- **Overall Risk:** `{eval_result['overall_risk']}`",
        f"- **CRITICAL findings:** `{eval_result['critical_count']}`",
        f"- **HIGH findings:** `{eval_result['high_count']}`",
        f"- **Gate Status:** {gate_badge}",
        "",
    ]
    ordered = (
        ("Executive Summary", "summary"),
        ("Full Generated Report", "md_report"),
        ("Findings", "findings"),
        ("Cross-Signal Correlation", "correlation"),
        ("Critic Review (Confidence & Verification)", "critic"),
        ("Compliance Posture", "compliance"),
    )
    for title, key in ordered:
        body = sections.get(key, "").strip()
        if body:
            parts.extend([f"## {title}", "", body, ""])
    if not any(sections.get(k, "").strip() for _, k in ordered) and sections.get("run", "").strip():
        parts.extend(["## Assessment Output", "", sections["run"].strip(), ""])
    return "\n".join(parts).strip() + "\n"


async def run_mcp_assessment() -> int:
    mcp_url = os.environ.get("SECAGENTS_MCP_URL", DEFAULT_MCP_URL).strip() or DEFAULT_MCP_URL
    api_key = os.environ.get("SECAGENTS_API_KEY", "").strip()
    if not api_key:
        print(
            "[error] SECAGENTS_API_KEY secret is not set. Add it under "
            "Repository Settings -> Secrets and variables -> Actions.",
            file=sys.stderr,
        )
        return 1

    repo_url = os.environ.get("REPO_URL", "").strip()
    is_private = os.environ.get("IS_PRIVATE", "false").strip().lower() == "true"
    demo_mode = os.environ.get("DEMO_MODE", "false").strip().lower() == "true"
    headers = build_headers(api_key=api_key)

    last_err: Exception | None = None
    sections: dict[str, str] | None = None
    eval_result: dict[str, Any] | None = None

    for attempt in range(1, 4):
        try:
            print(f"[info] Connecting to SecAgents MCP ({mcp_url}) — attempt {attempt}/3...")
            sections, eval_result = await _run_session(mcp_url, headers, repo_url, is_private, demo_mode)
            break
        except Exception as exc:
            last_err = exc
            print(f"[warn] Attempt {attempt} failed: {exc}", file=sys.stderr)
            if attempt < 3:
                wait_seconds = attempt * 15
                print(f"[info] Waiting {wait_seconds}s (allowing Render cold start) before retrying...")
                await asyncio.sleep(wait_seconds)

    if sections is None or eval_result is None:
        raise RuntimeError(f"Failed to complete SecAgents assessment after 3 attempts: {last_err}")

    md_output = render_markdown_report(repo_url, sections, eval_result)
    Path("secagents-report.md").write_text(md_output, encoding="utf-8")

    json_payload = sections.get("json_report") or sections.get("run") or ""
    if json_payload.strip():
        try:
            parsed = json.loads(json_payload)
            Path("secagents-report.json").write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        except Exception:
            Path("secagents-report.json").write_text(
                json.dumps({"evaluation": eval_result, "raw": json_payload}, indent=2),
                encoding="utf-8",
            )
    else:
        Path("secagents-report.json").write_text(
            json.dumps({"evaluation": eval_result, "summary": sections.get("summary", "")}, indent=2),
            encoding="utf-8",
        )

    write_github_outputs(eval_result)
    print(
        f"[info] Assessment complete: risk={eval_result['overall_risk']} "
        f"critical={eval_result['critical_count']} high={eval_result['high_count']} "
        f"blocking={eval_result['has_blocking_findings']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_mcp_assessment()))
