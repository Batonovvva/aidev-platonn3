"""Transactional authoring, moderation, access changes and audit."""

from uuid import UUID, uuid4

from django.contrib.auth.models import Group
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from backend.web.models import Account, Idea, IdeaImage, IdeaWork, PublicationEvent
from backend.web.staff_auth import GUIDE, ROLES, account_roles


class PublicationError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def record(actor, action, object_key, result):
    PublicationEvent.objects.create(actor=actor, action=action, object_key=object_key, result=result)


def account_key(value):
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def idea_for(slug, *, author=None, editorial=None):
    query = Idea.objects.select_related("work").filter(slug=slug)
    if editorial is not None:
        query = query.filter(editorial=editorial)
    if author is not None:
        query = query.filter(author=author)
    idea = query.first()
    if not idea:
        raise PublicationError(404, "Идея больше недоступна")
    return idea


def snapshot(idea):
    content = {field: getattr(idea, field) for field in (
        "title", "description", "author_name", "destination", "season", "theme", "budget_minor",
        "currency", "duration_days", "itinerary", "search_parameters", "images",
    )}
    return content | {"as_guide": idea.author_verified_guide}


def working_copy(idea):
    if idea.status == Idea.Status.BLOCKED:
        status, label = idea.status, idea.get_status_display()
    elif hasattr(idea, "work"):
        status, label = idea.work.state, idea.work.get_state_display()
    else:
        status, label = idea.status, idea.get_status_display()
    return (idea.work.content if hasattr(idea, "work") else snapshot(idea)) | {
        "slug": idea.slug, "revision": idea.revision, "status": status, "status_label": label,
        "public": idea.status == Idea.Status.PUBLISHED, "editorial": idea.editorial,
        "rejection_reason": idea.work.reason if hasattr(idea, "work") else "",
    }


def published_copy(idea):
    return snapshot(idea) | {
        "slug": idea.slug, "revision": idea.revision, "status": idea.status,
        "public": True, "editorial": idea.editorial, "rejection_reason": "",
    }


def check_revision(idea, supplied):
    if isinstance(supplied, bool) or str(supplied) != str(idea.revision):
        raise PublicationError(409, "Версия уже изменилась. Откройте её заново")


def image_links(idea, images):
    links = []
    for mime, blob in images:
        image = IdeaImage.objects.create(idea=idea, mime=mime, content=blob)
        links.append(reverse("idea_media", kwargs={"key": image.key.hex}))
    return links


def guide_allowed(actor, authoring, content):
    if content["as_guide"] and (not authoring or GUIDE not in account_roles(actor)):
        raise PublicationError(403, "Публикация от имени гида доступна проверенным гидам")


@transaction.atomic
def create_idea(actor, content, images, *, editorial=False):
    guide_allowed(actor, not editorial, content)
    idea = Idea.objects.create(
        slug=uuid4().hex, author=actor, editorial=editorial, updated_at=timezone.now(), **{
            field: content[field] for field in ("title", "author_name", "description", "destination",
                                                "season", "theme", "duration_days", "budget_minor", "currency")
        },
    )
    IdeaWork.objects.create(idea=idea, content=content | {"images": image_links(idea, images)})
    if editorial:
        record(actor, "editorial_create", idea.slug, Idea.Status.DRAFT)
    return working_copy(idea_for(idea.slug))


@transaction.atomic
def save_idea(actor, slug, revision, content, images, *, editorial=False):
    idea = idea_for(slug, author=None if editorial else actor, editorial=editorial)
    check_revision(idea, revision)
    if idea.status == Idea.Status.BLOCKED or hasattr(idea, "work") and idea.work.state == IdeaWork.State.PENDING:
        raise PublicationError(409, "Сейчас эту версию изменить нельзя")
    guide_allowed(actor, not editorial, content)
    previous = working_copy(idea)
    state = IdeaWork.State.DRAFT
    if idea.status == Idea.Status.PUBLISHED and not editorial and not hasattr(idea, "work"):
        state = IdeaWork.State.PENDING
    links = image_links(idea, images) if images else previous["images"]
    IdeaWork.objects.update_or_create(idea=idea, defaults={
        "state": state, "content": content | {"images": links}, "reason": "",
    })
    advance(idea)
    if editorial:
        record(actor, "editorial_edit", idea.slug, state)
    return working_copy(idea_for(slug))


def advance(idea, *fields):
    idea.revision += 1
    idea.save(update_fields=["revision", *fields])


@transaction.atomic
def submit_idea(actor, slug, revision):
    idea = idea_for(slug, author=actor, editorial=False)
    check_revision(idea, revision)
    if idea.status == Idea.Status.BLOCKED or not hasattr(idea, "work") or idea.work.state != IdeaWork.State.DRAFT:
        raise PublicationError(409, "На модерацию можно отправить черновик")
    guide_allowed(actor, True, idea.work.content)
    idea.work.state = IdeaWork.State.PENDING
    idea.work.save(update_fields=["state"])
    advance(idea)
    return working_copy(idea)


def publish(idea):
    values = idea.work.content.copy()
    guide = values.pop("as_guide")
    values["author_verified_guide"] = guide and GUIDE in account_roles(idea.author)
    for field, value in values.items():
        setattr(idea, field, value)
    idea.status = Idea.Status.PUBLISHED
    idea.updated_at = timezone.now()
    advance(idea, "status", "updated_at", *values)
    idea.work.delete()


@transaction.atomic
def decide(actor, slug, revision, action, reason):
    idea = idea_for(slug)
    check_revision(idea, revision)
    if idea.status == Idea.Status.BLOCKED:
        raise PublicationError(409, "Идея заблокирована")
    if action == "withdraw":
        if idea.status != Idea.Status.PUBLISHED:
            raise PublicationError(409, "Снять можно опубликованную идею")
        idea.status = Idea.Status.WITHDRAWN
        if hasattr(idea, "work") and idea.work.state == IdeaWork.State.PENDING:
            idea.work.state = IdeaWork.State.DRAFT
            idea.work.save(update_fields=["state"])
        advance(idea, "status")
    elif action == "publish":
        if not idea.editorial or not hasattr(idea, "work") or idea.work.state != IdeaWork.State.DRAFT:
            raise PublicationError(409, "Публикация требует редакционного черновика")
        publish(idea)
    elif action in {"approve", "reject"}:
        if idea.editorial or not hasattr(idea, "work") or idea.work.state != IdeaWork.State.PENDING:
            raise PublicationError(409, "На этой версии нет ожидающего решения")
        if action == "approve":
            publish(idea)
        else:
            if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000:
                raise PublicationError(400, "Укажите причину отклонения")
            idea.work.reason = reason.strip()
            idea.work.state = IdeaWork.State.REJECTED
            idea.work.save(update_fields=["reason", "state"])
            advance(idea)
    else:
        raise PublicationError(400, "Выберите решение редактора")
    data = working_copy(idea_for(slug))
    record(actor, action, idea.slug, data["status"])
    return data


@transaction.atomic
def block(actor, slug):
    idea = idea_for(slug)
    if idea.status != Idea.Status.PUBLISHED:
        raise PublicationError(409, "Блокировка доступна для публичной идеи")
    idea.status = Idea.Status.BLOCKED
    advance(idea, "status")
    record(actor, "block", idea.slug, idea.status)
    return working_copy(idea)


def account_payload(account):
    return {"key": account.management_key.hex, "email": account.email,
            "roles": sorted(account_roles(account)), "active": account.is_active}


@transaction.atomic
def change_account(actor, key, values):
    account = Account.objects.filter(management_key=account_key(key)).first()
    if account is None:
        raise PublicationError(404, "Учётная запись не найдена")
    changes = set(values) & {"roles", "active"}
    if not changes:
        raise PublicationError(400, "Выберите, какие права или доступ изменить")
    if "active" in changes and type(values["active"]) is not bool:
        raise PublicationError(400, "Укажите состояние доступа")
    if "roles" in changes:
        roles = values["roles"]
        if not isinstance(roles, list) or any(role not in ROLES for role in roles):
            raise PublicationError(400, "Укажите допустимые роли")
        previous_roles = account_roles(account)
        changed = set(roles) != previous_roles
        if changed:
            groups = [Group.objects.get_or_create(name=role)[0] for role in set(roles)]
            account.groups.remove(*account.groups.filter(name__in=ROLES))
            account.groups.add(*groups)
            if GUIDE in previous_roles and GUIDE not in roles:
                Idea.objects.filter(author=account, author_verified_guide=True).update(author_verified_guide=False)
            account.access_epoch += 1
        record(actor, "change_roles", account.management_key.hex, "updated" if changed else "unchanged")
    if "active" in changes:
        if account.is_active != values["active"]:
            account.is_active = values["active"]
            account.session_epoch += 1
        record(actor, "change_access", account.management_key.hex,
               "enabled" if account.is_active else "disabled")
    account.save(update_fields=["access_epoch", "session_epoch", "is_active"])
    return account_payload(account)


def audit_payload():
    return [
        {"operation": event.key.hex, "actor": event.actor.management_key.hex, "action": event.action,
         "object": event.object_key, "result": event.result, "occurred_at": event.occurred_at.isoformat()}
        for event in PublicationEvent.objects.select_related("actor").order_by("pk")
    ]
