from django.apps import AppConfig


class CommentsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.comments'
    verbose_name = 'Discussions'

    def ready(self):
        from django.utils.module_loading import autodiscover_modules

        autodiscover_modules('comments')
