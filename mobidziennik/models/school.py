from .common import DateRange, Entity, NamedRef, SourceRef, Text


class School(Entity):
    name: Text
    timezone: str = 'Europe/Warsaw'
    address: str | None = None


class Person(Entity):
    display_name: Text
    role_raw: str | None = None


class Account(Entity):
    role_raw: str | None = None
    school: NamedRef | None = None
    people: list[NamedRef] | None = None


class SchoolYear(Entity):
    label: Text
    dates: DateRange | None = None


class Term(Entity):
    label: Text
    school_year: SourceRef | None = None
    dates: DateRange | None = None


class Subject(Entity):
    name: Text
    code: str | None = None


class SchoolClass(Entity):
    name: Text
    school_year: SourceRef | None = None
    homeroom_teacher: NamedRef | None = None


class Course(Entity):
    subject: NamedRef
    school_class: NamedRef | None = None
    group_name: str | None = None
    teachers: list[NamedRef] | None = None
