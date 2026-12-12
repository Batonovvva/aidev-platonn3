"""Reconcile local order operations and deliver saved mail outside the browser request."""

import logging
from time import sleep

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from django.db.models import Exists, OuterRef, Q

from backend.web.models import Order, OrderEvent
from backend.web.order_service import STEP_KIND, progress


LOG = logging.getLogger("tps.order")


def sweep():
    pending_mail = OrderEvent.objects.filter(order_id=OuterRef("pk"), sent_at=None).exclude(notice="")
    order_ids = list(Order.objects.filter(
        Q(status__in=STEP_KIND) | Q(Exists(pending_mail)),
    ).order_by("pk").values_list("pk", flat=True))
    for order in Order.objects.filter(pk__in=order_ids).order_by("pk"):
        progress(order)


class Command(BaseCommand):
    help = "Сверить заказы экскурсий и отправить ожидающие письма на учебном стенде"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Выполнить один проход и выйти")

    def handle(self, *args, **options):
        if options["once"]:
            sweep()
            return
        try:
            while True:
                close_old_connections()
                try:
                    sweep()
                except OperationalError:
                    LOG.warning("Временная ошибка хранилища при сверке заказов")
                sleep(2)
        except KeyboardInterrupt:
            return
