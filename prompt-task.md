# Task: make the Invoke task loader nest namespaces by folder (namespace.module.method)

## Context
This project uses PyInvoke with a **dynamic** task loader in `tasks/__init__.py`.
A function `_init()` walks the `tasks/` directory, imports each module it finds,
and registers every module's `@task`s into a root `Collection` exported at module
level as `ns`.

`tasks/` itself is the invisible root and must **not** appear in `invoke --list`.

Currently the loader flattens the tree into a single hyphenated collection name,
so `tasks/tools/generic.py::this` lists as `tools-generic.this`.

## Goal
Change the loader so the namespace **mirrors the folder tree recursively** and each
task is addressed as `namespace.module.method`:

    tasks/builds/aws.py::upload_image        ->  builds.aws.upload-image
    tasks/remote/ssh.py::command             ->  remote.ssh.command

- Folders and modules both become namespace levels; the task method is the leaf.
- Multiword task functions (`upload_image`) are exposed with dashes
  (`upload-image`) — that is Invoke's default and requires nothing from us.
- Fully dynamic: no manual registration.

### Depth
The loader **must support arbitrary nesting depth with no hardcoded cap** — deeper
folders simply produce more dotted levels (`tasks/builds/cloud/aws.py` ->
`builds.cloud.aws.*`). Do **not** add any `if depth > N: ...` limit; the loader
stays a faithful mirror of the tree.

That said, the *recommended* shape is three levels — `namespace.module.method`
(bucket -> object -> command). Deeper is permitted but discouraged as a matter of
convention, never enforced in code. This is a "capable tool, disciplined use"
split: the mechanism allows any depth; taste keeps layouts shallow.

## Explicit decisions (do NOT deviate)
- **`__init__.py` files are ignored** for task/collection loading, at every level
  (including subfolders). Only *named* modules (non-`__init__` `.py` files) load.
  Consequence, which is intended: a folder that contains only `__init__.py`
  (e.g. `tasks/local/__init__.py`) contributes nothing and does not appear in the
  list. Tasks must live in named modules to be loaded.
- We keep the `module` level even when it feels slightly redundant
  (`builds.aws.upload-image`). This is deliberate: modules are always their own
  level, folder namespaces contain only sub-collections and never loose tasks,
  which eliminates name-shadowing between module names and folder-level tasks.

## The only file to change
`tasks/__init__.py` — replace the body of `_init()`. Do not restructure the rest.

## What must stay intact
- The `crun(...)` function exactly as-is (same signature, same behavior).
- The module-level constants (`EXCLUDED_FOLDERS`, `INIT_SESSION_ID`) and the
  `ns = _init()` export at the bottom.
- No new third-party dependencies (standard library only).
- The existing "Warning: failed to load file" behavior on `ModuleNotFoundError`
  (print to stderr, keep going).
- Existing type-hint / code style.

## Root cause of the current flat behavior (fix both)
1. Collections are named `f"{basename}-{package}"` and attached directly to the
   root, so Invoke only ever sees a single level.
2. Modules are imported by `basename` (`tools.generic`), which is ambiguous and
   breaks past one folder level.

## Required mechanism
1. Import each module by its **full dotted path from this package**
   (`tasks.<folder>...<module>`), anchored to `__name__`, so imports are
   unambiguous at any depth.
2. Create **one `Collection` per folder level and nest them**, reusing each level
   via a dict keyed by the folder path tuple. Add each loaded module as a
   **sub-collection** under its folder (its tasks become that module's leaves).
   Nested collections are exactly what Invoke renders as dots.

## Target implementation (validated — you may use this directly)
Replace `_init()` with:

```python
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

    for cur, _, files in os.walk(real_path):
        rel = os.path.relpath(cur, real_path)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        if any(p in EXCLUDED_FOLDERS for p in parts):
            continue
        for file in files:
            # named modules only -- __init__.py is intentionally ignored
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
```

## Verification (run these; do not consider the task done until all pass)
Use **presence/absence** checks, not exact full-output equality — the repo already
has real tasks (e.g. under `tools/`) that will also appear, so an exact-match
assertion would fail for the wrong reason.

1. Before/after anchor on an existing task. Run `invoke --list` before the change
   and note the current flat form, e.g. `tools-generic.this`. After the change,
   `invoke --list` must show the dotted form `tools.generic.this` and the old
   `tools-generic.this` must be GONE. `tasks` itself must never appear.
2. Add a scratch layout under `tasks/` (delete it afterward, leave the repo clean):
   - `tasks/builds/aws.py` with `@task def upload_image(ctx): ...`
   - `tasks/remote/ssh.py` with `@task def command(ctx): ...`
   - `tasks/remote/__init__.py` with `@task def ping(ctx): ...`
   - `tasks/local/__init__.py` with `@task def cleanup(ctx): ...`
   Run `invoke --list` and confirm:
   - PRESENT: `builds.aws.upload-image` and `remote.ssh.command`
   - ABSENT: `remote.ping` and `local.cleanup` (they live in `__init__.py`, ignored)
3. Depth check: add `tasks/builds/cloud/aws.py` with a trivial task and confirm it
   lists as `builds.cloud.aws.<task>` (proves arbitrary depth works, no cap).
4. Run a task by its dotted name, e.g. `invoke builds.aws.upload-image`, and
   confirm it executes.
5. Delete every scratch file/folder created in steps 2–3.

## Notes / edge cases
- Skip `__init__.py` and any non-`.py` file.
- Honor `EXCLUDED_FOLDERS` (folder names to omit from loading).
- Folder names become collection names verbatim (`tasks/tools/aws/` -> `tools.aws`).
  To show a folder under a different CLI name, that is the one place to special-case
  it: the `name` argument passed to `add_collection`.
