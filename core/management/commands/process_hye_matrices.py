from time import sleep

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from capabilities.hye.live import publish_ready_pairs


class Command(BaseCommand):
    help = "Process completed HYE A/B job pairs from their DIA-NN matrix artifacts."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--interval", type=int, default=300, help="Seconds between checks (default: %(default)s).")

    def handle(self, *args, **options):
        if options["interval"] < 1:
            raise CommandError("--interval must be positive.")
        while True:
            close_old_connections()
            published, failed = publish_ready_pairs()
            if published or failed or not options["loop"]:
                self.stdout.write(f"HYE pairs published: {published}; failed: {failed}")
            if not options["loop"]:
                if failed:
                    raise CommandError("HYE matrix analysis failed. See the job IDs and errors above.")
                return
            sleep(options["interval"])
