from django.core.management.base import BaseCommand
from apps.notifications.services import NotificationTemplateService


class Command(BaseCommand):
    help = 'Initialize default notification templates'

    def handle(self, *args, **options):
        self.stdout.write('Creating default notification templates...')
        
        templates = NotificationTemplateService.create_default_templates()
        
        if templates:
            self.stdout.write(
                self.style.SUCCESS(
                    f'Successfully created {len(templates)} notification templates'
                )
            )
        else:
            self.stdout.write('All notification templates already exist')
        
        self.stdout.write('Done!')