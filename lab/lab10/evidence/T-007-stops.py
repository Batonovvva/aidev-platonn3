"""Regression diagnostic: exact stations must not resolve to a different mode."""

from backend.web.ground_demo import trip_results


CRITERIA = {"departure": "2027-01-30", "travelers": 2}
UPDATED = "2027-01-29T10:40:00Z"


def results(origin, destination):
    params = CRITERIA | {"origin": origin, "destination": destination}
    return [
        trip["transport"]
        for source in ("alpha", "beta")
        for trip in trip_results(source, params, UPDATED)
    ]


assert results("Екатеринбург", "Казань") == ["train", "bus"]
assert results("Екатеринбург-Пассажирский", "Казань-Пассажирская") == ["train"], (
    "railway stations must not return a bus serving different stops"
)
assert results("Южный автовокзал", "Казань, Центральный автовокзал") == ["bus"]
assert results("Екатеринбург-Пассажирский", "Казань") == ["train"]
assert results("Екатеринбург-Пассажирский", "Казань, Центральный автовокзал") == []
print("City, exact station, exact bus stops, mixed and incompatible terminal queries passed.")
