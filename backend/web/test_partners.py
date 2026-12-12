"""Loopback HTTP test partners for the Avia demo; no external services."""

import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from time import sleep
from urllib.parse import parse_qs, urlsplit

from django.utils.html import format_html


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


def configuration(port):
    address = f"http://127.0.0.1:{port}"
    return tuple({
        "code": code,
        "name": partner["name"],
        "schema": partner["schema"],
        "search_url": f"{address}/{code}/search",
        "quote_url": f"{address}/{code}/quote" if partner["can_quote"] else None,
        "booking_url": f"http://localhost:{port}/{code}/book",
        "timeout_seconds": 2,
    } for code, partner in PARTNERS.items())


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
        parts = urlsplit(self.path).path.strip("/").split("/")
        if len(parts) != 2 or parts[0] not in PARTNERS or parts[1] not in {"search", "quote"}:
            self.send_json(404, {})
            return
        code, action = parts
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
            if action == "search":
                self.search(code, values)
            elif scenario == "sold-out" and code == "alpha":
                self.send_json(200, {"available": False})
            else:
                changed = scenario == "changed-price" and code == "alpha"
                self.send_json(200, {"available": True, "flight": sample_offer(
                    code, values["ref"], changed=changed,
                )})
        except (KeyError, TypeError, ValueError):
            self.send_json(400, {})

    def search(self, code, values):
        cities = tuple(CITIES.get(values[field].casefold()) for field in ("origin", "destination"))
        rows = []
        if cities == ("SVX", "IST"):
            ref = "|".join(str(values[field]) for field in ("departure", "return_date", "travelers", "cabin"))
            rows.append(sample_offer(code, ref))
        self.send_json(200, {"results" if code == "beta" else "flights": rows})

    def do_GET(self):
        parsed = urlsplit(self.path)
        parts = parsed.path.strip("/").split("/")
        query = parse_qs(parsed.query)
        if (len(parts) != 2 or parts[0] not in PARTNERS or parts[1] != "book"
                or set(query) != {"ref"} or len(query["ref"]) != 1):
            self.send_error(404)
            return
        code = parts[0]
        body = str(format_html(
            '<!doctype html><html lang="ru"><meta charset="utf-8"><title>{}</title>'
            '<h1>{}</h1><p>Учебная страница партнёра</p><p>{}</p></html>',
            PARTNERS[code]["name"], PARTNERS[code]["name"], SAMPLES[code][0],
        )).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PARTNER_PORT)
    parser.add_argument("--scenario", choices=(
        "normal", "partial", "unavailable", "slow", "timeout", "changed-price", "sold-out",
    ), default="normal")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), TestPartnerHandler) as server:
        server.scenario = args.scenario
        print(f"Учебные партнёры: http://127.0.0.1:{args.port} ({args.scenario})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
