from invoke.tasks import task
from invoke.context import Context
from tasks import crun


@task
def this(ctx: Context) -> None:
    print("this is a generic task")


@task
def that(ctx: Context) -> None:
    print("this is not a task")


@task
def other(ctx: Context) -> None:
    with ctx.cd("/tmp"):
        crun(ctx, "echo 'this is run in a container'")
        crun(ctx, "pwd")
