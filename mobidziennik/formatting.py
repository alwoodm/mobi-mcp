from .models import Grade


def format_grades(grades: list[Grade]) -> str:
    """Present source details without inventing missing descriptions."""
    subjects: dict[str, dict[str, list[Grade]]] = {}
    for grade in grades:
        subjects.setdefault(grade.subject, {}).setdefault(grade.context, []).append(grade)
    if not subjects:
        return "Brak ocen w pobranym widoku."
    lines: list[str] = []
    for subject, contexts in subjects.items():
        lines.extend([subject.upper(), "─" * len(subject)])
        for context, records in contexts.items():
            if context:
                lines.extend([context, ""])
            for grade in records:
                status = " (anulowana / przekreślona)" if grade.is_struck_through else ""
                description = grade.description
                lines.extend(
                    [
                        f"  Ocena: {grade.display_value}{status}",
                        f"  Waga: {grade.weight_label or 'brak danych'}",
                        f"  Opis: {description or 'brak opisu'}",
                        "",
                    ]
                )
                if grade.category:
                    lines.insert(len(lines) - 1, f"  Kategoria: {grade.category}")
                if grade.comment:
                    lines.insert(len(lines) - 1, f"  Komentarz: {grade.comment}")
        lines.append("")
    return "\n".join(lines).rstrip()
