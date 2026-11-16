"""Shared contracts. Unknown facts remain None; identities are scoped."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1)]
Number = Annotated[Decimal, Field(allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, strict=True)]


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)


class SourceRef(Model):
    origin: Text
    namespace: Text
    scope_key: Text
    source_key: Text
    identity_kind: Literal['native', 'composite', 'inferred'] = 'native'


class Entity(Model):
    source_ref: SourceRef | None = None
    status_raw: str | None = None


class NamedRef(Model):
    name: Text
    source_ref: SourceRef | None = None


class DateRange(Model):
    start: date
    end: date

    @model_validator(mode='after')
    def ordered(self):
        if self.end < self.start:
            raise ValueError('Range end precedes start')
        return self


class AllDayPeriod(DateRange):
    kind: Literal['all_day'] = 'all_day'


class TimedPeriod(Model):
    kind: Literal['timed'] = 'timed'
    start: AwareDatetime
    end: AwareDatetime | None = None

    @model_validator(mode='after')
    def ordered(self):
        if self.end is not None and self.end < self.start:
            raise ValueError('Period end precedes start')
        return self


Period = Annotated[AllDayPeriod | TimedPeriod, Field(discriminator='kind')]


class CollectionScope(Model):
    module: Text
    account: SourceRef | None = None
    student: SourceRef | None = None
    school_year: str | None = None
    term: str | None = None
    date_range: DateRange | None = None
    filter_description: str | None = None


class CollectionMetadata(Model):
    scope: CollectionScope
    observed_at: AwareDatetime
    last_successful_sync_at: AwareDatetime | None = None
    source: Literal['live', 'cache']
    completeness: Literal['unknown', 'partial', 'complete'] = 'unknown'
    is_stale: bool | None = None
    parser_version: str | None = None
    warnings: list[str] = Field(default_factory=list)


T = TypeVar('T', bound=Model)


class Collection(Model, Generic[T]):
    metadata: CollectionMetadata
    items: list[T]
