import argostranslate.package
from django.core.management.base import BaseCommand, CommandError


def find_packages(codes: list[str], packages: list) -> list:
    """Look up packages by "<from>_<to>" codes, e.g. "ar_en"."""
    by_code = {
        f"{package.from_code}_{package.to_code}": package for package in packages
    }
    if missing := [code for code in codes if code not in by_code]:
        raise CommandError(
            f"Unknown language package(s): {', '.join(missing)}. "
            'Expected "<from language>_<to language>" in ISO 639 format, e.g. "ar_en".'
        )
    return [by_code[code] for code in codes]


def format_package(package) -> str:
    return f"{package.from_code}_{package.to_code}: {package.from_name} ➜ {package.to_name}"


class Command(BaseCommand):
    help = "Install Argos Translate language packages for machine translation of submissions"

    def add_arguments(self, parser):
        parser.add_argument(
            "languages",
            nargs="*",
            help='Language packages to install in the format "<from language>_<to language>" '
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
            dest="install_all",
            help="Install all available language packages (uses a lot of disk space)",
        )
        parser.add_argument(
            "--select",
            action="store_true",
            help="Interactively select packages from a numbered list",
        )

    def handle(
        self, *args, languages, interactive, install_all, select, verbosity, **options
    ):
        if sum([bool(languages), install_all, select]) != 1:
            raise CommandError(
                "Specify either language packages, --all or --select (only one)."
            )

        argostranslate.package.update_package_index()
        available = argostranslate.package.get_available_packages()

        if install_all:
            packages = available
        elif select:
            packages = self.select_packages(available)
        else:
            packages = find_packages(languages, available)

        installed = {
            (package.from_code, package.to_code)
            for package in argostranslate.package.get_installed_packages()
        }
        pending = [p for p in packages if (p.from_code, p.to_code) not in installed]

        if already := len(packages) - len(pending):
            self.stdout.write(f"{already} package(s) already installed.")
        if not pending:
            return

        if verbosity > 1 or interactive:
            self.stdout.write("The following package(s) will be installed:")
            for package in pending:
                self.stdout.write(f"  {format_package(package)}")

        if interactive and input("Continue (y/N)? ").lower() not in ("y", "yes"):
            self.stdout.write("Installation cancelled.")
            return

        for package in pending:
            if verbosity > 1:
                self.stdout.write(f"Installing {format_package(package)}")
            argostranslate.package.install_from_path(package.download())

        self.stdout.write(self.style.SUCCESS(f"{len(pending)} package(s) installed."))

    def select_packages(self, available: list) -> list:
        for i, package in enumerate(available, start=1):
            self.stdout.write(f"{i}. {format_package(package)}")
        selection = input("\nEnter package numbers (comma-separated) to install: ")
        try:
            return [available[int(i) - 1] for i in selection.split(",") if i.strip()]
        except (ValueError, IndexError) as err:
            raise CommandError("Invalid package selection.") from err
