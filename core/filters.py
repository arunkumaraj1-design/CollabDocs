"""Query-string parsing. Bad values produce a 400 instead of a server error."""

import uuid
from datetime import datetime, time

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError


def text_param(params, name):
    """Free text used in a database lookup. PostgreSQL cannot compare NUL characters."""
    value = params.get(name)
    if value and "\x00" in value:
        raise ValidationError({name: "Null characters are not allowed."})
    return value


def uuid_param(params, name):
    value = params.get(name)
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationError({name: "Must be a valid UUID."})


def datetime_param(params, name, end_of_day=False):
    """Accept an ISO date or datetime. A bare date means the start or end of that day."""
    value = params.get(name)
    if not value:
        return None
    try:
        # Check the bare-date form first: parse_datetime also accepts it, as midnight.
        day = parse_date(value) if len(value) == 10 else None
        if day is not None:
            parsed = datetime.combine(day, time.max if end_of_day else time.min)
        else:
            parsed = parse_datetime(value)
    except ValueError:
        parsed = None
    if parsed is None:
        raise ValidationError({name: "Use ISO format, e.g. 2026-01-31 or 2026-01-31T10:00:00Z."})
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)


def choices_param(params, name, choices):
    """Parse a comma separated list restricted to a TextChoices class."""
    value = params.get(name)
    if not value:
        return None
    selected = [item.strip() for item in value.split(",") if item.strip()]
    invalid = sorted(set(selected) - set(choices.values))
    if invalid:
        raise ValidationError(
            {name: f"Invalid value(s): {', '.join(invalid)}. Allowed: {', '.join(choices.values)}."}
        )
    return selected


def date_range(queryset, params, field="created_at", after="created_after", before="created_before"):
    start = datetime_param(params, after)
    end = datetime_param(params, before, end_of_day=True)
    if start:
        queryset = queryset.filter(**{f"{field}__gte": start})
    if end:
        queryset = queryset.filter(**{f"{field}__lte": end})
    return queryset
