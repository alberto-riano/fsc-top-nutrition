from django.core.management.base import BaseCommand

from agenda.services import process_pending


class Command(BaseCommand):
    help = 'Reintenta los envíos pendientes a Google Calendar (lo lanza un timer cada minuto).'

    def handle(self, *args, **options):
        done = process_pending()
        if done:
            self.stdout.write(f'{done} envío(s) procesados')
