#!/usr/bin/env python3
"""
agent-arena — run Claude Code and Codex on the SAME task in parallel, each in
its own isolated git worktree, then compare the diffs they produce.

Auth model (the "free money" path):
  * Claude Code: drives the `claude -p` CLI binary, which uses your Max
    SUBSCRIPTION login. We strip ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN from
    the env so billing can't silently fall back to per-token API charges
    (an API key, if present, always wins over the subscription).
  * Codex: drives `codex exec`, which uses your ChatGPT subscription login.

We deliberately do NOT use the Claude Agent SDK: Anthropic's ToS restricts
subscription OAuth to the Claude Code CLI, so the SDK path would force API-key
(per-token) billing and defeat the purpose.

Usage:
    python3 arena.py "Add a --json flag to bin/ot quote"
    python3 arena.py --repo ~/OpenTrading-public --agents claude,codex "..."
    python3 arena.py --check          # preflight: are the CLIs installed + safe env?

Output lands in ~/agent-arena/runs/<runid>/ :
    claude/  codex/      the worktrees (kept so you can inspect / accept a winner)
    *.stdout *.diff      raw agent output and the change each one made
    report.md            side-by-side summary
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ARENA_DIR = Path(__file__).resolve().parent
RUNS_DIR = ARENA_DIR / "runs"
SKILLS_DIR = ARENA_DIR / "skills"
DEFAULT_REPO = Path.home() / "OpenTrading-public"


# --------------------------------------------------------------------------- #
# Agent definitions                                                           #
# --------------------------------------------------------------------------- #
def claude_command(task: str) -> list[str]:
    return [
        "claude", "-p", task,
        "--permission-mode", "acceptEdits",
        "--output-format", "json",
    ]


def claude_env() -> dict:
    env = os.environ.copy()
    # Force SUBSCRIPTION billing. If ANTHROPIC_API_KEY is set it ALWAYS wins and
    # bills per-token, even when you're logged in to a Max plan. Strip it.
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    return env


def codex_command(task: str) -> list[str]:
    # workspace-write + approval=never => edits files autonomously, no prompts.
    return [
        "codex", "exec",
        "--sandbox", "workspace-write",
        "-a", "never",
        "--json", task,
    ]


AGENTS = {
    "claude": {"bin": "claude", "cmd": claude_command, "env": claude_env},
    "codex":  {"bin": "codex",  "cmd": codex_command,  "env": lambda: os.environ.copy()},
}


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #
def git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def final_message(agent: str, stdout: str) -> str:
    """Best-effort extraction of the agent's final human-readable message."""
    stdout = stdout.strip()
    if not stdout:
        return ""
    if agent == "claude":
        try:
            return str(json.loads(stdout).get("result", "")).strip()
        except json.JSONDecodeError:
            return stdout.splitlines()[-1]
    # codex emits newline-delimited JSON events; take the last one carrying text.
    last = ""
    for line in stdout.splitlines():
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            last = line
            continue
        for key in ("message", "text", "content", "result"):
            if isinstance(evt.get(key), str) and evt[key].strip():
                last = evt[key].strip()
    return last


def diff_stats(worktree: Path) -> tuple[int, int, int]:
    """Stage everything and return (files_changed, insertions, deletions)."""
    git(worktree, "add", "-A")
    numstat = git(worktree, "diff", "--cached", "--numstat", check=False)
    files = ins = dels = 0
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            files += 1
            ins += int(parts[0]) if parts[0].isdigit() else 0
            dels += int(parts[1]) if parts[1].isdigit() else 0
    return files, ins, dels


def build_prompt(task: str, skill_names: list[str]) -> tuple[str, list[str]]:
    """Prepend the chosen repo-local SOP skills to the task. Returns (prompt, used)."""
    blocks, used = [], []
    for name in skill_names:
        path = SKILLS_DIR / (name if name.endswith(".md") else f"{name}.md")
        if path.exists():
            blocks.append(path.read_text().strip())
            used.append(path.stem)
    if not blocks:
        return task, []
    sop = "\n\n---\n\n".join(blocks)
    prompt = ("Follow these working agreements while doing the task below.\n\n"
              f"{sop}\n\n---\n\n# Task\n{task}")
    return prompt, used


# --------------------------------------------------------------------------- #
# Core run                                                                     #
# --------------------------------------------------------------------------- #
def run_agent(agent: str, task: str, repo: Path, base: str, run_dir: Path,
              timeout: int) -> dict:
    spec = AGENTS[agent]
    branch = f"arena/{agent}/{run_dir.name}"
    worktree = run_dir / agent

    git(repo, "worktree", "add", "-b", branch, str(worktree), base)

    started = _dt.datetime.now()
    try:
        proc = subprocess.run(
            spec["cmd"](task), cwd=str(worktree), env=spec["env"](),
            capture_output=True, text=True, timeout=timeout,
        )
        stdout, stderr, code, timed_out = proc.stdout, proc.stderr, proc.returncode, False
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout or ""
        stderr = (e.stderr or "") + f"\n[arena] TIMEOUT after {timeout}s"
        code, timed_out = 124, True
    duration = (_dt.datetime.now() - started).total_seconds()

    (run_dir / f"{agent}.stdout").write_text(stdout or "")
    (run_dir / f"{agent}.stderr").write_text(stderr or "")

    files, ins, dels = diff_stats(worktree)
    (run_dir / f"{agent}.diff").write_text(
        git(worktree, "diff", "--cached", check=False))

    return {
        "agent": agent, "branch": branch, "worktree": str(worktree),
        "code": code, "timed_out": timed_out, "duration": round(duration, 1),
        "files": files, "insertions": ins, "deletions": dels,
        "final_message": final_message(agent, stdout),
    }


def write_report(run_dir: Path, task: str, repo: Path, base: str,
                 results: list[dict], skills: list[str]) -> Path:
    lines = [
        f"# agent-arena run `{run_dir.name}`", "",
        f"- **Task:** {task}",
        f"- **Repo:** `{repo}`  @ base `{base[:12]}`",
        f"- **Skills injected:** {', '.join(skills) if skills else '(none)'}", "",
        "| Agent | Status | Time (s) | Files | +ins | -del | Branch |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        status = "✅ ok" if r["code"] == 0 else ("⏱ timeout" if r["timed_out"] else f"❌ exit {r['code']}")
        lines.append(f"| {r['agent']} | {status} | {r['duration']} | {r['files']} "
                     f"| {r['insertions']} | {r['deletions']} | `{r['branch']}` |")
    lines += ["", "## Final messages", ""]
    for r in results:
        lines += [f"### {r['agent']}", "", "> " + (r["final_message"] or "_(none)_").replace("\n", "\n> "), ""]
    lines += ["## Accept a winner", "",
              "```bash",
              f"# inspect:  git -C {repo} diff {base}..arena/<agent>/{run_dir.name}",
              f"# merge:    git -C {repo} merge --no-ff arena/<agent>/{run_dir.name}",
              "```", ""]
    path = run_dir / "report.md"
    path.write_text("\n".join(lines))
    return path


def preflight(repo: Path) -> int:
    ok = True
    for agent, spec in AGENTS.items():
        found = shutil.which(spec["bin"])
        print(f"  {spec['bin']:8} {'✅ ' + found if found else '❌ NOT FOUND on PATH'}")
        ok = ok and bool(found)
    if os.environ.get("ANTHROPIC_API_KEY"):
        print("  ⚠️  ANTHROPIC_API_KEY is set — arena strips it for the claude run "
              "so you stay on subscription billing.")
    if not (repo / ".git").exists():
        print(f"  ❌ {repo} is not a git repo (need a clean, committed base).")
        ok = False
    else:
        print(f"  ✅ repo {repo}")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Race Claude Code vs Codex on one task.")
    ap.add_argument("task", nargs="?", help="the coding task, phrased as a complete instruction")
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    ap.add_argument("--base", default=None, help="base ref (default: repo HEAD)")
    ap.add_argument("--agents", default="claude,codex")
    ap.add_argument("--skills", default="",
                    help="comma list of repo-local skills/ files to inject "
                         "(e.g. verify-before-done,minimal-diff)")
    ap.add_argument("--timeout", type=int, default=1800, help="per-agent seconds (default 1800)")
    ap.add_argument("--check", action="store_true", help="preflight only, run nothing")
    args = ap.parse_args()

    if args.check:
        return preflight(args.repo)

    if not args.task:
        ap.error("a task is required (or use --check)")
    repo = args.repo.expanduser().resolve()
    if not (repo / ".git").exists():
        print(f"error: {repo} is not a git repo", file=sys.stderr)
        return 1

    base = args.base or git(repo, "rev-parse", "HEAD")
    agents = [a.strip() for a in args.agents.split(",") if a.strip() in AGENTS]
    if not agents:
        print("error: no valid agents selected", file=sys.stderr)
        return 1

    skill_names = [s.strip() for s in args.skills.split(",") if s.strip()]
    prompt, used_skills = build_prompt(args.task, skill_names)

    run_id = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    skills_note = f" | skills: {', '.join(used_skills)}" if used_skills else ""
    print(f"▶ arena run {run_id} | repo {repo} @ {base[:12]} | agents: {', '.join(agents)}{skills_note}\n")

    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(agents)) as ex:
        futs = {ex.submit(run_agent, a, prompt, repo, base, run_dir, args.timeout): a
                for a in agents}
        for fut in concurrent.futures.as_completed(futs):
            a = futs[fut]
            try:
                r = fut.result()
                results.append(r)
                print(f"  ✓ {a}: exit {r['code']} in {r['duration']}s "
                      f"({r['files']} files, +{r['insertions']}/-{r['deletions']})")
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {a} failed to run: {e}", file=sys.stderr)

    results.sort(key=lambda r: r["agent"])
    report = write_report(run_dir, args.task, repo, base, results, used_skills)
    print(f"\n📄 report: {report}")
    print(f"   worktrees kept under {run_dir}/<agent> — accept a winner with:")
    print(f"   git -C {repo} merge --no-ff arena/<agent>/{run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
