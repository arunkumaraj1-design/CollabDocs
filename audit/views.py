from django.db.models import Count, Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.filters import choices_param, date_range, text_param, uuid_param
from workspaces.models import WorkspaceMember

from .models import AuditLog
from .serializers import AuditLogSerializer


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Workspace admins see their workspace's history; everyone sees their own actions."""

    serializer_class = AuditLogSerializer

    def get_queryset(self):
        user = self.request.user
        admin_of = WorkspaceMember.objects.filter(
            user=user, role=WorkspaceMember.Role.ADMIN
        ).values_list("workspace_id", flat=True)
        return (
            AuditLog.objects.filter(Q(workspace_id__in=admin_of) | Q(actor=user))
            .select_related("actor", "workspace")
            .order_by("-timestamp")
        )

    def filter_queryset(self, queryset):
        if self.action == "retrieve":
            return queryset
        params = self.request.query_params
        for name, field in (("workspace", "workspace_id"), ("object_id", "object_id"), ("actor", "actor_id")):
            value = uuid_param(params, name)
            if value:
                queryset = queryset.filter(**{field: value})
        actions = choices_param(params, "action", AuditLog.Action)
        if actions:
            queryset = queryset.filter(action__in=actions)
        model_name = text_param(params, "model_name")
        if model_name:
            queryset = queryset.filter(model_name__iexact=model_name)
        return date_range(queryset, params, field="timestamp", after="since", before="until")

    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Entry counts grouped by action, honouring the same filters as the list."""
        queryset = self.filter_queryset(self.get_queryset())
        by_action = queryset.order_by().values("action").annotate(count=Count("id")).order_by("action")
        counts = {row["action"]: row["count"] for row in by_action}
        return Response({"total": sum(counts.values()), "by_action": counts})
