"""Loopback HTTP test partners for the metasearch and excursion demos; no external services."""

import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from time import sleep
from urllib.parse import parse_qs, urlsplit

from django.utils.html import format_html

from backend.web.excursion_demo import demo_excursions
from backend.web.ground_demo import trip_offer, trip_results
from backend.web.hotel_demo import hotel_offer, hotel_results
from backend.web.order_demo import OrderDemo, WRITE_ROUTES
from backend.web.tour_demo import tour_offer, tour_results


PARTNER_PORT = 8765
DEMO_TIME = datetime.fromisoformat("2027-01-30T14:10:00+03:00")
DEMO_RATE = {
    "eur_in_rub": "102.4",
    "source": "Учебный снимок",
    "published_at": "2027-01-30T13:40:00+03:00",
    "expires_at": "2027-01-30T23:59:00+03:00",
}
PARTNERS = {
    "ticket": {"name": "Билетик", "schema": "alpha", "can_quote": True},
    "beta": {"name": "АвиаПартнёр", "schema": "beta", "can_quote": False},
    "alpha": {"name": "Турсвод", "schema": "alpha", "can_quote": True},
}
CITIES = {
    "екатеринбург": "SVX", "стамбул": "IST",
    "svx": "SVX", "ist": "IST",
}
SAMPLES = {
    "ticket": ("PC 514", "Pegasus", "без багажа", 370, 1_590_000, "12:58", "KZN"),
    "beta": ("SU 2148 + TK 416", "Аэрофлот", "ручная кладь", 330, 1_840_000, "14:02", "SVO"),
    "alpha": ("TK 440", "Turkish", "23 кг", 220, 2_090_000, "13:47", None),
}


DEMO_SOURCES = {
    "avia": PARTNERS,
    "hotels": {code: PARTNERS[code] for code in ("beta", "alpha")},
    "ground": {
        "alpha": {"name": "Партнёр поездов", "schema": "alpha", "can_quote": True},
        "beta": {"name": "Партнёр автобусов", "schema": "beta", "can_quote": False},
    },
    "tours": {
        "alpha": {"name": "Партнёр туров A", "schema": "alpha", "can_quote": True},
        "beta": {"name": "Партнёр туров B", "schema": "beta", "can_quote": False},
    },
}


DEMO_RESULTS = {
    "hotels": ("hotels", hotel_results),
    "ground": ("trips", trip_results),
    "tours": ("tours", tour_results),
}
DEMO_OFFERS = {"hotels": hotel_offer, "ground": trip_offer, "tours": tour_offer}


def configuration(port, *, section="avia"):
    prefix = "" if section == "avia" else f"/{section}"
    address = f"http://127.0.0.1:{port}"
    return tuple({
        "code": code,
        "name": partner["name"],
        "schema": partner["schema"],
        "search_url": f"{address}{prefix}/{code}/search",
        "quote_url": f"{address}{prefix}/{code}/quote" if partner["can_quote"] else None,
        "booking_url": f"http://localhost:{port}{prefix}/{code}/book",
        "timeout_seconds": 2,
    } for code, partner in DEMO_SOURCES[section].items())


def segment(carrier, number, origin, destination, depart, arrive):
    return {
        "carrier": carrier, "flight": number, "departure_airport": origin,
        "arrival_airport": destination, "departure_at": depart, "arrival_at": arrive,
    }


def itinerary(code, departure, back):
    number, carrier, _, _, _, _, via = SAMPLES[code]
    if via is None:
        segments = [segment(carrier, number, "SVX", "IST",
                            f"{departure}T10:25:00+05:00", f"{departure}T12:05:00+03:00")]
    else:
        first, _, next_number = number.partition(" + ")
        arrival = "12:40" if code == "beta" else "13:20"
        segments = [
            segment(carrier, first, "SVX", via,
                    f"{departure}T09:10:00+05:00", f"{departure}T09:45:00+03:00"),
            segment("Turkish" if code == "beta" else carrier, next_number or first, via, "IST",
                    f"{departure}T10:45:00+03:00", f"{departure}T{arrival}:00+03:00"),
        ]
    if back:
        segments.append(segment(carrier, number, "IST", "SVX",
                                f"{back}T18:25:00+03:00", f"{back}T23:40:00+05:00"))
    return segments


def sample_offer(code, ref, *, changed=False):
    departure, back, travelers, cabin = ref.split("|")
    group = int(travelers)
    number, _, baggage, minutes, base, updated, via = SAMPLES[code]
    charges = []
    if code == "alpha":
        if changed:
            base = 2_155_000
        charges = [
            {"label": "Сервисный сбор", "amount_minor": group * 80_000, "mandatory": True},
            {"label": "Выбор места", "amount_minor": 80_000, "mandatory": False},
        ]
    money = {"amount_minor": group * base, "currency": "RUB", "charges": charges}
    fields = {
        "title": number, "segments": itinerary(code, departure, back),
        "baggage": "" if baggage == "без багажа" else baggage, "stopovers": int(via is not None),
        "duration_minutes": minutes, "fare": "Бизнес" if cabin == "business" else "Эконом",
        "cancellation": "Возврат билета не разрешён",
        "updated_at": f"2027-01-30T{updated}:00+03:00",
    }
    if code == "beta":
        return fields | {"code": ref, "cost": money}
    return fields | money | {"ref": ref}


class TestPartnerHandler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        path = urlsplit(self.path).path.rstrip("/")
        if path in WRITE_ROUTES or path == "/supplier/quote" or path.startswith("/payment/"):
            self.order_post(path)
            return
        section, code, action = self.endpoint(path)
        if action not in {"search", "quote"}:
            self.send_json(404, {})
            return
        scenario = self.server.scenario
        if scenario == "unavailable" or (scenario == "partial" and code == "beta"):
            self.send_json(503, {})
            return
        if scenario == "slow" and code == "beta":
            sleep(1)
        if scenario == "timeout" and code == "beta":
            sleep(3)
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 16_384)
            values = json.loads(self.rfile.read(length))
            if action == "search" and section in DEMO_RESULTS:
                key, results = DEMO_RESULTS[section]
                self.send_json(200, {key: results(code, values, DEMO_TIME.isoformat())})
            elif action == "search":
                self.search(code, values)
            elif scenario == "sold-out" and code == "alpha":
                self.send_json(200, {"available": False})
            else:
                changed = scenario == "changed-price" and code == "alpha"
                if section == "tours" and scenario == "changed-category" and code == "alpha":
                    offer = tour_offer(code, values["ref"], DEMO_TIME.isoformat(), changed_category=True)
                    self.send_json(200, {"available": True, "offer": offer})
                elif section in DEMO_OFFERS:
                    offer = DEMO_OFFERS[section](code, values["ref"], DEMO_TIME.isoformat(), changed=changed)
                    self.send_json(200, {"available": True, "offer": offer})
                else:
                    self.send_json(200, {"available": True, "flight": sample_offer(
                        code, values["ref"], changed=changed,
                    )})
        except (KeyError, OverflowError, TypeError, ValueError):
            self.send_json(400, {})

    def order_post(self, path):
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 16_384)
            raw = self.rfile.read(length)
            if path.startswith("/payment/"):
                key = path.removeprefix("/payment/")
                result = parse_qs(raw.decode()).get("result", [""])[0]
                if not self.server.order_demo.settle(key, result):
                    self.send_error(404)
                    return
                self.send_response(303)
                self.send_header("Location", f"/payment/{key}")
                self.end_headers()
                return
            status, payload = self.server.order_demo.post(path, json.loads(raw))
            self.send_json(status, payload)
        except (KeyError, TypeError, ValueError):
            self.send_json(400, {})
        except OSError:
            self.send_json(503, {})

    def demo_payment(self, key):
        status, body = self.server.order_demo.payment_page(key)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def search(self, code, values):
        cities = tuple(CITIES.get(values[field].casefold()) for field in ("origin", "destination"))
        rows = []
        if cities == ("SVX", "IST"):
            ref = "|".join(str(values[field]) for field in ("departure", "return_date", "travelers", "cabin"))
            rows.append(sample_offer(code, ref))
        self.send_json(200, {"results" if code == "beta" else "flights": rows})

    @staticmethod
    def endpoint(path):
        parts = path.strip("/").split("/")
        section = "avia"
        if len(parts) == 3:
            section, *parts = parts
        if len(parts) != 2 or parts[0] not in DEMO_SOURCES.get(section, {}):
            return None, None, None
        return section, parts[0], parts[1]

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/")
        if path == "/catalog" or path.startswith("/catalog/"):
            self.excursion_catalogue(path)
            return
        if path.startswith("/payment/"):
            self.demo_payment(path.removeprefix("/payment/"))
            return
        if path.rpartition("/")[0] in WRITE_ROUTES:
            status, payload = self.server.order_demo.get(path)
            self.send_json(status, payload)
            return
        section, code, action = self.endpoint(parsed.path)
        query = parse_qs(parsed.query)
        if action != "book" or set(query) != {"ref"} or len(query["ref"]) != 1:
            self.send_error(404)
            return
        if section == "tours":
            try:
                offer = tour_offer(code, query["ref"][0], DEMO_TIME.isoformat())
            except (KeyError, OverflowError, ValueError):
                self.send_error(404)
                return
            summary = format_html(
                '{} · {} · Путешественники: {}', offer["title"], offer["start_date"], offer["travelers"],
            )
        elif section == "ground":
            ref = query["ref"][0]
            try:
                offer = trip_offer(code, ref, DEMO_TIME.isoformat())
            except (KeyError, OverflowError, ValueError):
                self.send_error(404)
                return
            departure, travelers = ref.split("|")
            summary = format_html(
                '{} · {} · Путешественники: {}', offer["title"], departure, travelers,
            )
        elif section == "hotels":
            ref = query["ref"][0]
            try:
                offer = hotel_offer(code, ref, DEMO_TIME.isoformat())
            except (KeyError, ValueError):
                self.send_error(404)
                return
            _, check_in, check_out, travelers, rooms = ref.split("|")
            summary = format_html(
                '{} · {} · {} — {} · Путешественники: {} · Номера: {}',
                offer["hotel"]["title"], offer["room_type"], check_in, check_out, travelers, rooms,
            )
        else:
            summary = SAMPLES[code][0]
        body = str(format_html(
            '<!doctype html><html lang="ru"><meta charset="utf-8"><title>{}</title>'
            '<h1>{}</h1><p>Учебная страница партнёра</p><p>{}</p></html>',
            DEMO_SOURCES[section][code]["name"], DEMO_SOURCES[section][code]["name"], summary,
        )).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


    def excursion_catalogue(self, path):
        if self.server.scenario == "unavailable":
            self.send_json(503, {})
            return
        rows = demo_excursions(sold_out=self.server.scenario == "sold-out")
        if path == "/catalog":
            self.send_json(200, {"excursions": rows})
            return
        row = next((item for item in rows if path == f"/catalog/{item['slug']}"), None)
        self.send_json(200 if row else 404, row or {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PARTNER_PORT)
    parser.add_argument("--mail-spool", help="Локальный файл синтетических писем JSONL")
    parser.add_argument("--scenario", choices=(
        "normal", "partial", "unavailable", "slow", "timeout", "changed-price", "changed-category", "sold-out", "booking-failed",
    ), default="normal")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), TestPartnerHandler) as server:
        server.scenario = args.scenario
        server.order_demo = OrderDemo(args.scenario, server.server_port, args.mail_spool)
        print(f"Учебные партнёры: http://127.0.0.1:{args.port} ({args.scenario})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
