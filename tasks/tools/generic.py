from invoke.tasks import task
from invoke.context import Context
from tasks import containerized


@task
def this(ctx: Context) -> None:
    ctx.run("echo 'this is this'")


@task
def that(ctx: Context) -> None:
    ctx.run("echo 'this is that'")


@task
@containerized(image="docker.io/alpine:latest")
def other(ctx: Context) -> None:
    with ctx.cd("/tmp"):
        ctx.run("echo 'this runs in a container'")
        ctx.run("pwd")
        ctx.run("whoami")
    this(ctx)      # direct sub-call: runs in the SAME container
    that(ctx)
