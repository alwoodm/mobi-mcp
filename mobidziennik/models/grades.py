from datetime import date
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


from .common import Model, Entity, NamedRef, SourceRef, Text, Number


class Grade(Entity):
    source_id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    display_value: str = Field(min_length=1)
    description: str | None = None
    category: str | None = None
    numeric_value: Decimal | None = Field(default=None, allow_inf_nan=False)
    weight: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    weight_label: str | None = None
    counts_toward_average: bool | None = None
    teacher: str | None = None
    entered_at: AwareDatetime | None = None
    lesson_date: date | None = None
    comment: str | None = None
    is_struck_through: bool
    context: str
    details: list[str] = Field(default_factory=list)


class GradesResponse(Model):
    source: str
    observed_at: AwareDatetime
    scope: str = 'Oceny cząstkowe obecne w widoku /mobile/oceny'
    grades: list[Grade]


class ClassificationGrade(Entity):
    subject: NamedRef
    display_value: Text
    kind_raw: Text
    term: SourceRef | None = None
    numeric_value: Number | None = None
    author: NamedRef | None = None
    entered_at: AwareDatetime | None = None
