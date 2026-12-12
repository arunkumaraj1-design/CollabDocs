from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "CollabDocs"

    def ready(self):
        # Importing the module connects the @receiver-decorated signal handlers.
        from . import signals  # noqa: F401
