"""Thin wrapper around `claude -p` (uses the user's Claude subscription, no API key).

How a call works:
  - images go base64-encoded inside one stream-json user message on stdin;
  - --tools "" : Claude can only look and answer, it cannot run anything;
  - --system-prompt + --setting-sources "" + --strict-mcp-config: no Claude Code
    system prompt, no CLAUDE.md, no MCP -> ~1k tokens instead of ~9.5k per call;
  - --json-schema : the answer comes validated in "structured_output".
"""

import base64
import json
import logging
import os
import subprocess
import tempfile
import time

from .i18n import tr

log = logging.getLogger("claude")

# Empty folder used as cwd so no project CLAUDE.md is picked up
_CWD = os.path.join(tempfile.gettempdir(), "vigilante-claude-cwd")


def _image_block(path):
    with open(path, "rb") as f:
        data = base64.b64encode(f.read()).decode("ascii")
    media_type = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


def ask(model, system, text, images, schema, timeout=90, effort=""):
    """Run one claude -p call.

    images: list of (label, path). Each image is preceded by a text label.
    Returns (dict_or_None, info). info has modelo, segundos, tokens, error (persisted keys).
    """
    os.makedirs(_CWD, exist_ok=True)
    content = []
    for label, path in images:
        content.append({"type": "text", "text": label})
        content.append(_image_block(path))
    content.append({"type": "text", "text": text})
    message = {"type": "user", "message": {"role": "user", "content": content}}

    cmd = [
        "claude", "-p",
        "--model", model,
        "--input-format", "stream-json",
        "--output-format", "stream-json", "--verbose",
        "--tools", "",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--setting-sources", "",
        "--system-prompt", system,
        "--json-schema", json.dumps(schema),
    ]
    if effort:
        cmd = cmd + ["--effort", effort]
    info = {"modelo": model, "segundos": 0.0, "tokens_in": 0, "tokens_out": 0, "error": None}
    t0 = time.time()
    try:
        r = subprocess.run(cmd, input=json.dumps(message) + "\n", capture_output=True,
                           text=True, timeout=timeout, cwd=_CWD)
    except subprocess.TimeoutExpired:
        info["error"] = "timeout"
        info["segundos"] = round(time.time() - t0, 1)
        return None, info
    except OSError as e:
        info["error"] = tr("no se pudo ejecutar claude: ", "could not run claude: ") + str(e)
        return None, info
    info["segundos"] = round(time.time() - t0, 1)

    # The last line with type "result" has the answer
    final = None
    for line in r.stdout.splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            d = None
        if d is not None and d.get("type") == "result":
            final = d

    if final is None:
        info["error"] = tr("sin resultado (exit %s): %s", "no result (exit %s): %s") % (r.returncode, r.stderr.strip()[:300])
        return None, info
    if final.get("is_error"):
        info["error"] = str(final.get("result", "error"))[:300]
        return None, info

    for usage in final.get("modelUsage", {}).values():
        info["tokens_in"] = info["tokens_in"] + usage.get("inputTokens", 0) \
            + usage.get("cacheReadInputTokens", 0) + usage.get("cacheCreationInputTokens", 0)
        info["tokens_out"] = info["tokens_out"] + usage.get("outputTokens", 0)

    output = final.get("structured_output")
    if output is None:
        # Fallback: try to parse the text result as JSON
        try:
            output = json.loads(final.get("result", ""))
        except (json.JSONDecodeError, TypeError):
            info["error"] = tr("respuesta no es JSON", "answer is not JSON")
            return None, info
    return output, info
