import os
import sys
import importlib
import inspect
import uuid

from invoke.collection import Collection
from invoke.context import Context
from invoke.runners import Result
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
    name_space = Collection()
    real_path = os.path.dirname(os.path.abspath(__file__))

    for root, _, files in os.walk(real_path):
        base_path = root.replace(real_path + "/", "")
        if root == real_path or base_path in EXCLUDED_FOLDERS:
            continue
        for file in files:
            if not file.endswith(".py") or file == "__init__.py":
                continue

            package = os.path.splitext(file)[0]
            basename = os.path.basename(root)
            module = f"{basename}.{package}"
            label = f"{basename}-{package}"
            try:
                imported = importlib.import_module(module)
            except ModuleNotFoundError:
                print(f"Warning: failed to load file: '{file}'.", file=sys.stderr)
            else:
                cm = Collection.from_module(imported)
                name_space.add_collection(cm, label)

    return name_space


ns = _init()
