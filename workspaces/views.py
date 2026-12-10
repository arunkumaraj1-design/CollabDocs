from django.db.models import Count, Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.filters import choices_param, date_range, text_param
from documents.models import Comment, Document

from . import services
from .access import member_workspace_ids, role_subquery
from .models import Workspace, WorkspaceMember
from .permissions import IsWorkspaceAdminOrReadOnly
from .serializers import MemberRoleSerializer, WorkspaceMemberSerializer, WorkspaceSerializer

UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class WorkspaceViewSet(viewsets.ModelViewSet):
    serializer_class = WorkspaceSerializer
    permission_classes = [IsAuthenticated, IsWorkspaceAdminOrReadOnly]

    def get_queryset(self):
        user = self.request.user
        return (
            Workspace.objects.filter(id__in=member_workspace_ids(user))
            .select_related("owner")
            .annotate(
                member_count=Count("memberships", distinct=True),
                document_count=Count("documents", distinct=True),
                my_role=role_subquery(user, "pk"),
            )
            .order_by("-created_at")
        )

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        params = self.request.query_params
        search = text_param(params, "search")
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(description__icontains=search))
        return date_range(queryset, params)

    def perform_create(self, serializer):
        workspace = services.create_workspace(self.request.user, **serializer.validated_data)
        serializer.instance = self.get_queryset().get(pk=workspace.pk)

    def perform_update(self, serializer):
        services.update_workspace(serializer.instance, self.request.user, serializer.validated_data)

    def perform_destroy(self, instance):
        services.deactivate_workspace(instance, self.request.user)

    @action(detail=True, methods=["get", "post"])
    def members(self, request, pk=None):
        workspace = self.get_object()
        if request.method == "POST":
            serializer = WorkspaceMemberSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            member = services.add_member(workspace, request.user, **serializer.validated_data)
            return Response(WorkspaceMemberSerializer(member).data, status=status.HTTP_201_CREATED)

        members = WorkspaceMember.objects.filter(workspace=workspace).select_related("user", "workspace")
        roles = choices_param(request.query_params, "role", WorkspaceMember.Role)
        if roles:
            members = members.filter(role__in=roles)
        search = text_param(request.query_params, "search")
        if search:
            members = members.filter(user__username__icontains=search)
        page = self.paginate_queryset(members.order_by("joined_at"))
        return self.get_paginated_response(WorkspaceMemberSerializer(page, many=True).data)

    @action(
        detail=True,
        methods=["put", "patch", "delete"],
        url_path=rf"members/(?P<user_id>{UUID_PATTERN})",
        url_name="member-detail",
    )
    def member_detail(self, request, pk=None, user_id=None):
        workspace = self.get_object()
        try:
            member = WorkspaceMember.objects.select_related("user", "workspace").get(
                workspace=workspace, user_id=user_id
            )
        except WorkspaceMember.DoesNotExist:
            raise NotFound("This user is not a member of the workspace.")

        if request.method == "DELETE":
            services.remove_member(member, request.user)
            return Response(status=status.HTTP_204_NO_CONTENT)

        serializer = MemberRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        member = services.change_member_role(member, request.user, serializer.validated_data["role"])
        return Response(WorkspaceMemberSerializer(member).data)

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        workspace = self.get_object()
        documents = Document.objects.filter(workspace=workspace)
        status_counts = documents.aggregate(
            total=Count("id"),
            **{value: Count("id", filter=Q(status=value)) for value in Document.Status.values},
        )
        role_rows = (
            WorkspaceMember.objects.filter(workspace=workspace)
            .values("role")
            .annotate(count=Count("id"))
            .order_by()
        )
        members_by_role = {role: 0 for role in WorkspaceMember.Role.values}
        members_by_role.update({row["role"]: row["count"] for row in role_rows})
        top_authors = (
            documents.values("created_by__username")
            .annotate(documents=Count("id"))
            .order_by("-documents", "created_by__username")[:5]
        )
        comments = Comment.objects.filter(document__workspace=workspace).aggregate(total=Count("id"))
        return Response(
            {
                "workspace_id": workspace.pk,
                "documents": status_counts,
                "members": {"total": sum(members_by_role.values()), "by_role": members_by_role},
                "comments": comments["total"],
                "top_authors": [
                    {"username": row["created_by__username"], "documents": row["documents"]}
                    for row in top_authors
                ],
            }
        )
