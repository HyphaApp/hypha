import argostranslate.package
from django.core.management.base import BaseCommand, CommandError

from .install_languages import find_packages, format_package


class Command(BaseCommand):
    help = "Uninstall Argos Translate language packages"

    def add_arguments(self, parser):
        parser.add_argument(
            "languages",
            nargs="*",
            help='Language packages to uninstall in the format "<from language>_<to language>" '
            'using ISO 639 codes, e.g. "ar_en" (Arabic to English).',
        )
        parser.add_argument(
            "--noinput",
            "--no-input",
            action="store_false",
            dest="interactive",
            help="Do not prompt the user for confirmation",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            dest="uninstall_all",
            help="Uninstall all installed language packages",
        )

    def handle(
        self, *args, languages, interactive, uninstall_all, verbosity, **options
    ):
        if bool(languages) == uninstall_all:
            raise CommandError("Specify either language packages or --all (not both).")

        installed = argostranslate.package.get_installed_packages()
        packages = installed if uninstall_all else find_packages(languages, installed)

        if not packages:
            self.stdout.write("No packages installed.")
            return

        if verbosity > 1 or interactive:
            self.stdout.write("The following package(s) will be uninstalled:")
            for package in packages:
                self.stdout.write(f"  {format_package(package)}")

        if interactive and input("Continue (y/N)? ").lower() not in ("y", "yes"):
            self.stdout.write("Removal cancelled.")
            return

        for package in packages:
            argostranslate.package.uninstall(package)

        self.stdout.write(
            self.style.SUCCESS(f"{len(packages)} package(s) uninstalled.")
        )
