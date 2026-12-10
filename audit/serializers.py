from rest_framework import serializers

from accounts.serializers import UserSummarySerializer

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor = UserSummarySerializer(read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "actor", "action", "model_name", "object_id", "workspace", "timestamp", "details"]
        read_only_fields = fields
