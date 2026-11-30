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

log = logging.getLogger("claude")

# Empty folder used as cwd so no project CLAUDE.md is picked up
_CWD = os.path.join(tempfile.gettempdir(), "vigilante-claude-cwd")


def _bloque_imagen(ruta):
    with open(ruta, "rb") as f:
        datos = base64.b64encode(f.read()).decode("ascii")
    tipo = "image/png" if ruta.lower().endswith(".png") else "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": tipo, "data": datos}}


def consultar(modelo, sistema, texto, imagenes, esquema, timeout=90, effort=""):
    """Run one claude -p call.

    imagenes: list of (etiqueta, ruta). Each image is preceded by a text label.
    Returns (dict_or_None, info). info has modelo, segundos, tokens, error.
    """
    os.makedirs(_CWD, exist_ok=True)
    contenido = []
    for etiqueta, ruta in imagenes:
        contenido.append({"type": "text", "text": etiqueta})
        contenido.append(_bloque_imagen(ruta))
    contenido.append({"type": "text", "text": texto})
    mensaje = {"type": "user", "message": {"role": "user", "content": contenido}}

    cmd = [
        "claude", "-p",
        "--model", modelo,
        "--input-format", "stream-json",
        "--output-format", "stream-json", "--verbose",
        "--tools", "",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--setting-sources", "",
        "--system-prompt", sistema,
        "--json-schema", json.dumps(esquema),
    ]
    if effort:
        cmd = cmd + ["--effort", effort]
    info = {"modelo": modelo, "segundos": 0.0, "tokens_in": 0, "tokens_out": 0, "error": None}
    t0 = time.time()
    try:
        r = subprocess.run(cmd, input=json.dumps(mensaje) + "\n", capture_output=True,
                           text=True, timeout=timeout, cwd=_CWD)
    except subprocess.TimeoutExpired:
        info["error"] = "timeout"
        info["segundos"] = round(time.time() - t0, 1)
        return None, info
    except OSError as e:
        info["error"] = "no se pudo ejecutar claude: " + str(e)
        return None, info
    info["segundos"] = round(time.time() - t0, 1)

    # The last line with type "result" has the answer
    final = None
    for linea in r.stdout.splitlines():
        try:
            d = json.loads(linea)
        except json.JSONDecodeError:
            d = None
        if d is not None and d.get("type") == "result":
            final = d

    if final is None:
        info["error"] = "sin resultado (exit %s): %s" % (r.returncode, r.stderr.strip()[:300])
        return None, info
    if final.get("is_error"):
        info["error"] = str(final.get("result", "error"))[:300]
        return None, info

    for uso in final.get("modelUsage", {}).values():
        info["tokens_in"] = info["tokens_in"] + uso.get("inputTokens", 0) \
            + uso.get("cacheReadInputTokens", 0) + uso.get("cacheCreationInputTokens", 0)
        info["tokens_out"] = info["tokens_out"] + uso.get("outputTokens", 0)

    salida = final.get("structured_output")
    if salida is None:
        # Fallback: try to parse the text result as JSON
        try:
            salida = json.loads(final.get("result", ""))
        except (json.JSONDecodeError, TypeError):
            info["error"] = "respuesta no es JSON"
            return None, info
    return salida, info
