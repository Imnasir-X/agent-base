"""Typed action schema. Every action a policy returns is validated here.

The loop still passes actions.Action(type, params) to the executors, so logs,
replay and composites keep their shape. validate() turns a raw dict (from a
model) or an Action into a checked Action, or raises InvalidAction.
Types registered at runtime (fill_secret, custom actions) pass through.
"""
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from actions import Action


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class ClickElement(_Base):
    type: Literal["click_element"]
    id: int = Field(ge=1)


class ClickXY(_Base):
    type: Literal["click_xy"]
    x: float = Field(ge=0, le=10000)
    y: float = Field(ge=0, le=10000)


class TypeText(_Base):
    type: Literal["type"]
    id: int = Field(ge=1)
    text: str
    submit: bool = False


class Select(_Base):
    type: Literal["select"]
    id: int = Field(ge=1)
    option: str


class Press(_Base):
    type: Literal["key"]
    key: str = Field(default="Enter", min_length=1, max_length=32)


class Scroll(_Base):
    type: Literal["scroll"]
    direction: Literal["up", "down"] = "down"
    id: int | None = Field(default=None, ge=1)


class Wait(_Base):
    type: Literal["wait"]
    kind: Literal["fixed", "network_idle", "text"] = "fixed"
    milliseconds: int = Field(default=0, ge=0, le=10000)
    text: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _needs_text(self):
        if self.kind == "text" and not self.text:
            raise ValueError("kind 'text' needs text")
        return self


class Done(_Base):
    type: Literal["done"]
    answer: str | None = Field(default=None, max_length=1000)  # the reply, when the task asks a question


class Goto(_Base):
    type: Literal["goto"]
    url: str = Field(min_length=1)


class Back(_Base):
    type: Literal["back"]


class FillSecret(_Base):
    type: Literal["fill_secret"]
    id: int = Field(ge=1)
    secret_name: str = Field(default="", max_length=64)
    submit: bool = False


class ApprovalNeeded(_Base):
    type: Literal["approval_needed"]
    id: int | None = None


class AskUser(_Base):
    type: Literal["ask_user"]
    question: str = Field(min_length=1)


class Composite(_Base):
    type: Literal["composite"]
    name: str = Field(min_length=1)
    params: dict[str, Any] = {}


AnyAction = Annotated[
    Union[ClickElement, ClickXY, TypeText, Select, Press, Scroll, Wait, Done, Goto, Back,
          FillSecret, ApprovalNeeded, AskUser, Composite],
    Field(discriminator="type"),
]
_ADAPTER = TypeAdapter(AnyAction)
KNOWN = {"click_element", "click_xy", "type", "select", "key", "scroll", "wait", "done",
         "goto", "back", "fill_secret", "approval_needed", "ask_user", "composite"}
ALIASES = {"press": "key", "click": "click_element", "type_text": "type"}


class InvalidAction(ValueError):
    pass


def validate(raw) -> Action:
    if isinstance(raw, Action):
        kind, params = raw.type, dict(raw.params or {})
    elif isinstance(raw, dict) and "type" in raw:
        kind = str(raw["type"])
        nested = isinstance(raw.get("params"), dict) and set(raw) <= {"type", "params"}
        params = dict(raw["params"]) if nested else {k: v for k, v in raw.items() if k != "type"}
    elif isinstance(raw, dict) and len(raw) == 1 and ALIASES.get(*raw, *raw) in KNOWN and isinstance(next(iter(raw.values())), dict):
        kind, params = next(iter(raw)), dict(next(iter(raw.values())))  # {"done": {...}}: small models put the type as the key
    else:
        raise InvalidAction(f"not an action: {str(raw)[:120]}")
    kind = ALIASES.get(kind, kind)
    if kind not in KNOWN:
        from actions import _RUN, COMPOSITES
        if kind in _RUN or kind in COMPOSITES:  # a skill's name as the type means that skill
            return Action(kind, params) if kind in _RUN else Action("composite", {"name": kind, "params": params})
        raise InvalidAction(f"unknown action type {kind!r}")
    try:
        model = _ADAPTER.validate_python({**params, "type": kind})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise InvalidAction(f"{kind}: {'.'.join(map(str, first['loc']))} {first['msg']}") from None
    return Action(kind, model.model_dump(exclude={"type"}, exclude_unset=True))


def validate_all(raws) -> list[Action]:
    return [validate(raw) for raw in raws]


def json_schema() -> dict:
    """JSON schema of one action, for model prompts or structured output."""
    return _ADAPTER.json_schema()
