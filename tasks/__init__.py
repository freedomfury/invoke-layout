import os
import sys
import importlib
import inspect
import uuid

from invoke.collection import Collection
from invoke.context import Context
from invoke.runners import Result
from invoke.tasks import Task
from typing import Any, Optional
from pprint import pprint


EXCLUDED_FOLDERS = ["/"]
INIT_SESSION_ID = str(uuid.uuid4())


def crun(ctx: Context, command: str, **kwargs: Any) -> Optional[Result]:
    """Wrapper around run in command in podman container"""
    pprint(inspect.stack()[1])

    result = ctx.run(command, **kwargs)
    return result


def _init() -> Collection:
    root = Collection()
    real_path = os.path.dirname(os.path.abspath(__file__))
    pkg = __name__  # "tasks" -- this package's importable name

    # path-tuple -> Collection, so each folder level is created once and reused
    nodes: dict[tuple[str, ...], Collection] = {(): root}

    def ensure_parent(parts: tuple[str, ...]) -> Collection:
        for i in range(len(parts)):
            key = parts[: i + 1]
            if key not in nodes:
                child = Collection(parts[i])
                nodes[key] = child
                nodes[parts[:i]].add_collection(child, parts[i])
        return nodes[parts]

    # The root package (this very file, tasks/__init__.py) is the one
    # __init__.py that is NOT ignored: any @task defined at its top level
    # becomes a bare top-level task. Define such tasks above `ns = _init()`
    # so they exist when this runs. We attach them straight to the root.
    root_pkg = importlib.import_module(pkg)
    for obj in vars(root_pkg).values():
        if isinstance(obj, Task):
            root.add_task(obj)

    for cur, _, files in os.walk(real_path):
        rel = os.path.relpath(cur, real_path)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        if any(p in EXCLUDED_FOLDERS for p in parts):
            continue
        if not parts:
            # the root tasks/ dir holds folders only -- no loose modules
            continue
        for file in files:
            # named modules only -- every __init__.py is intentionally ignored
            if not file.endswith(".py") or file == "__init__.py":
                continue
            package = os.path.splitext(file)[0]
            module = ".".join((pkg,) + parts + (package,))  # tasks.builds.aws
            try:
                imported = importlib.import_module(module)
            except ModuleNotFoundError:
                print(f"Warning: failed to load file: '{file}'.", file=sys.stderr)
                continue
            parent = ensure_parent(parts)
            parent.add_collection(Collection.from_module(imported), package)

    return root


ns = _init()
