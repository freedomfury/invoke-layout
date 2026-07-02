# invoke-layout

A [PyInvoke](https://www.pyinvoke.org/) task layout with a `@containerized`
decorator that runs an entire task inside an ephemeral **rootless podman**
container — transparently. Task bodies call plain `ctx.run(...)`; whether a
command runs inside the container or on the host is invisible at the call site.

## Requirements

- Python ≥ 3.13
- `invoke` (see `pyproject.toml`)
- **rootless podman** (Linux). Docker is not supported (yet).

Install with `uv sync` (or `pip install invoke`).

## Layout

```
tasks/
├── __init__.py        # collection loader + container helpers
│                      #   (in_container, _container_disabled, container, @containerized)
└── tools/
    └── generic.py     # example tasks: this / that / other
invoke.yml             # config, incl. the default container image
```

The loader (`_init` in `tasks/__init__.py`) walks `tasks/` and registers every
`@task` under a dotted name (e.g. `tools.generic.other`). Drop a new module
under `tasks/...` and it shows up in `invoke --list` automatically.

## Defining a task

```python
from invoke.tasks import task
from invoke.context import Context
from tasks import containerized


@task
def this(ctx: Context) -> None:
    ctx.run("echo 'this is this'")
```

## Running a whole task in a container

Stack `@containerized` **under** `@task` (order matters — see Notes):

```python
@task                                            # outermost
@containerized(image="docker.io/alpine:latest")  # inner
def build(ctx):
    ctx.run("cat /etc/os-release")   # runs INSIDE the container
    with ctx.cd("/tmp"):
        ctx.run("pwd")               # -> /tmp, inside the container
```

Inside the body it is always plain `ctx.run(...)`. `ctx.cd(...)` affects only
the container's working directory, never the host. A direct sub-call
(`other(ctx)`) reuses the same container — "outermost container wins."

### Image resolution

`image=` argument → `gls.container.default.image` in `invoke.yml` → clear error
at call time. Resolution happens when the task runs, never at import, so
`invoke --list` always works.

## Running on the host instead (opt out)

Set `GLS_NO_CONTAINER=1` to skip the container and run on the host — handy for
local testing:

```
GLS_NO_CONTAINER=1 invoke tools.generic.other
```

The guard also detects when the process is *already* inside a container
(`/run/.containerenv`, `/.dockerenv`, or the `container` env var) and avoids
podman-in-podman.

## Notes

- **Decorator order:** `@task` must be outermost and `@containerized` inner.
  `@containerized` returns a plain function; only `@task` produces a `Task` the
  loader recognizes. Reversed, the task silently disappears from `invoke --list`.
- **Non-root by default:** containers run rootless with `--userns=keep-id`, so
  files written to the mounted project are owned by you, not root.
- **Identical-path mount:** the project dir is mounted to the same absolute path
  inside the container, so venvs / caches / symlinks map one-to-one between host
  and container.
