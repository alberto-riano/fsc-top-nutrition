from django.apps import AppConfig


class AgendaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'agenda'
    verbose_name = 'Agenda'

    def ready(self):
        from . import checks  # noqa: F401  (registra la comprobación de la clave)
