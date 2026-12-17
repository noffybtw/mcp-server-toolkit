# Tools

Generated from the tool schemas by `python -m mcp_toolkit tools-doc --write`; a test fails when this file is stale.

## Server `tasks`

A local to-do list stored in one SQLite file.

### `add_task`

Add a task to the local to-do list. Returns the new task with its id.

Read-only: no. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `title` | string | yes |  | `minLength 1`, `maxLength 500` | Title of the new task, stored as given. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "done": {
          "description": "True once the task is completed.",
          "title": "Done",
          "type": "boolean"
        },
        "id": {
          "description": "Task id.",
          "title": "Id",
          "type": "integer"
        },
        "title": {
          "description": "Task title, exactly as stored.",
          "title": "Title",
          "type": "string"
        }
      },
      "required": [
        "id",
        "title",
        "done"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "task": {
      "$ref": "#/$defs/TaskOut"
    }
  },
  "required": [
    "task"
  ],
  "title": "OneTaskOut",
  "type": "object"
}
```

### `list_tasks`

List tasks in id order, one page at a time.

Read-only: yes. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `status` | "open" / "done" / "all" | no | "open" |  | Which tasks to list: open, done or all. |
| `limit` | integer | no | 50 | `minimum 1`, `maximum 200` | Tasks per page. |
| `cursor` | string or null | no | null | `maxLength 512` | next_cursor from the previous page, unchanged; omit for the first page. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "done": {
          "description": "True once the task is completed.",
          "title": "Done",
          "type": "boolean"
        },
        "id": {
          "description": "Task id.",
          "title": "Id",
          "type": "integer"
        },
        "title": {
          "description": "Task title, exactly as stored.",
          "title": "Title",
          "type": "string"
        }
      },
      "required": [
        "id",
        "title",
        "done"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "next_cursor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Cursor for the next page, or null at the end.",
      "title": "Next Cursor"
    },
    "tasks": {
      "items": {
        "$ref": "#/$defs/TaskOut"
      },
      "title": "Tasks",
      "type": "array"
    }
  },
  "required": [
    "tasks",
    "next_cursor"
  ],
  "title": "ListTasksOut",
  "type": "object"
}
```

### `get_task`

Get one task by id.

Read-only: yes. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | integer | yes |  | `minimum 1`, `maximum 9223372036854775807` | Id of the task, as shown by list_tasks. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "done": {
          "description": "True once the task is completed.",
          "title": "Done",
          "type": "boolean"
        },
        "id": {
          "description": "Task id.",
          "title": "Id",
          "type": "integer"
        },
        "title": {
          "description": "Task title, exactly as stored.",
          "title": "Title",
          "type": "string"
        }
      },
      "required": [
        "id",
        "title",
        "done"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "task": {
      "$ref": "#/$defs/TaskOut"
    }
  },
  "required": [
    "task"
  ],
  "title": "OneTaskOut",
  "type": "object"
}
```

### `complete_task`

Mark a task as done. Completing a task that is already done changes nothing.

Read-only: no. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | integer | yes |  | `minimum 1`, `maximum 9223372036854775807` | Id of the task, as shown by list_tasks. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "done": {
          "description": "True once the task is completed.",
          "title": "Done",
          "type": "boolean"
        },
        "id": {
          "description": "Task id.",
          "title": "Id",
          "type": "integer"
        },
        "title": {
          "description": "Task title, exactly as stored.",
          "title": "Title",
          "type": "string"
        }
      },
      "required": [
        "id",
        "title",
        "done"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "changed": {
      "description": "False when the task was already done.",
      "title": "Changed",
      "type": "boolean"
    },
    "task": {
      "$ref": "#/$defs/TaskOut"
    }
  },
  "required": [
    "task",
    "changed"
  ],
  "title": "CompleteTaskOut",
  "type": "object"
}
```

### `delete_task`

Delete a task for good. Destructive: refused unless confirm is true, which is meant only after the user agreed.

Read-only: no. Destructive: yes.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | integer | yes |  | `minimum 1`, `maximum 9223372036854775807` | Id of the task, as shown by list_tasks. |
| `confirm` | boolean | no | false |  | Set to true only after the user agreed to this change. Without it the call is refused and nothing changes. |

Output schema:

```json
{
  "additionalProperties": false,
  "properties": {
    "deleted_id": {
      "description": "Id of the deleted task.",
      "title": "Deleted Id",
      "type": "integer"
    }
  },
  "required": [
    "deleted_id"
  ],
  "title": "DeleteTaskOut",
  "type": "object"
}
```

## Server `todoist`

Tasks of one Todoist account, through the Todoist API v1.

### `list_tasks`

List active Todoist tasks, one page at a time.

Read-only: yes. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `limit` | integer | no | 50 | `minimum 1`, `maximum 200` | Tasks per page. |
| `cursor` | string or null | no | null | `maxLength 512`, `pattern ^[0-9a-zA-Z_-]+\.[0-9a-zA-Z_-]+$` | next_cursor from the previous page, unchanged; omit for the first page. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "content": {
          "title": "Content",
          "type": "string"
        },
        "description": {
          "title": "Description",
          "type": "string"
        },
        "done": {
          "title": "Done",
          "type": "boolean"
        },
        "due_date": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "Due date if the task has one.",
          "title": "Due Date"
        },
        "id": {
          "title": "Id",
          "type": "string"
        },
        "priority": {
          "description": "1 (normal) to 4 (urgent).",
          "title": "Priority",
          "type": "integer"
        },
        "project_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "Project Id"
        }
      },
      "required": [
        "id",
        "content",
        "description",
        "done",
        "priority",
        "project_id",
        "due_date"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "next_cursor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "title": "Next Cursor"
    },
    "tasks": {
      "items": {
        "$ref": "#/$defs/TaskOut"
      },
      "title": "Tasks",
      "type": "array"
    }
  },
  "required": [
    "tasks",
    "next_cursor"
  ],
  "title": "ListOut",
  "type": "object"
}
```

### `get_task`

Get one active Todoist task by id.

Read-only: yes. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | string | yes |  | `minLength 1`, `maxLength 64` | Todoist task id, as shown by list_tasks. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "content": {
          "title": "Content",
          "type": "string"
        },
        "description": {
          "title": "Description",
          "type": "string"
        },
        "done": {
          "title": "Done",
          "type": "boolean"
        },
        "due_date": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "Due date if the task has one.",
          "title": "Due Date"
        },
        "id": {
          "title": "Id",
          "type": "string"
        },
        "priority": {
          "description": "1 (normal) to 4 (urgent).",
          "title": "Priority",
          "type": "integer"
        },
        "project_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "Project Id"
        }
      },
      "required": [
        "id",
        "content",
        "description",
        "done",
        "priority",
        "project_id",
        "due_date"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "task": {
      "$ref": "#/$defs/TaskOut"
    }
  },
  "required": [
    "task"
  ],
  "title": "OneOut",
  "type": "object"
}
```

### `create_task`

Create a Todoist task in the inbox.

Read-only: no. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `content` | string | yes |  | `minLength 1`, `maxLength 500` | Task text. |
| `description` | string or null | no | null | `maxLength 2000` | Longer notes. |
| `priority` | integer or null | no | null | `minimum 1`, `maximum 4` | 1 (normal) to 4 (urgent). |
| `due_string` | string or null | no | null | `maxLength 100` | Due date in words, for example tomorrow. |

Output schema:

```json
{
  "$defs": {
    "TaskOut": {
      "additionalProperties": false,
      "properties": {
        "content": {
          "title": "Content",
          "type": "string"
        },
        "description": {
          "title": "Description",
          "type": "string"
        },
        "done": {
          "title": "Done",
          "type": "boolean"
        },
        "due_date": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "Due date if the task has one.",
          "title": "Due Date"
        },
        "id": {
          "title": "Id",
          "type": "string"
        },
        "priority": {
          "description": "1 (normal) to 4 (urgent).",
          "title": "Priority",
          "type": "integer"
        },
        "project_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "Project Id"
        }
      },
      "required": [
        "id",
        "content",
        "description",
        "done",
        "priority",
        "project_id",
        "due_date"
      ],
      "title": "TaskOut",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "task": {
      "$ref": "#/$defs/TaskOut"
    }
  },
  "required": [
    "task"
  ],
  "title": "OneOut",
  "type": "object"
}
```

### `close_task`

Complete a Todoist task (a recurring task moves to its next date).

Read-only: no. Destructive: no.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | string | yes |  | `minLength 1`, `maxLength 64` | Todoist task id, as shown by list_tasks. |

Output schema:

```json
{
  "additionalProperties": false,
  "properties": {
    "task_id": {
      "title": "Task Id",
      "type": "string"
    }
  },
  "required": [
    "task_id"
  ],
  "title": "DoneOut",
  "type": "object"
}
```

### `delete_task`

Delete a Todoist task and its subtasks for good. Destructive: refused unless confirm is true, which is meant only after the user agreed.

Read-only: no. Destructive: yes.

| Input | Type | Required | Default | Limits | Description |
|---|---|---|---|---|---|
| `task_id` | string | yes |  | `minLength 1`, `maxLength 64` | Todoist task id, as shown by list_tasks. |
| `confirm` | boolean | no | false |  | Set to true only after the user agreed to this change. Without it the call is refused and nothing changes. |

Output schema:

```json
{
  "additionalProperties": false,
  "properties": {
    "task_id": {
      "title": "Task Id",
      "type": "string"
    }
  },
  "required": [
    "task_id"
  ],
  "title": "DoneOut",
  "type": "object"
}
```
