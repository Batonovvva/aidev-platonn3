"""Provision a test TOTP credential for an existing verified account."""

from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from pyotp import TOTP, random_base32

from backend.web.models import Account, StaffAuthenticator
from backend.web.publication import record
from backend.web.staff_auth import ADMIN, EDITOR


class Command(BaseCommand):
    help = "Подготовить TOTP для подтверждённой учебной учётной записи в домене example.test"

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--bootstrap", choices=(ADMIN, EDITOR))

    def handle(self, *args, **options):
        email = options["email"].strip().casefold()
        if not email.endswith("@example.test"):
            raise CommandError("Используйте учебный адрес example.test")
        with transaction.atomic():
            account = Account.objects.filter(email=email, email_verified=True, is_active=True).first()
            if account is None:
                raise CommandError("Сначала подтвердите адрес этой учётной записи")
            if options["bootstrap"]:
                group, _ = Group.objects.get_or_create(name=options["bootstrap"])
                if not account.groups.filter(pk=group.pk).exists():
                    account.groups.add(group)
                    account.access_epoch += 1
                    account.save(update_fields=["access_epoch"])
                    record(account, "bootstrap_role", account.management_key.hex, "updated")
            credential, created = StaffAuthenticator.objects.get_or_create(
                account=account, defaults={"secret": random_base32()},
            )
            if created:
                record(account, "provision_totp", account.management_key.hex, "created")
        if not created:
            self.stdout.write("TOTP для этой записи уже настроен")
            return
        self.stdout.write(TOTP(credential.secret).provisioning_uri(email, issuer_name="TPS test"))
