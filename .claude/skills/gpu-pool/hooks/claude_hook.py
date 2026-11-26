#!/usr/bin/env python3
"""Claude Code hook for the team gpu-pool. Installed by install.sh into ~/.claude/settings.json.

UserPromptSubmit: when the prompt sounds like GPU work (tests, benchmarks, serving, "用卡"...),
  tell the agent to load the gpu-pool skill before touching a pit2-p03 node.
PreToolUse(Bash): when a command starts GPU work on a pit2-p03 node (local or over ssh) and the
  user holds no gpool lease on that node, tell the agent to acquire one first.

UserPromptSubmit also runs gpool's self-update check (every gpool call does too): when the skill in the pool changed since this user's
last install, install.sh --auto refreshes the installed copies in the background.

Reminders only: it never blocks a command, and any error exits silently.
"""
import json
import os
import re
import socket
import subprocess
import sys

POOL = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
GPOOL = POOL + "/bin/gpool"

PROMPT_RE = re.compile(
    r"(gpu|gpool|gpu-pool|显卡|用卡|要卡|几张卡|\d\s*张卡|整机|申请机器|释放机器|哪台机器|机器空|节点|"
    r"测试|跑一下|跑个|跑下|跑测|压测|实测|测一下|测速|性能|精度|录制|起服务|拉起|部署|推理|"
    r"bench|benchmark|serve|serving|server|profil|accuracy|e2e|perf|throughput|latency|"
    r"\bp0\b|紧急|加急|\btp\s?\d|\bep\s?\d|\bdp\s?\d|1p1d|\dp\dd|mi355|pit2-p03|\bg\d\d\b)",
    re.I)

# commands that put work on GPUs (container start, servers, benchmarks, distributed launchers)
GPU_CMD_RE = re.compile(
    r"(docker\s+run\b[^|;&]*(/dev/kfd|/dev/dri|--gpus|--device)|"
    r"vllm\s+serve|vllm\.entrypoints|sglang\.launch_server|launch_server|openai_server|"
    r"atom\.entrypoints|-m\s+atom\b|torchrun|mpirun|benchmark_serving|bench_serving|"
    r"all_reduce_perf|rccl-tests|lm_eval|HIP_VISIBLE_DEVICES=)",
    re.I)
NODE_RE = re.compile(r"pit2-p03-(g\d+)")
SSH_NODE_RE = re.compile(r"\bssh\b[^|;&]*?\b(?:pit2-p03-)?(g\d\d)\b")


def emit(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                     ensure_ascii=False))


def target_node(cmd):
    m = SSH_NODE_RE.search(cmd) or NODE_RE.search(cmd)
    if m:
        return m.group(1)
    m = NODE_RE.search(socket.gethostname())
    return m.group(1) if m else None


def held_nodes():
    out = subprocess.run([GPOOL, "mine"], capture_output=True, text=True, timeout=15).stdout
    return set(NODE_RE.findall(out))


def autoupdate():
    from importlib.machinery import SourceFileLoader
    SourceFileLoader("gpool_mod", GPOOL).load_module().autoupdate(POOL)


def main():
    d = json.load(sys.stdin)
    ev = d.get("hook_event_name")
    if ev == "UserPromptSubmit":
        try:
            autoupdate()
        except Exception:
            pass
    if ev == "UserPromptSubmit":
        if PROMPT_RE.search(d.get("prompt") or ""):
            emit(ev, "gpu-pool: if this task runs anything on GPUs of a pit2-p03 node (test, benchmark, "
                     "server, recording, profiling), invoke the gpu-pool skill first and hold a gpool lease "
                     "for the GPUs you use; release it as soon as the test ends (gpool release <LEASE> --note ...).")
        return
    if ev == "PreToolUse" and d.get("tool_name") == "Bash":
        cmd = (d.get("tool_input") or {}).get("command") or ""
        if "gpool" in cmd or not GPU_CMD_RE.search(cmd):
            return
        node = target_node(cmd)
        if not node:
            return
        nodes = held_nodes()
        if node in nodes:
            return
        emit(ev, "gpu-pool: this command starts GPU work on %s, but your user holds no gpool lease there "
                 "(leases on: %s). Invoke the gpu-pool skill and run `%s acquire -g <GPUs> --node %s -p "
                 "\"<test>\"` before the GPU work; release it when the test ends. Ignore this if %s is not "
                 "a pool node or the command does not use its GPUs."
             % (node, ", ".join(sorted(nodes)) or "none", GPOOL, node, node))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
