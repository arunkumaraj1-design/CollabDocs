from rest_framework.exceptions import ValidationError

from .models import Document

Status = Document.Status

ALLOWED_TRANSITIONS = {
    Status.DRAFT: {Status.PUBLISHED, Status.ARCHIVED},
    Status.PUBLISHED: {Status.DRAFT, Status.ARCHIVED},
    Status.ARCHIVED: {Status.DRAFT},
}


def check_status_transition(current, new):
    if new != current and new not in ALLOWED_TRANSITIONS[current]:
        raise ValidationError({"status": f"Cannot change status from '{current}' to '{new}'."})
