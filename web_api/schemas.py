"""Strict bounded raw-input schemas; numerical validation stays in Python."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator
from core.exact_numbers import parse_exact

Cell = Annotated[StrictStr, Field(max_length=256)]
Label = Annotated[StrictStr, Field(min_length=1, max_length=80)]

class InputError(ValueError):
    def __init__(self, message, field=None, row=None, column=None):
        super().__init__(message)
        self.detail = {"code": "invalid_input", "message": message}
        for key, value in (("field", field), ("row", row), ("column", column)):
            if value is not None:
                self.detail[key] = value

class SolveRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    a: Annotated[list[Annotated[list[Cell], Field(min_length=1, max_length=20)]], Field(min_length=1, max_length=20)]
    b: Annotated[list[Cell], Field(min_length=1, max_length=20)]
    labels: Annotated[list[Label], Field(min_length=1, max_length=20)]
    generation: Annotated[int, Field(ge=0, le=2**53-1)] = 0

    @model_validator(mode="after")
    def shape(self):
        n = len(self.a)
        if any(len(row) != n for row in self.a) or len(self.b) != n or len(self.labels) != n:
            raise ValueError("Provide a square matrix and one B value and variable label per row.")
        return self

    def validate_values(self):
        seen = set()
        for i, label in enumerate(self.labels):
            if not label.strip() or label in seen:
                raise InputError("Variable labels must be nonblank and unique.", "labels", column=i)
            seen.add(label)
        for i, row in enumerate(self.a):
            for j, value in enumerate(row):
                try:
                    parse_exact(value)
                except (ValueError, TypeError, ZeroDivisionError) as exc:
                    raise InputError(f"A row {i+1}, column {j+1}: {exc}", "a", i, j) from exc
        for i, value in enumerate(self.b):
            try:
                parse_exact(value)
            except (ValueError, TypeError, ZeroDivisionError) as exc:
                raise InputError(f"B row {i+1}: {exc}", "b", i) from exc

class ClipboardRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    text: Annotated[StrictStr, Field(max_length=512 * 1024)]
    labels: Annotated[list[Label], Field(max_length=20)] | None = None


class InvertRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    a: Annotated[list[Annotated[list[Cell], Field(min_length=1, max_length=20)]], Field(min_length=1, max_length=20)]
    labels: Annotated[list[Label], Field(min_length=1, max_length=20)]
    generation: Annotated[int, Field(ge=0, le=2**53-1)] = 0

    @model_validator(mode="after")
    def shape(self):
        n=len(self.a)
        if any(len(row)!=n for row in self.a) or len(self.labels)!=n:
            raise ValueError("Provide a square matrix and one column label per column.")
        return self

    def validate_values(self):
        if any(not label.strip() for label in self.labels) or len(set(self.labels))!=len(self.labels):
            raise InputError("Column labels must be nonblank and unique.", "labels")
        for r,row in enumerate(self.a):
            for c,value in enumerate(row):
                try:
                    parse_exact(value)
                except (ValueError, TypeError, ZeroDivisionError) as exc:
                    raise InputError(f"A row {r+1}, column {c+1}: {exc}","a",r,c) from exc

