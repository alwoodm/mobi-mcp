"""Draft contracts for additional documented modules; no collectors yet."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field

from .common import Entity, Model, NamedRef, Number, Period, SourceRef, Text


class Announcement(Entity):
    title: Text
    body_text: str | None = None
    author: NamedRef | None = None
    published_at: AwareDatetime | None = None


class BehaviorEntry(Entity):
    student: SourceRef | None = None
    kind_raw: Text
    # Derived from kind_raw; "other" when the school's word is not one we know.
    kind: Literal["positive", "negative", "neutral", "other"] = "other"
    body_text: str
    author: NamedRef | None = None
    points: Number | None = None
    entered_at: AwareDatetime | None = None


class Notification(Entity):
    body_text: str
    created_at: AwareDatetime | None = None
    is_read: bool | None = None
    related_record: SourceRef | None = None


class Declaration(Announcement):
    version: str | None = None


class DeclarationResponse(Entity):
    declaration: SourceRef
    account: SourceRef
    response_raw: str | None = None
    responded_at: AwareDatetime | None = None


class SurveyOption(Entity):
    label: Text


class SurveyQuestion(Entity):
    text: Text
    kind_raw: str | None = None
    required: bool | None = None
    options: list[SurveyOption] | None = None


class Survey(Announcement):
    questions: list[SurveyQuestion] | None = None
    availability: Period | None = None


class SurveyAnswer(Entity):
    question: SourceRef
    text: str | None = None
    selected_options: list[SourceRef] | None = None


class SurveyResponse(Entity):
    survey: SourceRef
    account: SourceRef | None = None
    answers: list[SurveyAnswer] | None = None


class Money(Model):
    amount: Number
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class PaymentRequest(Entity):
    title: Text
    amount: Money | None = None
    due_date: date | None = None


class Payment(Entity):
    request: SourceRef | None = None
    amount: Money
    paid_at: AwareDatetime | None = None


class Device(Entity):
    name: Text
    kind_raw: str | None = None
    last_active_at: AwareDatetime | None = None


class LoginEvent(Entity):
    occurred_at: AwareDatetime
    device_description: str | None = None
    ip_address: str | None = None
    result_raw: str | None = None


class LibraryRecord(Entity):
    title: Text
    due_date: date | None = None
    description: str | None = None


class InstructionDocument(Announcement):
    version: str | None = None
