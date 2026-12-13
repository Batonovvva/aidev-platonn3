"""Persistent accounts, excursion orders and operation intents."""

from uuid import uuid4

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils.crypto import salted_hmac


class AccountManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **flags):
        if not email:
            raise ValueError("email is required")
        user = self.model(email=self.normalize_email(email).casefold(), **flags)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **flags):
        return self._create(email, password, **flags)

    def create_superuser(self, email, password, **flags):
        return self._create(email, password, **(flags | {
            "is_superuser": True, "is_staff": True, "is_active": True, "email_verified": True,
        }))


class Account(AbstractUser):
    username = None
    management_key = models.UUIDField(default=uuid4, unique=True, editable=False)
    access_epoch = models.PositiveIntegerField(default=0)
    session_epoch = models.PositiveIntegerField(default=0)
    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=False)
    verification_hash = models.CharField(max_length=128, blank=True)
    verification_expires = models.DateTimeField(null=True)
    verification_attempts = models.PositiveSmallIntegerField(default=0)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = AccountManager()


    def _get_session_auth_hash(self, secret=None):
        password_hash = super()._get_session_auth_hash(secret)
        if not self.session_epoch:
            return password_hash
        return salted_hmac("tps.account.session", f"{password_hash}:{self.session_epoch}",
                           secret=secret, algorithm="sha256").hexdigest()


class Order(models.Model):
    class Status(models.TextChoices):
        CREATED = "created", "Ожидает оплаты"
        PAYING = "paying", "Ожидает оплаты"
        PAYMENT_FAILED = "payment_failed", "Оплата не прошла"
        CHECKING = "checking", "Проверяется"
        CONFIRMED = "confirmed", "Подтверждён"
        CANCELLING = "cancelling", "Отмена проверяется"
        CANCELLED = "cancelled", "Отменён"
        REFUNDING = "refunding", "Возврат проверяется"
        REFUNDED = "refunded", "Возврат выполнен"

    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    owner = models.ForeignKey(Account, on_delete=models.PROTECT)
    checkout_key = models.UUIDField(editable=False)
    checkout_fingerprint = models.CharField(max_length=64)
    title = models.CharField(max_length=250)
    starts_at = models.DateTimeField()
    starts_at_offset_minutes = models.SmallIntegerField(default=0)
    excursion_ref = models.CharField(max_length=250)
    session_ref = models.CharField(max_length=250)
    participants = models.JSONField()
    status = models.CharField(max_length=20, choices=Status, default=Status.CREATED)
    total_minor = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    rules_version = models.CharField(max_length=100)
    consent_at = models.DateTimeField()
    number = models.CharField(max_length=36, unique=True, null=True)
    refund_minor = models.PositiveBigIntegerField(null=True)
    cancellation_confirmation = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "checkout_key"], name="unique_owner_checkout"),
        ]


class Operation(models.Model):
    class Kind(models.TextChoices):
        PAYMENT = "payment"
        BOOKING = "booking"
        CANCELLATION = "cancellation"
        REFUND = "refund"

    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="operations")
    kind = models.CharField(max_length=12, choices=Kind)
    request = models.JSONField()
    status = models.CharField(max_length=12, default="pending")
    payment_url = models.URLField(blank=True, max_length=500)


class OrderEvent(models.Model):
    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT)
    result = models.CharField(max_length=24)
    actor = models.CharField(max_length=16)
    operation = models.ForeignKey(Operation, null=True, on_delete=models.PROTECT)
    occurred_at = models.DateTimeField()
    notice = models.CharField(max_length=16, blank=True)
    sent_at = models.DateTimeField(null=True)


class Idea(models.Model):
    """Stored idea and the fields allowed in its published presentation."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        PUBLISHED = "published", "Опубликована"
        WITHDRAWN = "withdrawn", "Снята"
        BLOCKED = "blocked", "Заблокирована"

    slug = models.SlugField(max_length=100, unique=True)
    author = models.ForeignKey(Account, on_delete=models.PROTECT)
    editorial = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    author_name = models.CharField(max_length=100)
    author_verified_guide = models.BooleanField(default=False)
    title = models.CharField(max_length=250)
    description = models.TextField()
    destination = models.CharField(max_length=100)
    season = models.CharField(max_length=30)
    duration_days = models.PositiveSmallIntegerField()
    theme = models.CharField(max_length=100)
    itinerary = models.JSONField(default=list)
    images = models.JSONField(default=list)
    budget_minor = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    search_parameters = models.JSONField(default=dict)
    updated_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status, default=Status.DRAFT)


class StaffAuthenticator(models.Model):
    """Second-factor credential and replay protection for a loopback account."""

    account = models.OneToOneField(Account, on_delete=models.CASCADE)
    secret = models.CharField(max_length=128)
    last_counter = models.BigIntegerField(default=-1)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    blocked_until = models.DateTimeField(null=True)


class IdeaWork(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", "Черновик"
        PENDING = "pending", "На модерации"
        REJECTED = "rejected", "Отклонена"

    idea = models.OneToOneField(Idea, on_delete=models.CASCADE, related_name="work")
    state = models.CharField(max_length=12, choices=State, default=State.DRAFT)
    content = models.JSONField()
    reason = models.TextField(blank=True)


class IdeaImage(models.Model):
    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    idea = models.ForeignKey(Idea, on_delete=models.PROTECT)
    mime = models.CharField(max_length=20)
    content = models.BinaryField()


class PublicationEvent(models.Model):
    key = models.UUIDField(default=uuid4, unique=True, editable=False)
    actor = models.ForeignKey(Account, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    object_key = models.CharField(max_length=100)
    result = models.CharField(max_length=20)
    occurred_at = models.DateTimeField(auto_now_add=True)
