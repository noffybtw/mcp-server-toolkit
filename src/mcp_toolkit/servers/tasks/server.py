"""Local tasks server: a to-do list in one SQLite file, five tools."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ... import __version__
from ...toolkit.errors import UserError
from ...toolkit.pagination import DEFAULT_LIMIT, MAX_LIMIT, CursorCodec
from ...toolkit.registry import ToolServer
from ...toolkit.validation import Confirm, ToolInput, ToolOutput
from .db import Task, TaskStore

MAX_TITLE = 500

TaskId = Annotated[
    int,
    Field(ge=1, le=2**63 - 1, strict=True, description="Id of the task, as shown by list_tasks."),
]


class TaskOut(ToolOutput):
    id: int = Field(description="Task id.")
    title: str = Field(description="Task title, exactly as stored.")
    done: bool = Field(description="True once the task is completed.")


def _out(task: Task) -> TaskOut:
    return TaskOut(id=task.id, title=task.title, done=task.done)


class AddTaskIn(ToolInput):
    title: str = Field(
        min_length=1, max_length=MAX_TITLE, description="Title of the new task, stored as given."
    )


class OneTaskOut(ToolOutput):
    task: TaskOut


class ListTasksIn(ToolInput):
    status: Literal["open", "done", "all"] = Field(
        default="open", description="Which tasks to list: open, done or all."
    )
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT, description="Tasks per page.")
    cursor: str | None = Field(
        default=None,
        max_length=512,
        description="next_cursor from the previous page, unchanged; omit for the first page.",
    )


class ListTasksOut(ToolOutput):
    tasks: list[TaskOut]
    next_cursor: str | None = Field(description="Cursor for the next page, or null at the end.")


class TaskIdIn(ToolInput):
    task_id: TaskId


class CompleteTaskOut(ToolOutput):
    task: TaskOut
    changed: bool = Field(description="False when the task was already done.")


class DeleteTaskIn(ToolInput):
    task_id: TaskId
    confirm: Confirm = False


class DeleteTaskOut(ToolOutput):
    deleted_id: int = Field(description="Id of the deleted task.")


def not_found(task_id: int) -> UserError:
    return UserError("not_found", f"No task with id {task_id}; list_tasks shows the existing ids.")


def build_tasks_server(db_path: Path | str, *, audit_path: Path | None = None) -> ToolServer:
    store = TaskStore(db_path)
    cursors = CursorCodec()
    srv = ToolServer(
        "tasks",
        version=__version__,
        instructions="A local to-do list stored in one SQLite file.",
        audit_path=audit_path,
    )

    @srv.tool(
        name="add_task",
        description="Add a task to the local to-do list. Returns the new task with its id.",
        input=AddTaskIn,
        output=OneTaskOut,
        read_only=False,
        destructive=False,
    )
    def add_task(args: AddTaskIn) -> OneTaskOut:
        return OneTaskOut(task=_out(store.add(args.title)))

    @srv.tool(
        name="list_tasks",
        description="List tasks in id order, one page at a time.",
        input=ListTasksIn,
        output=ListTasksOut,
        read_only=True,
        destructive=False,
    )
    def list_tasks(args: ListTasksIn) -> ListTasksOut:
        scope = {"status": args.status, "limit": args.limit}
        after = 0 if args.cursor is None else cursors.decode(args.cursor, scope)
        done = {"open": False, "done": True, "all": None}[args.status]
        rows = store.page(done, after, args.limit + 1)
        page, more = rows[: args.limit], len(rows) > args.limit
        nxt = cursors.encode(page[-1].id, scope) if more else None
        return ListTasksOut(tasks=[_out(t) for t in page], next_cursor=nxt)

    @srv.tool(
        name="get_task",
        description="Get one task by id.",
        input=TaskIdIn,
        output=OneTaskOut,
        read_only=True,
        destructive=False,
    )
    def get_task(args: TaskIdIn) -> OneTaskOut:
        task = store.get(args.task_id)
        if task is None:
            raise not_found(args.task_id)
        return OneTaskOut(task=_out(task))

    @srv.tool(
        name="complete_task",
        description="Mark a task as done. Completing a task that is already done changes nothing.",
        input=TaskIdIn,
        output=CompleteTaskOut,
        read_only=False,
        destructive=False,
    )
    def complete_task(args: TaskIdIn) -> CompleteTaskOut:
        done = store.complete(args.task_id)
        if done is None:
            raise not_found(args.task_id)
        task, changed = done
        return CompleteTaskOut(task=_out(task), changed=changed)

    @srv.tool(
        name="delete_task",
        description="Delete a task for good. Destructive: refused unless confirm is true, which "
        "is meant only after the user agreed.",
        input=DeleteTaskIn,
        output=DeleteTaskOut,
        read_only=False,
        destructive=True,
    )
    def delete_task(args: DeleteTaskIn) -> DeleteTaskOut:
        if not store.delete(args.task_id):
            raise not_found(args.task_id)
        return DeleteTaskOut(deleted_id=args.task_id)

    return srv
