from workspaces.access import member_workspace_ids

from .models import Document


def accessible_documents(user):
    """Documents in active workspaces the user belongs to."""
    return Document.objects.filter(workspace_id__in=member_workspace_ids(user))
