"""The unit that a person chose for a meter."""

from typing import Annotated
from unicodedata import category

from pydantic import BeforeValidator, Field


def reject_control_characters(value: object) -> object:
    if isinstance(value, str):
        if any(category(char) == "Cc" for char in value):
            raise ValueError("Unit must not contain control characters.")
        if value and not value.strip():
            raise ValueError("Choose a unit or explicitly select no unit.")
    return value


MeterUnit = Annotated[str, Field(max_length=32), BeforeValidator(reject_control_characters)]
