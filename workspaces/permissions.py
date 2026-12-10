from rest_framework.permissions import SAFE_METHODS, BasePermission

from .access import ADMIN, role_in


class IsWorkspaceAdminOrReadOnly(BasePermission):
    """Members may read; only admins may change a workspace or its membership.

    Non-members never get this far: the queryset hides the workspace from them (404).
    """

    message = "Only workspace admins can perform this action."

    def has_object_permission(self, request, view, obj):
        role = role_in(request.user, obj.pk)
        if request.method in SAFE_METHODS:
            return role is not None
        return role == ADMIN
