"""JSON shapes for sources and the audit log. Customers are served by matching (api/match_views.py)."""

from rest_framework import serializers

from audit.models import AuditEvent
from ingestion.connectors.catalog import DEMO_TYPES, type_label
from sources.models import Source


class SourceSerializer(serializers.ModelSerializer):
    record_count = serializers.IntegerField(read_only=True)
    connector_label = serializers.SerializerMethodField()
    is_demo = serializers.SerializerMethodField()
    has_secret = serializers.SerializerMethodField()
    last_run = serializers.SerializerMethodField()

    class Meta:
        model = Source
        # Never "secret": passwords and tokens stay on the server.
        fields = ["code", "name", "category", "trust", "enabled", "last_synced_at", "record_count",
                  "connector_type", "connector_label", "is_demo", "config", "mapping", "has_secret", "last_run",
                  "sync_every_hours"]
        read_only_fields = ["code", "name", "category", "last_synced_at", "connector_type", "config", "mapping"]

    def validate_sync_every_hours(self, value):
        if value not in (0, 6, 12, 24):
            raise serializers.ValidationError("Choose off, every 6, 12 or 24 hours.")
        return value

    def get_connector_label(self, obj):
        return type_label(obj.connector_type)

    def get_is_demo(self, obj):
        return obj.connector_type in DEMO_TYPES or not obj.connector_type

    def get_has_secret(self, obj):
        return bool(obj.secret)

    def get_last_run(self, obj):
        run = obj.runs.first()
        if run is None:
            return None
        return {"status": run.status, "at": run.started_at.isoformat(), "fetched": run.fetched, "error": run.error}


class AuditEventSerializer(serializers.ModelSerializer):
    action_label = serializers.CharField(source="get_action_display")

    class Meta:
        model = AuditEvent
        fields = ["id", "at", "actor_name", "role", "action", "action_label", "target", "detail", "ip"]
