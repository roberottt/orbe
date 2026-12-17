"""orbe-cc: el agente usando tu suscripción de Claude Code (sin API key).

Lanza el Claude Code oficial (`claude -p`) con el servidor MCP de orbe-api conectado, y
muestra en directo lo que hace. Las peticiones de seguimiento continúan la misma sesión.

Uso:
    orbe-cc "abre Notas y crea una nota con: pan, leche, huevos"
    orbe-cc --voice            # hablas; Whisper local transcribe
    orbe-cc --model sonnet     # cualquier alias que acepte `claude --model`
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

DIM, BOLD, CYAN, RED, RESET = "\033[2m", "\033[1m", "\033[36m", "\033[31m", "\033[0m"

APPEND_PROMPT = """\
You are acting as orbe-api, operating the user's Mac through the `orbe` MCP tools while
they watch. Use only those tools for the task. Be quick: prefer ui_elements + ui_press over
screenshots, and batch steps in one `act` call. Reply briefly in the user's language."""


def mcp_config(confirm: str, width: int) -> str:
    cfg = {"mcpServers": {"orbe": {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "orbe.mcp_server"],
        "env": {"ORBE_CONFIRM": confirm, "ORBE_WIDTH": str(width)},
    }}}
    fd, path = tempfile.mkstemp(prefix="orbe-mcp-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)
    return path


def short(value, limit: int = 120) -> str:
    s = json.dumps(value, ensure_ascii=False)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def run(task: str, args, config_path: str, session_id: str | None) -> str | None:
    cmd = [args.claude, "-p", task,
           "--output-format", "stream-json", "--verbose",
           "--mcp-config", config_path, "--strict-mcp-config",
           "--allowedTools", "mcp__orbe",
           "--append-system-prompt", APPEND_PROMPT]
    if args.model:
        cmd += ["--model", args.model]
    if session_id:
        cmd += ["--resume", session_id]

    env = dict(os.environ)
    # Con ANTHROPIC_API_KEY puesta, Claude Code cobraría por API. La quitamos para usar tu plan.
    env.pop("ANTHROPIC_API_KEY", None)
    # Carga las herramientas de Orbe desde el principio (sin un turno extra de búsqueda).
    env.setdefault("ENABLE_TOOL_SEARCH", "false")

    started = time.monotonic()
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, env=env)
    new_session = session_id
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "system" and ev.get("subtype") == "init":
                new_session = ev.get("session_id", new_session)
                tools = [t for t in ev.get("tools", []) if t.startswith("mcp__orbe")]
                if not tools:
                    print(f"{RED}Claude Code no ha cargado el servidor de Orbe.{RESET}")
            elif kind == "assistant":
                for block in ev.get("message", {}).get("content", []):
                    if block.get("type") == "text" and block.get("text", "").strip():
                        print(block["text"].strip())
                    elif block.get("type") == "tool_use":
                        name = block.get("name", "").removeprefix("mcp__orbe__")
                        print(f"{CYAN}→ {name}{RESET} {DIM}{short(block.get('input', {}))}{RESET}")
            elif kind == "user":
                for block in ev.get("message", {}).get("content", []):
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                        content = block.get("content")
                        text = content if isinstance(content, str) else short(content, 200)
                        print(f"{RED}  Error: {text}{RESET}")
            elif kind == "result":
                new_session = ev.get("session_id", new_session)
                turns = ev.get("num_turns", "?")
                if ev.get("is_error"):
                    print(f"{RED}{ev.get('result') or ev.get('subtype')}{RESET}")
                print(f"{BOLD}Hecho en {time.monotonic() - started:.1f} s, {turns} turnos{RESET}")
                if args.speak and ev.get("result"):
                    subprocess.Popen(["say", str(ev["result"])[:600]])
    except KeyboardInterrupt:
        proc.terminate()
        print(f"\n{RED}Parado (Ctrl+C).{RESET}")
    proc.wait()
    return new_session


def main() -> None:
    p = argparse.ArgumentParser(prog="orbe-cc", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("task", nargs="?")
    p.add_argument("--model", help="p. ej. opus, sonnet (por defecto, el de tu Claude Code)")
    p.add_argument("--confirm", choices=["auto", "keyboard", "all"], default="auto")
    p.add_argument("--voice", action="store_true", help="Habla en vez de escribir (Whisper local).")
    p.add_argument("--speak", action="store_true", help="Lee las respuestas en voz alta.")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--claude", default=shutil.which("claude") or "claude", help="Ruta al CLI de Claude Code")
    args = p.parse_args()

    if sys.platform != "darwin":
        sys.exit("orbe-cc solo funciona en macOS.")
    voice = None
    if args.voice:
        from .voice import Voice
        voice = Voice()

    config_path = mcp_config(args.confirm, args.width)
    print(f"{BOLD}orbe-cc{RESET} · con tu suscripción de Claude Code\n"
          f"{DIM}Para parar: ratón a la esquina superior izquierda o Ctrl+C. 'salir' para terminar.{RESET}")
    session: str | None = None
    task = args.task
    try:
        while True:
            if not task:
                try:
                    task = voice.listen() if voice else input(f"\n{BOLD}tú ›{RESET} ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return
                if voice:
                    print(f"{BOLD}tú ›{RESET} {task}")
            if not task or task.lower() in {"salir", "exit", "quit"}:
                return
            session = run(task, args, config_path, session)
            task = None
    finally:
        os.unlink(config_path)


if __name__ == "__main__":
    main()
