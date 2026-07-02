import functools
import importlib
import os
import shlex
import sys
from contextlib import contextmanager
from typing import Any, Callable, Optional

from invoke.collection import Collection
from invoke.context import Context
from invoke.runners import Result
from invoke.tasks import Task


def in_container() -> bool:
    """Best-effort: is THIS process already inside a container?"""
    return (
        os.path.exists("/run/.containerenv")   # podman
        or os.path.exists("/.dockerenv")       # docker
        or bool(os.environ.get("container"))   # podman / systemd
    )


def _container_disabled() -> bool:
    """True if the caller explicitly opted out of running in a container.

    Set ``GLS_NO_CONTAINER`` (any non-empty value) to run tasks on the host
    instead of starting a podman container -- e.g. for local testing. Checked
    *before* ``in_container`` in the guard, so an explicit opt-out skips
    container detection entirely.
    """
    return bool(os.environ.get("GLS_NO_CONTAINER"))


def _resolve_image(ctx: Context, image: Optional[str]) -> str:
    """Pick the container image: explicit arg -> config -> error at call time."""
    if image:
        return image
    try:
        default = ctx.config.gls.container.default.image
    except (AttributeError, KeyError):
        default = None
    if default:
        return default
    raise ValueError(
        "containerized: no image specified. Pass image=... to @containerized "
        "or set gls.container.default.image in invoke.yml."
    )


@contextmanager
def container(ctx: Context, image: Optional[str] = None):
    """Run a block of ``ctx.run(...)`` calls inside an ephemeral podman container.

    Swaps ``ctx.run`` for the block's duration so each command becomes a
    ``podman exec`` into a started container; restores it (and tears the
    container down) on exit. Runs the body on the host as-is when opted out
    (``GLS_NO_CONTAINER``), already inside a container, or a container is
    already active for this ``ctx``.
    """
    # Guard: explicit opt-out, already contained (process-level), or an active
    # container on this ctx -- in every case run the body as-is (no new podman).
    # _container_disabled() is first so an explicit opt-out short-circuits and
    # skips container detection entirely.
    if (
        _container_disabled()
        or in_container()
        or getattr(ctx, "_in_active_container", False)
    ):
        yield ctx
        return

    resolved = _resolve_image(ctx, image)  # fails here (call time) if missing

    root = os.getcwd()
    home = os.environ.get("HOME", root)
    start = (
        "podman run -d --rm --init --userns=keep-id "
        f"-v {shlex.quote(f'{root}:{root}')} "
        f"-w {shlex.quote(root)} "
        f"-e HOME={shlex.quote(home)} "
        f"{shlex.quote(resolved)} sleep infinity"
    )
    cid = ctx.run(start, hide=True).stdout.strip()

    original_run = ctx.run

    def container_run(command: str, **kwargs: Any) -> Optional[Result]:
        workdir = ctx.cwd or root
        wrapped = (
            f"podman exec -w {shlex.quote(workdir)} {shlex.quote(cid)} "
            f"sh -c {shlex.quote(command)}"
        )
        # Suppress Invoke's host-side `cd <cwd> &&` prefix (Context._prefix_commands):
        # the directory is already applied inside the container via -w. A host `cd`
        # is redundant, and to a container-only path it would fail and short-circuit.
        cwds = ctx.command_cwds
        saved = cwds[:]
        cwds.clear()
        try:
            return original_run(wrapped, **kwargs)
        finally:
            cwds.extend(saved)

    ctx._in_active_container = True
    try:
        ctx.run = container_run       # transparent: body just calls ctx.run
        yield ctx
    finally:
        ctx.run = original_run
        ctx._in_active_container = False
        original_run(f"podman rm -f {shlex.quote(cid)}", hide=True, warn=True)


def containerized(image: Optional[str] = None) -> Callable:
    """Run the whole task inside a container.

    MUST be the INNER decorator, with @task outermost:

        @task
        @containerized(image="docker.io/alpine:latest")
        def build(ctx): ...
    """
    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(ctx: Context, *args: Any, **kwargs: Any) -> Any:
            with container(ctx, image):
                return fn(ctx, *args, **kwargs)
        return wrapper
    return decorator


def _load_namespace() -> Collection:
    """Build the task namespace by discovering tasks under this package.

    Registers top-level ``@task`` functions defined in this file, then walks
    ``tasks/`` and attaches each leaf module as a dotted sub-collection
    (e.g. ``tasks/tools/generic.py`` -> ``tools.generic``).
    """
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
    # becomes a bare top-level task. Define such tasks above `ns = _load_namespace()`
    # so they exist when this runs. We attach them straight to the root.
    root_pkg = importlib.import_module(pkg)
    for obj in vars(root_pkg).values():
        if isinstance(obj, Task):
            root.add_task(obj)

    for cur, _, files in os.walk(real_path):
        rel = os.path.relpath(cur, real_path)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        if not parts:
            # the root tasks/ dir holds folders only -- no loose modules
            continue
        for file in files:
            # named modules only -- every __init__.py is intentionally ignored
            if not file.endswith(".py") or file == "__init__.py":
                continue
            package = os.path.splitext(file)[0]
            module = ".".join((pkg,) + parts + (package,))  # tasks.tools.generic
            try:
                imported = importlib.import_module(module)
            except ModuleNotFoundError:
                print(f"Warning: failed to load file: '{file}'.", file=sys.stderr)
                continue
            parent = ensure_parent(parts)
            parent.add_collection(Collection.from_module(imported), package)

    return root


ns = _load_namespace()
