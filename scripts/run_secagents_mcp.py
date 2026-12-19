"""
GitHub Actions MCP client for the SecAgents Security Assessment server.

Aligned with the exact schemas in secagents/mcp_server.py and secagents/mcp_work.py:
  - run_assessment(logs, requirements, dockerfile, config, code, github, demo)
  - Follow-up tools in the same MCP session:
      get_assessment_summary, get_findings, get_correlation, get_critic_review,
      get_compliance, get_incident_steps, get_containment_actions,
      check_known_exploited (for discovered CVEs)
  - All 5 native report formats via generate_report(format=...):
      md (text), json, docx, xlsx, pdf (base64 decoded)
  - Plus an executive PPTX slide deck built from the structured assessment data
    via python-pptx (saved to reports/secagents-report.pptx).

Every SecAgents --full tool returns an envelope:
  {"tool", "status", "data", "warnings", "redactions", "truncated"}
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_MCP_URL = "https://secagents-mcp.onrender.com/mcp"
REPORTS_DIR = Path("reports")
NATIVE_REPORT_FORMATS = ("md", "json", "docx", "xlsx", "pdf")
DEFAULT_FINDING_SECTIONS = ("vulns", "owasp", "logs", "cves", "incidents", "compliance")

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "results",
    "reports",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
}
EXCLUDED_FILES = {
    "uv.lock",
    "package-lock.json",
    "poetry.lock",
    "pnpm-lock.yaml",
    "secagents-report.md",
    "secagents-report.json",
}
MAX_FILE_BYTES = 120_000
MAX_CODE_BYTES = 1_800_000
MAX_CODE_FILES = 250
MAX_KEV_LOOKUPS = 10

SEVERITY_RANK = {"NONE": 0, "INFO": 1, "LOW": 2, "MEDIUM": 3, "HIGH": 4, "CRITICAL": 5}
CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)


def _is_excluded_path(path: Path) -> bool:
    for part in path.parts:
        if part in EXCLUDED_DIRS:
            return True
    name = path.name
    if name == ".env" or name.startswith(".env.") or name in EXCLUDED_FILES:
        return True
    if name.endswith((".pem", ".key", ".p12", ".pfx", ".pyc", ".pdf", ".docx", ".xlsx", ".pptx", ".zip")):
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


def extract_requirements_text(root: Path = Path(".")) -> str:
    """Return requirements.txt contents, or pinned package==version lines parsed from uv.lock."""
    req_file = root / "requirements.txt"
    if req_file.is_file() and not _is_excluded_path(req_file):
        return req_file.read_text(encoding="utf-8", errors="ignore")[:MAX_CODE_BYTES].strip()

    uv_lock = root / "uv.lock"
    if not uv_lock.is_file():
        return ""
    try:
        data = tomllib.loads(uv_lock.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[warn] Could not parse uv.lock: {exc}", file=sys.stderr)
        return ""

    pinned: list[str] = []
    seen: set[str] = set()
    for pkg in data.get("package", []):
        if not isinstance(pkg, dict):
            continue
        name = str(pkg.get("name", "")).strip()
        version = str(pkg.get("version", "")).strip()
        source = pkg.get("source", {}) or {}
        if isinstance(source, dict) and ("virtual" in source or "editable" in source):
            continue
        if not name or not version:
            continue
        line = f"{name}=={version}"
        key = line.lower()
        if key not in seen:
            seen.add(key)
            pinned.append(line)
    return "\n".join(sorted(pinned))[:MAX_CODE_BYTES]


def collect_workspace_code_bundle(root: Path = Path(".")) -> str:
    """Bundle safe repository source files using SecAgents' '### FILE: path' delimiter."""
    chunks: list[str] = []
    total_bytes = 0
    count = 0

    for path in sorted(root.rglob("*")):
        if count >= MAX_CODE_FILES:
            break
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_excluded_path(rel):
            continue
        if rel.name in {"requirements.txt", "Dockerfile"}:
            continue
        suffix = rel.suffix.lower()
        if suffix not in {".py", ".js", ".ts", ".tsx", ".jsx", ".yaml", ".yml", ".toml", ".json", ".sh", ".sql"}:
            continue
        size = path.stat().st_size
        if size == 0 or size > MAX_FILE_BYTES or total_bytes + size > MAX_CODE_BYTES:
            continue
        body = path.read_text(encoding="utf-8", errors="ignore")
        if "\x00" in body:
            continue
        header = f"### FILE: {rel.as_posix()}\n"
        chunk = header + body.rstrip("\n") + "\n"
        chunk_bytes = len(chunk.encode("utf-8", errors="replace"))
        if total_bytes + chunk_bytes > MAX_CODE_BYTES:
            break
        chunks.append(chunk)
        total_bytes += chunk_bytes
        count += 1

    return "\n".join(chunks)


def collect_config_yaml(root: Path = Path(".")) -> str:
    """Combine non-secret YAML configuration files from the repository."""
    parts: list[str] = []
    total_bytes = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_excluded_path(rel):
            continue
        if rel.suffix.lower() not in {".yaml", ".yml"}:
            continue
        size = path.stat().st_size
        if size == 0 or size > MAX_FILE_BYTES or total_bytes + size > 250_000:
            continue
        body = path.read_text(encoding="utf-8", errors="ignore")
        parts.append(f"# --- {rel.as_posix()} ---\n{body}")
        total_bytes += len(body.encode("utf-8", errors="replace"))
    return "\n\n".join(parts)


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
    """Build arguments matching SecAgents' run_assessment schema.

    Never passes both `github` and `code` (SecAgents rejects that combination).
    """
    props = _schema_props(schema)

    if demo_mode:
        demo_key = _find_prop(props, ("demo", "use_demo", "demo_mode")) or "demo"
        return {demo_key: True}

    args: dict[str, Any] = {}
    repo_key = _find_prop(
        props,
        ("github", "github_url", "repo_url", "github_repo", "repository_url", "repo", "url"),
    )
    req_key = _find_prop(props, ("requirements", "requirements_txt", "requirements_content", "deps"))
    docker_key = _find_prop(props, ("dockerfile", "dockerfile_content", "docker_file"))
    cfg_key = _find_prop(props, ("config", "config_yaml", "system_config", "yaml_config"))
    code_key = _find_prop(props, ("code", "source_files", "files", "code_files"))

    requirements_text = extract_requirements_text(workspace_root)
    dockerfile_path = workspace_root / "Dockerfile"
    dockerfile_text = (
        dockerfile_path.read_text(encoding="utf-8", errors="ignore")[:MAX_FILE_BYTES]
        if dockerfile_path.is_file() and not _is_excluded_path(dockerfile_path)
        else ""
    )
    config_text = collect_config_yaml(workspace_root)

    if not is_private and repo_url and (repo_key is not None or not props):
        args[repo_key or "github"] = repo_url
        if requirements_text and (req_key is not None or not props):
            args[req_key or "requirements"] = requirements_text
        if config_text and (cfg_key is not None or not props):
            args[cfg_key or "config"] = config_text
        return args

    # Private repo (or schema without repo link): send '### FILE:' code bundle instead of github
    code_bundle = collect_workspace_code_bundle(workspace_root)
    if code_bundle and (code_key is not None or not props):
        args[code_key or "code"] = code_bundle
    if requirements_text and (req_key is not None or not props):
        args[req_key or "requirements"] = requirements_text
    if dockerfile_text and (docker_key is not None or not props):
        args[docker_key or "dockerfile"] = dockerfile_text
    if config_text and (cfg_key is not None or not props):
        args[cfg_key or "config"] = config_text

    if not args and repo_key and repo_url:
        args[repo_key] = repo_url
    return args


def build_report_args(schema: dict[str, Any] | None, fmt: str) -> dict[str, Any]:
    """Build arguments for generate_report using SecAgents' exact format codes (md/json/docx/xlsx/pdf)."""
    props = _schema_props(schema)
    fmt_key = _find_prop(props, ("format", "report_format", "output_format", "export_format")) or "format"
    if fmt_key in props and isinstance(props[fmt_key].get("enum"), list):
        enum_vals = props[fmt_key]["enum"]
        for val in enum_vals:
            if str(val).lower() == fmt.lower():
                return {fmt_key: val}
            if fmt.lower() == "md" and str(val).lower() in {"md", "markdown"}:
                return {fmt_key: val}
    return {fmt_key: fmt}


def discover_finding_sections(schema: dict[str, Any] | None) -> list[str]:
    """Extract section enum names from get_findings schema if declared."""
    props = _schema_props(schema)
    sec_key = _find_prop(props, ("section", "category", "agent"))
    if sec_key and isinstance(props[sec_key].get("enum"), list):
        vals = [str(v) for v in props[sec_key]["enum"] if str(v).strip()]
        if vals:
            return vals
    return list(DEFAULT_FINDING_SECTIONS)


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


def unwrap_envelope(raw_text: str) -> tuple[str, Any, list[str]]:
    """Unwrap SecAgents' {"tool", "status", "data", "warnings", ...} envelope.

    Returns (status, data, warnings). Falls back cleanly if text is not an envelope.
    """
    stripped = (raw_text or "").strip()
    if not stripped:
        return "empty", None, []
    try:
        parsed = json.loads(stripped)
    except Exception:
        return "raw", stripped, []
    if isinstance(parsed, dict) and "data" in parsed and "status" in parsed and "tool" in parsed:
        warnings = parsed.get("warnings") if isinstance(parsed.get("warnings"), list) else []
        return str(parsed.get("status", "ok")), parsed.get("data"), [str(w) for w in warnings]
    return "ok", parsed, []


def save_native_report(fmt: str, raw_response: str, out_dir: Path = REPORTS_DIR) -> Path | None:
    """Decode and save one generate_report response (md text or base64 binary) into out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    status, data, warnings = unwrap_envelope(raw_response)
    for w in warnings:
        print(f"[warn] generate_report({fmt}): {w}", file=sys.stderr)
    if status == "error" or data is None:
        print(f"[warn] generate_report({fmt}) returned error/empty: {str(data)[:200]}", file=sys.stderr)
        return None

    target = out_dir / f"secagents-report.{fmt}"
    if fmt == "md":
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            target.write_text(data["text"], encoding="utf-8")
        elif isinstance(data, str):
            target.write_text(data, encoding="utf-8")
        else:
            target.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        return target

    if isinstance(data, dict) and isinstance(data.get("content_base64"), str):
        raw_bytes = base64.b64decode(data["content_base64"])
        target.write_bytes(raw_bytes)
        return target

    if fmt == "json":
        text = data if isinstance(data, str) else json.dumps(data, indent=2, default=str)
        target.write_text(text, encoding="utf-8")
        return target

    print(f"[warn] generate_report({fmt}) did not contain content_base64", file=sys.stderr)
    return None


def _stringify(val: Any) -> str:
    if isinstance(val, str):
        return val
    return json.dumps(val, indent=2, default=str)


def _walk_structured(
    obj: Any,
    seen_findings: set[str],
    top_findings: list[dict[str, str]],
    counts: dict[str, int],
    risks: list[str],
    owasp_scores: list[float],
    compliance_gaps: list[str],
    containment_actions: list[str],
) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            lk = key.lower()
            if lk in {"overall_risk", "risk_rating", "risk_level", "overall_severity"} and isinstance(value, str):
                norm = value.strip().upper()
                for label in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", "NONE"):
                    if label in norm:
                        risks.append(label)
                        break
            elif lk == "overall_score" and isinstance(value, (int, float)) and not isinstance(value, bool):
                owasp_scores.append(float(value))
            elif lk in {"critical_count", "critical", "num_critical"} and isinstance(value, int) and not isinstance(value, bool):
                counts["CRITICAL"] = max(counts["CRITICAL"], value)
            elif lk in {"high_count", "high", "num_high"} and isinstance(value, int) and not isinstance(value, bool):
                counts["HIGH"] = max(counts["HIGH"], value)
            elif lk in {"medium_count", "medium", "num_medium"} and isinstance(value, int) and not isinstance(value, bool):
                counts["MEDIUM"] = max(counts["MEDIUM"], value)
            elif lk in {"low_count", "low", "num_low"} and isinstance(value, int) and not isinstance(value, bool):
                counts["LOW"] = max(counts["LOW"], value)
            elif lk in {"severity_counts", "by_severity", "counts_by_severity"} and isinstance(value, dict):
                for sk, sv in value.items():
                    if isinstance(sv, int) and not isinstance(sv, bool):
                        skey = sk.strip().upper()
                        if skey in counts:
                            counts[skey] = max(counts[skey], sv)
            elif lk == "severity" and isinstance(value, str):
                sval = value.strip().upper()
                if sval in counts:
                    title = str(
                        obj.get("title")
                        or obj.get("name")
                        or obj.get("rule")
                        or obj.get("check")
                        or obj.get("cve")
                        or obj.get("cve_id")
                        or obj.get("description")
                        or obj.get("summary")
                        or ""
                    ).strip()
                    finding_id = str(
                        obj.get("id")
                        or obj.get("finding_id")
                        or obj.get("cve")
                        or obj.get("cve_id")
                        or title
                        or json.dumps(obj, sort_keys=True, default=str)
                    )
                    dedup_key = f"{sval}::{finding_id}"
                    if dedup_key not in seen_findings:
                        seen_findings.add(dedup_key)
                        if title:
                            top_findings.append(
                                {
                                    "id": str(obj.get("id") or obj.get("cve") or obj.get("cve_id") or "")[:40],
                                    "severity": sval,
                                    "title": title[:160],
                                }
                            )
            elif lk in {"failed_checks", "gaps"} and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and item.get("title"):
                        text = str(item["title"]).strip()
                        if text and text not in compliance_gaps:
                            compliance_gaps.append(text[:140])
            elif lk == "actions" and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and item.get("action"):
                        text = str(item["action"]).strip()
                        if text and text not in containment_actions:
                            containment_actions.append(text[:140])

        for value in obj.values():
            if isinstance(value, (dict, list)):
                _walk_structured(
                    value, seen_findings, top_findings, counts, risks, owasp_scores, compliance_gaps, containment_actions
                )
    elif isinstance(obj, list):
        for item in obj:
            _walk_structured(
                item, seen_findings, top_findings, counts, risks, owasp_scores, compliance_gaps, containment_actions
            )


def _extract_text_metrics(text: str, counts: dict[str, int], risks: list[str]) -> None:
    risk_match = re.search(
        r"(?:overall[\s_-]*risk|risk[\s_-]*(?:rating|level))\s*[:=|*\-]+\s*\*{0,2}(CRITICAL|HIGH|MEDIUM|LOW|INFO|NONE)\b",
        text,
        re.IGNORECASE,
    )
    if risk_match:
        risks.append(risk_match.group(1).upper())

    for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        for pattern in (
            rf"\b{sev}\b\s*(?:findings?|issues?|vulnerabilities|cves?)?\s*[:=|*\-]+\s*\**(\d+)\b",
            rf"\**(\d+)\**\s+{sev}\b",
        ):
            for match in re.finditer(pattern, text, re.IGNORECASE):
                counts[sev] = max(counts[sev], int(match.group(1)))


def extract_cves(payloads: list[str], limit: int = MAX_KEV_LOOKUPS) -> list[str]:
    """Return up to `limit` unique CVE IDs discovered across assessment outputs."""
    found: list[str] = []
    seen: set[str] = set()
    for text in payloads:
        for match in CVE_RE.finditer(text or ""):
            cid = match.group(0).upper()
            if cid not in seen:
                seen.add(cid)
                found.append(cid)
                if len(found) >= limit:
                    return found
    return found


def evaluate_findings(payloads: list[str]) -> dict[str, Any]:
    """Derive normalized risk, counts, top findings, OWASP score, gaps, and gate status."""
    seen_findings: set[str] = set()
    top_findings: list[dict[str, str]] = []
    counts: dict[str, int] = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    risks: list[str] = []
    owasp_scores: list[float] = []
    compliance_gaps: list[str] = []
    containment_actions: list[str] = []

    for raw in payloads:
        if not raw:
            continue
        status, data, _ = unwrap_envelope(raw)
        if status == "error":
            continue
        if isinstance(data, (dict, list)):
            _walk_structured(
                data, seen_findings, top_findings, counts, risks, owasp_scores, compliance_gaps, containment_actions
            )
        else:
            _extract_text_metrics(str(data), counts, risks)

    for sev in counts:
        seen_for_sev = sum(1 for item in seen_findings if item.startswith(f"{sev}::"))
        counts[sev] = max(counts[sev], seen_for_sev)

    top_findings.sort(key=lambda f: SEVERITY_RANK.get(f["severity"], 0), reverse=True)
    total_findings = sum(counts.values())

    if risks:
        overall_risk = max(risks, key=lambda r: SEVERITY_RANK.get(r, 0))
    elif counts["CRITICAL"] > 0:
        overall_risk = "CRITICAL"
    elif counts["HIGH"] > 0:
        overall_risk = "HIGH"
    elif counts["MEDIUM"] > 0:
        overall_risk = "MEDIUM"
    elif counts["LOW"] > 0:
        overall_risk = "LOW"
    else:
        overall_risk = "UNKNOWN"

    has_blocking = (
        counts["CRITICAL"] > 0
        or counts["HIGH"] > 0
        or overall_risk in {"CRITICAL", "HIGH"}
    )
    has_any = total_findings > 0 or has_blocking

    return {
        "overall_risk": overall_risk,
        "critical_count": counts["CRITICAL"],
        "high_count": counts["HIGH"],
        "medium_count": counts["MEDIUM"],
        "low_count": counts["LOW"],
        "total_findings": total_findings,
        "owasp_score": owasp_scores[0] if owasp_scores else None,
        "has_blocking_findings": has_blocking,
        "has_any_findings": has_any,
        "top_findings": top_findings[:15],
        "compliance_gaps": compliance_gaps[:12],
        "containment_actions": containment_actions[:12],
    }


def _add_slide_bullets(slide: Any, title: str, bullets: list[str], subtitle: str = "") -> None:
    from pptx.util import Inches, Pt

    title_shape = slide.shapes.title
    if title_shape is not None:
        title_shape.text = title
        for p in title_shape.text_frame.paragraphs:
            for run in p.runs:
                run.font.size = Pt(28)
                run.font.bold = True

    top_in = 1.45
    if subtitle:
        sub_box = slide.shapes.add_textbox(Inches(0.7), Inches(1.2), Inches(11.8), Inches(0.5))
        sub_tf = sub_box.text_frame
        sub_tf.word_wrap = True
        sub_p = sub_tf.paragraphs[0]
        sub_p.text = subtitle
        sub_p.font.size = Pt(14)
        top_in = 1.8

    body_box = slide.shapes.add_textbox(Inches(0.7), Inches(top_in), Inches(11.8), Inches(5.0))
    tf = body_box.text_frame
    tf.word_wrap = True
    items = bullets or ["No items reported for this section."]
    for idx, line in enumerate(items[:12]):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = f"• {line[:220]}"
        p.font.size = Pt(15)
        p.space_after = Pt(8)


def build_pptx_report(summary: dict[str, Any], sections: dict[str, str], out_path: Path) -> Path | None:
    """Build a 5-slide executive PPTX presentation from the assessment summary and MCP sections."""
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Inches, Pt
    except ImportError:
        print("[warn] python-pptx is not installed; skipping PPTX generation.", file=sys.stderr)
        return None

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[5]  # Title Only

    risk = summary.get("overall_risk", "UNKNOWN")
    risk_color = {
        "CRITICAL": RGBColor(192, 0, 0),
        "HIGH": RGBColor(217, 95, 2),
        "MEDIUM": RGBColor(191, 144, 0),
        "LOW": RGBColor(34, 139, 34),
    }.get(risk, RGBColor(80, 90, 110))

    # Slide 1: Cover
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "SecAgents Security Assessment"
    s1.placeholders[1].text = (
        f"Repository: {summary.get('repository', 'n/a')}\n"
        f"Overall Risk: {risk}\n"
        f"Critical: {summary.get('critical_count', 0)}  |  High: {summary.get('high_count', 0)}  "
        f"|  Medium: {summary.get('medium_count', 0)}  |  Low: {summary.get('low_count', 0)}\n"
        f"Commit: {str(summary.get('commit_sha', ''))[:12]}"
    )
    badge = s1.shapes.add_textbox(Inches(4.7), Inches(5.8), Inches(4.0), Inches(0.8))
    badge.fill.solid()
    badge.fill.fore_color.rgb = risk_color
    bp = badge.text_frame.paragraphs[0]
    bp.text = f"RISK RATING: {risk}"
    bp.font.size = Pt(18)
    bp.font.bold = True
    bp.font.color.rgb = RGBColor(255, 255, 255)

    # Slide 2: Executive Summary
    exec_bullets = [
        f"Overall Risk Rating: {risk}",
        f"Total Findings: {summary.get('total_findings', 0)} "
        f"(Critical: {summary.get('critical_count', 0)}, High: {summary.get('high_count', 0)}, "
        f"Medium: {summary.get('medium_count', 0)}, Low: {summary.get('low_count', 0)})",
        f"OWASP AI Posture Score: {summary.get('owasp_score') if summary.get('owasp_score') is not None else 'n/a'}",
        f"Discovered CVEs: {', '.join(summary.get('cves', [])[:8]) or 'None'}",
        f"CISA KEV (Actively Exploited): {', '.join(summary.get('kev_hits', [])) or 'None detected'}",
        f"Generated Reports: {', '.join(f.upper() for f in summary.get('generated_files', [])) or 'n/a'}",
    ]
    _add_slide_bullets(prs.slides.add_slide(blank), "Executive Summary", exec_bullets)

    # Slide 3: Top Findings
    finding_bullets = [
        f"[{f['severity']}] {f['id'] + ' — ' if f.get('id') else ''}{f['title']}"
        for f in summary.get("top_findings", [])[:10]
    ]
    _add_slide_bullets(prs.slides.add_slide(blank), "Top Security Findings", finding_bullets)

    # Slide 4: Correlation & Critic Review
    corr_bullets: list[str] = []
    for label, key in (("Correlation", "correlation"), ("Critic Review", "critic")):
        _, data, _ = unwrap_envelope(sections.get(key, ""))
        if data:
            preview = _stringify(data).replace("\n", " ")[:300]
            corr_bullets.append(f"{label}: {preview}")
    _add_slide_bullets(prs.slides.add_slide(blank), "Cross-Signal Correlation & Critic Review", corr_bullets)

    # Slide 5: Compliance Gaps & Containment Proposals
    action_bullets = [f"Compliance gap: {g}" for g in summary.get("compliance_gaps", [])[:5]]
    action_bullets += [f"Proposed containment: {a}" for a in summary.get("containment_actions", [])[:6]]
    _add_slide_bullets(
        prs.slides.add_slide(blank),
        "Compliance Gaps & Proposed Containment",
        action_bullets,
        subtitle="Containment actions are proposals only — executed manually after human review.",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path


def write_github_outputs(summary: dict[str, Any], output_path: str | None = None) -> None:
    """Write assessment metrics to GITHUB_OUTPUT when running in GitHub Actions."""
    path = os.environ.get("GITHUB_OUTPUT", "") if output_path is None else output_path
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"overall_risk={summary['overall_risk']}\n")
        handle.write(f"critical_count={summary['critical_count']}\n")
        handle.write(f"high_count={summary['high_count']}\n")
        handle.write(f"medium_count={summary['medium_count']}\n")
        handle.write(f"low_count={summary['low_count']}\n")
        handle.write(f"total_findings={summary['total_findings']}\n")
        handle.write(f"has_blocking_findings={'true' if summary['has_blocking_findings'] else 'false'}\n")
        handle.write(f"has_any_findings={'true' if summary['has_any_findings'] else 'false'}\n")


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
        return json.dumps({"tool": tool_name, "status": "error", "data": str(exc), "warnings": []})


def render_markdown_report(
    repo_url: str,
    summary: dict[str, Any],
    sections: dict[str, str],
    native_md_text: str,
) -> str:
    gate_badge = (
        "HUMAN APPROVAL REQUIRED (CRITICAL/HIGH detected)"
        if summary["has_blocking_findings"]
        else "PASS (No CRITICAL/HIGH findings)"
    )
    report_files = ", ".join(f"`secagents-report.{ext}`" for ext in summary.get("generated_files", [])) or "none"
    parts = [
        "# SecAgents Security Assessment Report",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Repository | {repo_url or 'n/a'} |",
        f"| Overall Risk | `{summary['overall_risk']}` |",
        f"| CRITICAL / HIGH / MEDIUM / LOW | `{summary['critical_count']}` / `{summary['high_count']}` / `{summary['medium_count']}` / `{summary['low_count']}` |",
        f"| OWASP AI Score | `{summary['owasp_score'] if summary['owasp_score'] is not None else 'n/a'}` |",
        f"| CISA KEV Hits | `{', '.join(summary.get('kev_hits', [])) or 'None'}` |",
        f"| Gate Status | {gate_badge} |",
        f"| Generated Artifacts | {report_files} |",
        "",
    ]

    if native_md_text.strip():
        parts.extend(["## Full Report (SecAgents)", "", native_md_text.strip(), ""])

    for title, key in (
        ("Executive Summary", "summary"),
        ("Cross-Signal Correlation", "correlation"),
        ("Critic Review (Confidence & Verification)", "critic"),
        ("Compliance Posture", "compliance"),
        ("Incident Response Playbook", "incident_steps"),
        ("Proposed Containment Actions", "containment"),
    ):
        if key == "summary" and native_md_text.strip():
            continue
        status, data, _ = unwrap_envelope(sections.get(key, ""))
        if status == "error" or not data:
            continue
        body = _stringify(data).strip()
        if body:
            parts.extend([f"## {title}", "", "```json" if isinstance(data, (dict, list)) else "", body, "```" if isinstance(data, (dict, list)) else "", ""])

    return "\n".join(line for line in parts if line is not None).strip() + "\n"


async def _run_session(
    mcp_url: str,
    headers: dict[str, str],
    repo_url: str,
    is_private: bool,
    demo_mode: bool,
    reports_dir: Path = REPORTS_DIR,
) -> tuple[dict[str, str], dict[str, Any]]:
    from mcp import ClientSession

    reports_dir.mkdir(parents=True, exist_ok=True)
    client_cm = _get_streamable_http_client()
    try:
        ctx = client_cm(mcp_url, headers=headers, timeout=60, sse_read_timeout=360)
    except TypeError:
        ctx = client_cm(mcp_url, headers=headers)

    sections: dict[str, str] = {}
    generated_files: list[str] = []
    kev_hits: list[str] = []
    native_md_text = ""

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
            print(f"[info] Connected to MCP server. Tools available: {len(available)} -> {sorted(available)}")

            if "run_assessment" not in available:
                raise RuntimeError(f"Tool 'run_assessment' not found. Available tools: {sorted(available)}")

            run_args = build_assessment_args(
                tool_schemas.get("run_assessment"),
                repo_url=repo_url,
                is_private=is_private,
                demo_mode=demo_mode,
            )
            print(f"[info] Calling run_assessment with argument keys: {sorted(run_args.keys())}")
            sections["run"] = extract_text(await session.call_tool("run_assessment", run_args))

            # Follow-up tools within the same session
            sections["summary"] = await _safe_call(session, "get_assessment_summary", {}, available)
            sections["correlation"] = await _safe_call(session, "get_correlation", {}, available)
            sections["critic"] = await _safe_call(session, "get_critic_review", {}, available)
            sections["compliance"] = await _safe_call(session, "get_compliance", {}, available)
            sections["incident_steps"] = await _safe_call(session, "get_incident_steps", {"limit": 50}, available)
            sections["containment"] = await _safe_call(session, "get_containment_actions", {}, available)

            # Query get_findings across available sections
            findings_chunks: list[str] = []
            if "get_findings" in available:
                for sec in discover_finding_sections(tool_schemas.get("get_findings")):
                    resp = await _safe_call(session, "get_findings", {"section": sec, "limit": 50}, available)
                    st_val, data_val, _ = unwrap_envelope(resp)
                    if st_val != "error" and data_val:
                        findings_chunks.append(resp)
            sections["findings"] = "\n".join(findings_chunks)

            # Check discovered CVEs against CISA KEV list
            discovered_cves = extract_cves([sections["run"], sections["summary"], sections["findings"], sections["correlation"]])
            if "check_known_exploited" in available and discovered_cves:
                for cve in discovered_cves:
                    kev_resp = await _safe_call(session, "check_known_exploited", {"id": cve}, available)
                    _, kev_data, _ = unwrap_envelope(kev_resp)
                    if isinstance(kev_data, dict):
                        if kev_data.get("known_exploited") or kev_data.get("in_kev") or kev_data.get("exploited"):
                            kev_hits.append(cve)
                    elif isinstance(kev_data, str) and re.search(r"\b(yes|true|listed|actively exploited|on cisa)\b", kev_data, re.I):
                        if "not on" not in kev_data.lower() and "not listed" not in kev_data.lower():
                            kev_hits.append(cve)

            # Generate all 5 native SecAgents report formats: md, json, docx, xlsx, pdf
            if "generate_report" in available:
                for fmt in NATIVE_REPORT_FORMATS:
                    rep_args = build_report_args(tool_schemas.get("generate_report"), fmt)
                    print(f"[info] Calling generate_report({rep_args})...")
                    rep_resp = await _safe_call(session, "generate_report", rep_args, available)
                    saved = save_native_report(fmt, rep_resp, out_dir=reports_dir)
                    if saved is not None:
                        generated_files.append(fmt)
                        if fmt == "md":
                            native_md_text = saved.read_text(encoding="utf-8", errors="ignore")
                        elif fmt == "json":
                            sections["json_report"] = saved.read_text(encoding="utf-8", errors="ignore")

    eval_inputs = [
        sections.get("summary", ""),
        sections.get("json_report", ""),
        sections.get("run", ""),
        sections.get("compliance", ""),
        sections.get("containment", ""),
        *findings_chunks,
    ]
    summary = evaluate_findings(eval_inputs)
    summary["repository"] = os.environ.get("GITHUB_REPOSITORY") or repo_url
    summary["commit_sha"] = os.environ.get("GITHUB_SHA", "")
    summary["cves"] = discovered_cves
    summary["kev_hits"] = kev_hits
    summary["generated_files"] = list(generated_files)

    # Generate executive PPTX deck
    pptx_path = build_pptx_report(summary, sections, reports_dir / "secagents-report.pptx")
    if pptx_path is not None:
        generated_files.append("pptx")
        summary["generated_files"] = list(generated_files)

    # Write combined Markdown report (used for GitHub Job Summary + PR comment)
    combined_md = render_markdown_report(repo_url, summary, sections, native_md_text)
    (reports_dir / "secagents-report.md").write_text(combined_md, encoding="utf-8")
    if "md" not in generated_files:
        generated_files.insert(0, "md")
        summary["generated_files"] = list(generated_files)

    # Ensure summary JSON is always written for post-approval Jira & Slack steps
    (reports_dir / "secagents-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return sections, summary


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
    summary: dict[str, Any] | None = None

    for attempt in range(1, 4):
        try:
            print(f"[info] Connecting to SecAgents MCP ({mcp_url}) — attempt {attempt}/3...")
            _, summary = await _run_session(mcp_url, headers, repo_url, is_private, demo_mode)
            break
        except Exception as exc:
            last_err = exc
            print(f"[warn] Attempt {attempt} failed: {exc}", file=sys.stderr)
            if attempt < 3:
                wait_seconds = attempt * 15
                print(f"[info] Waiting {wait_seconds}s (allowing Render cold start) before retrying...")
                await asyncio.sleep(wait_seconds)

    if summary is None:
        raise RuntimeError(f"Failed to complete SecAgents assessment after 3 attempts: {last_err}")

    write_github_outputs(summary)
    print(
        f"[info] Assessment complete: risk={summary['overall_risk']} "
        f"C={summary['critical_count']} H={summary['high_count']} "
        f"M={summary['medium_count']} L={summary['low_count']} "
        f"blocking={summary['has_blocking_findings']} files={summary['generated_files']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_mcp_assessment()))
