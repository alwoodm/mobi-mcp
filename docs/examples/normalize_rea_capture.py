"""Convert REA CLI/MCP page captures into sanitized, independently saved snapshots."""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def unwrap(value):
    if isinstance(value, dict) and "ok" in value:
        if not value["ok"]:
            raise ValueError("REA CLI reported failure; inspect the private input file")
        value = value["data"]
    if isinstance(value, dict) and "structuredContent" in value:
        value = value["structuredContent"]
    if isinstance(value, dict) and "content" in value and "normalized_result" not in value:
        item = next((x for x in value["content"] if x.get("type") == "text"), None)
        if item is None:
            raise ValueError("No JSON text evidence in the MCP response")
        value = json.loads(item["text"])
    if not isinstance(value, dict) or "normalized_result" not in value:
        raise ValueError("Expected a complete REA evidence envelope")
    if not isinstance(value["normalized_result"].get("steps"), list):
        raise ValueError("Expected capture_browser_scenario evidence with steps")
    return value


def sanitize(html):
    html = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "<!-- script omitted -->", html, flags=re.I)

    def redact_input(match):
        tag = match[0]
        if re.search(r"\btype\s*=\s*['\"](?:hidden|password)['\"]", tag, re.I):
            tag = re.sub(r"\bvalue\s*=\s*(?:\"[^\"]*\"|'[^']*')", 'value="[REDACTED]"', tag, flags=re.I)
        return tag

    html = re.sub(r"<input\b[^>]*>", redact_input, html, flags=re.I)
    html = re.sub(r"\s(?:on[a-z]+|data-[\w-]*(?:token|csrf|secret)[\w-]*)\s*=\s*(?:\"[^\"]*\"|'[^']*')", "", html, flags=re.I)
    html = re.sub(r"<meta\b[^>]*(?:csrf|token)[^>]*>", "<!-- token meta omitted -->", html, flags=re.I)
    return html


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="REA JSON evidence or complete CLI/MCP envelope")
    parser.add_argument("--output", required=True, type=Path, help="A private per-run directory; creates pages below it")
    args = parser.parse_args()
    evidence = unwrap(json.loads(args.input.read_text()))
    result = evidence["normalized_result"]
    captures = []
    missing = []
    for step in result["steps"]:
        dom = step.get("artifacts", {}).get("dom", {})
        if dom.get("state") == "captured" and isinstance(dom.get("value", {}).get("text"), str):
            captures.append((step, dom["value"]))
        elif dom.get("state") not in (None, "not_requested"):
            missing.append({"step_id": step["step_id"], "state": dom.get("state")})
    if not captures:
        parser.error("No captured DOM snapshots; request capture.at_end or after_each_step with dom. Binary responses require the attachment workflow.")
    output = args.output.resolve()
    pages = output / "pages"
    pages.mkdir(parents=True, exist_ok=True, mode=0o700)
    output.chmod(0o700)
    pages.chmod(0o700)
    written = []
    run_key = hashlib.sha256(args.input.read_bytes()).hexdigest()[:16]
    for step, dom in captures:
        step_name = re.sub(r"[^A-Za-z0-9_-]", "_", step["step_id"])
        name = f"{run_key}-{step_name}.json"
        url = step.get("after_url", {}).get("url")
        if not url:
            parser.error("Captured step does not have an after_url")
        snapshot = {
            "evidence_id": evidence.get("evidence_id"), "provider": evidence.get("provider"),
            "step_id": step["step_id"], "status": step["status"], "error": step.get("error"), "url": url,
            "captured_dom_sha256": dom.get("sha256"), "normalized_at": datetime.now(timezone.utc).isoformat(),
            "sanitization": "Scripts, event handlers, known token attributes/meta and hidden/password values omitted; personal page data retained.",
            "html": sanitize(dom["text"]),
        }
        path = pages / name
        if path.exists():
            prior = json.loads(path.read_text())
            for key in ("html", "url", "captured_dom_sha256", "evidence_id", "status"):
                if prior.get(key) != snapshot.get(key):
                    parser.error("Existing snapshot differs; select a new output directory")
        else:
            with path.open("x") as handle:
                path.chmod(0o600)
                handle.write(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
        written.append("pages/" + name)
    metadata = {
        "evidence_id": evidence.get("evidence_id"), "source_capture_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "snapshots": written, "missing_dom": missing, "capture_completeness": result.get("completeness"),
        "limitations": evidence.get("limitations", []), "failed_steps": [s["step_id"] for s in result["steps"] if s["status"] != "completed"],
    }
    metadata_path = output / f"capture-{run_key}.json"
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    metadata_path.chmod(0o600)
    print(json.dumps({"snapshots": len(written), "missing_dom": len(missing), "failed_steps": len(metadata["failed_steps"]), "output": str(output)}))


if __name__ == "__main__":
    main()
