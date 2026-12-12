"""In-process test search snapshots with independent partner jobs."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from backend.web.partner import PARTNER_ERRORS, Partner


SEARCH_LIFETIME = 15 * 60
MAX_SEARCHES = 256
WORKERS = ThreadPoolExecutor(max_workers=12, thread_name_prefix="metasearch-partner")


@dataclass(frozen=True)
class Selection[Entry]:
    key: str
    partner: Partner[Entry]
    entry: Entry


@dataclass
class Source[Entry]:
    partner: Partner[Entry]
    state: str = "waiting"
    offers: tuple[Selection[Entry], ...] = ()


@dataclass
class Search[Entry]:
    owner: str
    criteria: dict
    sources: tuple[Source[Entry], ...]
    expires: float
    lock: Lock = field(default_factory=Lock)

    def selection(self, key):
        with self.lock:
            for source in self.sources:
                for choice in source.offers:
                    if choice.key == key:
                        return choice
        return None

    def snapshot(self):
        with self.lock:
            sources = [{"name": source.partner.name, "state": source.state} for source in self.sources]
            offers = tuple(choice for source in self.sources for choice in source.offers)
        return sources, offers


def presentation_state(sources, offers):
    states = {source["state"] for source in sources}
    if "waiting" in states:
        return ("partial" if len(states) > 1 else "loading"), None
    if "ready" not in states:
        return "unavailable", "Партнёры временно недоступны. Попробуйте ещё раз через минуту"
    if offers:
        return "ready", None
    return "empty", (
        "Ничего не найдено. Попробуйте изменить даты, направление, "
        "число путешественников или фильтры"
    )


def populate(search, source):
    try:
        choices = tuple(
            Selection(token_urlsafe(18), source.partner, entry)
            for entry in source.partner.search(search.criteria)
        )
        state = "ready"
    except PARTNER_ERRORS:
        choices, state = (), "unavailable"
    with search.lock:
        source.offers = choices
        source.state = state


class SearchStore[Entry]:
    def __init__(self):
        self.searches: dict[str, Search[Entry]] = {}
        self.lock = Lock()

    def start(self, owner, criteria, partners):
        now = monotonic()
        key = token_urlsafe(18)
        search = Search(
            owner, criteria, tuple(Source(partner) for partner in partners),
            now + SEARCH_LIFETIME,
        )
        with self.lock:
            for expired in [key for key, current in self.searches.items() if current.expires <= now]:
                del self.searches[expired]
            if len(self.searches) >= MAX_SEARCHES:
                return None
            self.searches[key] = search
            for source in search.sources:
                WORKERS.submit(populate, search, source)
        return key

    def get(self, owner, key):
        with self.lock:
            search = self.searches.get(key)
            if search and search.owner == owner and search.expires > monotonic():
                return search
            return None
