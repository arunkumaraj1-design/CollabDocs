from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    name = "documents"

    def ready(self):
        # Importing the module registers the receivers.
        from . import signals  # noqa: F401
