"""Todoist server: five tools over the Todoist API v1 task endpoints.

The token comes from TODOIST_API_TOKEN in the server's environment only. It is registered with
the redactor, so it is replaced in every log line and error text this server produces.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Annotated

from pydantic import Field

from ... import __version__
from ...toolkit.errors import Redactor, UserError
from ...toolkit.pagination import DEFAULT_LIMIT, MAX_LIMIT
from ...toolkit.registry import ToolServer
from ...toolkit.validation import Confirm, ToolInput, ToolOutput
from .client import TodoistClient, TodoistTask

TOKEN_ENV = "TODOIST_API_TOKEN"
MAX_CONTENT = 500

TodoistId = Annotated[
    str,
    Field(min_length=1, max_length=64, description="Todoist task id, as shown by list_tasks."),
]


class TaskOut(ToolOutput):
    id: str
    content: str
    description: str
    done: bool
    priority: int = Field(description="1 (normal) to 4 (urgent).")
    project_id: str | None
    due_date: str | None = Field(description="Due date if the task has one.")


def _out(task: TodoistTask) -> TaskOut:
    due = task.due or {}
    date = due.get("date")
    return TaskOut(
        id=task.id,
        content=task.content,
        description=task.description,
        done=task.checked,
        priority=task.priority,
        project_id=task.project_id,
        due_date=date if isinstance(date, str) else None,
    )


class ListIn(ToolInput):
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT, description="Tasks per page.")
    cursor: str | None = Field(
        default=None,
        max_length=512,
        pattern=r"^[0-9a-zA-Z_-]+\.[0-9a-zA-Z_-]+$",
        description="next_cursor from the previous page, unchanged; omit for the first page.",
    )


class ListOut(ToolOutput):
    tasks: list[TaskOut]
    next_cursor: str | None


class IdIn(ToolInput):
    task_id: TodoistId


class OneOut(ToolOutput):
    task: TaskOut


class CreateIn(ToolInput):
    content: str = Field(min_length=1, max_length=MAX_CONTENT, description="Task text.")
    description: str | None = Field(default=None, max_length=2000, description="Longer notes.")
    priority: int | None = Field(default=None, ge=1, le=4, description="1 (normal) to 4 (urgent).")
    due_string: str | None = Field(
        default=None, max_length=100, description="Due date in words, for example tomorrow."
    )


class DoneOut(ToolOutput):
    task_id: str


class DeleteIn(ToolInput):
    task_id: TodoistId
    confirm: Confirm = False


def build_todoist_server(
    client_factory: Callable[[str], TodoistClient] | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> ToolServer:
    env = os.environ if environ is None else environ
    token = env.get(TOKEN_ENV, "")
    redact = Redactor()
    redact.add(token)
    srv = ToolServer(
        "todoist",
        version=__version__,
        instructions="Tasks of one Todoist account, through the Todoist API v1.",
        open_world=True,
        redact=redact,
    )
    made: list[TodoistClient] = []

    def client() -> TodoistClient:
        if not token:
            raise UserError(
                "not_configured",
                f"{TOKEN_ENV} is not set in the server's environment; set it and restart "
                "the server.",
            )
        if not made:
            made.append((client_factory or TodoistClient)(token))
        return made[0]

    @srv.tool(
        name="list_tasks",
        description="List active Todoist tasks, one page at a time.",
        input=ListIn,
        output=ListOut,
        read_only=True,
        destructive=False,
    )
    async def list_tasks(args: ListIn) -> ListOut:
        page = await client().list_tasks(cursor=args.cursor, limit=args.limit)
        return ListOut(tasks=[_out(t) for t in page.results], next_cursor=page.next_cursor)

    @srv.tool(
        name="get_task",
        description="Get one active Todoist task by id.",
        input=IdIn,
        output=OneOut,
        read_only=True,
        destructive=False,
    )
    async def get_task(args: IdIn) -> OneOut:
        return OneOut(task=_out(await client().get_task(args.task_id)))

    @srv.tool(
        name="create_task",
        description="Create a Todoist task in the inbox.",
        input=CreateIn,
        output=OneOut,
        read_only=False,
        destructive=False,
    )
    async def create_task(args: CreateIn) -> OneOut:
        task = await client().create_task(
            args.content,
            description=args.description,
            priority=args.priority,
            due_string=args.due_string,
        )
        return OneOut(task=_out(task))

    @srv.tool(
        name="close_task",
        description="Complete a Todoist task (a recurring task moves to its next date).",
        input=IdIn,
        output=DoneOut,
        read_only=False,
        destructive=False,
    )
    async def close_task(args: IdIn) -> DoneOut:
        await client().close_task(args.task_id)
        return DoneOut(task_id=args.task_id)

    @srv.tool(
        name="delete_task",
        description="Delete a Todoist task and its subtasks for good. Destructive: refused unless "
        "confirm is true, which is meant only after the user agreed.",
        input=DeleteIn,
        output=DoneOut,
        read_only=False,
        destructive=True,
    )
    async def delete_task(args: DeleteIn) -> DoneOut:
        await client().delete_task(args.task_id)
        return DoneOut(task_id=args.task_id)

    return srv
