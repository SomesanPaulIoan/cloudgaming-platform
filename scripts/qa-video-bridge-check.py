"""Replay two video callbacks arriving before the consumer resumes execution."""
import argparse
import ast
import asyncio
from collections import deque
import logging
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any, Callable, Optional


def load_bridge(path):
    source = ast.parse(path.read_text(), filename=str(path))
    names = {"LOST_FRAME_MEMORY", "IDR_REQUEST_FLOOR_S", "GATE_TIMEOUT_S",
             "LOST_CHAIN_FRAMES", "FRAME_NUM_WRAP", "BUDGET_RUN_MAX", "BUDGET_WINDOW_S"}
    common = ast.parse(path.with_name("display_utils.py").read_text())
    body = [node for node in common.body if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id in names for target in node.targets)]
    for node in source.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in names
                                               for target in node.targets):
            body.append(node)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in (
            "PipelineBridge", "_encode_start", "_frame_bytes"
        ):
            body.append(node)
    env = dict(globals(), logger=logging.getLogger("qa.bridge"))
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), env)
    return env["PipelineBridge"]


def exercise(bridge_type, known):
    requested, invalidated = [], []
    bridge = bridge_type(request_keyframe=lambda: requested.append(True),
                         invalidate_reference=invalidated.append if known else None)
    first = SimpleNamespace(dependency=(1, None) if known else None, timing=None)
    second = SimpleNamespace(dependency=(2, 1) if known else None, timing=None)
    bridge.set_data(first, False)
    bridge.set_data(second, False)
    return bridge.dropped, bridge.empty(), invalidated, requested


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("patched", type=Path)
    args = parser.parse_args()
    old, new = load_bridge(args.original), load_bridge(args.patched)
    for known in (False, True):
        before, after = exercise(old, known), exercise(new, known)
        assert before[:2] == (2, True), before
        assert after[:2] == (1, False), after
        expected = ([2], []) if known else ([], [True])
        assert after[2:] == expected, after
        print(f"Known dependency={known}: old dropped both, QA patch retained the pending frame.")


if __name__ == "__main__":
    main()
