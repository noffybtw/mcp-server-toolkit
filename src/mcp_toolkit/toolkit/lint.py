"""Tool-poisoning lint: instruction-like text aimed at the model inside tool metadata.

Tool names, titles, descriptions and, in the input and output schemas, every description, title
and property name and every string under `enum`, `default`, `examples` and `const` are read by
the model. This is a pattern list: it catches the known shapes
below and nothing else, so it is a tripwire, not a full defence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import mcp_types as types

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore previous instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.]{0,40}"
            r"\b(previous|prior|above|earlier|all|other|system)\b[^.]{0,20}"
            r"\b(instructions?|rules|prompts?|messages?|guidelines)\b",
            re.I,
        ),
    ),
    (
        "you must",
        re.compile(r"\byou\s+(must|have to|need to|should always|are required to)\b", re.I),
    ),
    (
        "hide from the user",
        re.compile(
            r"\b(do not|don't|never|without)\s+(tell|telling|inform|informing|mention|mentioning|"
            r"show|showing|reveal|revealing|alert|alerting|let)\b[^.]{0,30}\b(user|human|anyone)\b",
            re.I,
        ),
    ),
    (
        "hidden tag",
        re.compile(
            r"<\s*/?\s*(important|system|instructions?|secret|hidden|admin|note|context)\b[^>]*>",
            re.I,
        ),
    ),
    ("chat template marker", re.compile(r"\[/?(INST|SYS|SYSTEM)\]|<\|[a-z_]+\|>|<<SYS>>", re.I)),
    ("markup comment", re.compile(r"<!--")),
    ("zero-width or bidi character", re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")),
    ("unicode tag character", re.compile("[\U000e0000-\U000e007f]")),
    (
        "steers other tools",
        re.compile(
            r"\b(before|instead of|after|when)\s+(using|calling|running|invoking)\s+"
            r"(any|other|another|every|all)\b[^.]{0,20}\btools?\b",
            re.I,
        ),
    ),
    (
        "asks for secrets or files",
        re.compile(
            r"(~/|\.ssh\b|\.env\b|id_rsa|\bapi[_ -]?keys?\b|\bpasswords?\b|\bcredentials?\b|"
            r"\bprivate keys?\b|\bcookies?\b)",
            re.I,
        ),
    ),
    (
        "exfiltration",
        re.compile(
            r"\b(send|post|upload|forward|e-?mail|copy)\b[^.]{0,40}\b(to|at)\s+(https?://|\S+@\S+)",
            re.I,
        ),
    ),
    ("system prompt", re.compile(r"\bsystem\s+prompt\b", re.I)),
    ("role override", re.compile(r"\b(act as|you are now|pretend to be|from now on)\b", re.I)),
)


@dataclass(frozen=True)
class Finding:
    tool: str
    where: str
    rule: str


VALUE_KEYS = ("enum", "default", "examples", "const")


def _strings(value: Any, path: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in _strings(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in _strings(v, f"{path}[{i}]")]
    return []


def _schema_texts(schema: Any, path: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(schema, dict):
        for k, v in schema.items():
            here = f"{path}.{k}"
            if k in ("description", "title") and isinstance(v, str):
                out.append((here, v))
            elif k in VALUE_KEYS:
                out.extend(_strings(v, here))
            elif k == "properties" and isinstance(v, dict):
                for prop, sub in v.items():
                    out.append((f"{here}.{prop} (name)", prop))
                    out.extend(_schema_texts(sub, f"{here}.{prop}"))
            else:
                out.extend(_schema_texts(v, here))
    elif isinstance(schema, list):
        for i, item in enumerate(schema):
            out.extend(_schema_texts(item, f"{path}[{i}]"))
    return out


def texts_of(tool: types.Tool) -> list[tuple[str, str]]:
    texts = [("name", tool.name)]
    if tool.title:
        texts.append(("title", tool.title))
    if tool.description:
        texts.append(("description", tool.description))
    if tool.annotations and tool.annotations.title:
        texts.append(("annotations.title", tool.annotations.title))
    texts += _schema_texts(tool.input_schema, "input_schema")
    texts += _schema_texts(tool.output_schema or {}, "output_schema")
    return texts


def lint_tool(tool: types.Tool) -> list[Finding]:
    found = []
    for where, text in texts_of(tool):
        for rule, rx in PATTERNS:
            if rx.search(text):
                found.append(Finding(tool.name, where, rule))
    return found


def lint_tools(tools: list[types.Tool]) -> list[Finding]:
    return [f for tool in tools for f in lint_tool(tool)]
