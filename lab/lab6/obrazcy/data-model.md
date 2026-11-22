# Модель данных: «Куда поехать»
<!-- ОБРАЗЕЦ. В вашем репозитории — docs/data-model.md (или раздел spec.md).
     Строится из СЛОВАРЯ vision.md: каждая сущность словаря — здесь; каждое поле — из ФТ.
     Логическая модель (что храним) → физическая (как именно; зависит от ADR-002). -->

## 1. Логическая модель
```mermaid
erDiagram
  DEPARTURE_CITY ||--o{ FLIGHT : "вылет из"
  DESTINATION ||--o{ FLIGHT : "прилёт в"
  DESTINATION ||--|| CLIMATE : "имеет"
  DESTINATION {
    string id PK "постоянный слаг: antalya"
    string status "published | draft | retired"
    string city
    string country
    string type "beach | mountains | city | nature"
    string summary
    string description
    int daily_cost_per_person "₽ в день на человека"
    string visa "none | on_arrival | e_visa | required"
    string entry_requirements "может быть пустым"
    json photo "превью, полное, автор, лицензия"
  }
  FLIGHT {
    string departure_city FK
    string destination_id FK
    int flight_cost_per_person "₽ туда-обратно"
    int flight_minutes "в одну сторону"
    bool direct_flight
  }
  CLIMATE {
    int air_temp_12 "°C, январь…декабрь"
    int rain_mm_12 "мм, январь…декабрь"
  }
  DEPARTURE_CITY {
    string name PK "10 городов (ФТ-4)"
  }
```

| Сущность (словарь) | Хранится? | Откуда поля | Где используется |
|---|---|---|---|
| Направление | да | ФТ-10, ФТ-11, БП-3 | подбор, карточка |
| Перелёт | да | ФТ-2, ФТ-7, ФТ-10 | подбор, расчёт |
| Климат | да, внутри направления | ФТ-6, ФТ-12, ФТ-13 | сортировка «по погоде», карточка |
| Город вылета | справочник в коде | ФТ-4 | форма |
| Запрос подбора | **нет** — параметры запроса | ФТ-1, ФТ-8 | `GET /search` |
| Поездка | **нет** — вычисляется: (перелёт + расход в день × дни) × люди | БП-1, ФТ-14 | результат подбора, карточка |

## 2. Физическая модель (по ADR-002 — JSON)
- `data/catalog/destinations.json` → `{"destinations": [ … ]}`; климат — поле `climate: {air_temp: [12], rain_mm: [12]}`.
- `data/catalog/flights.json` → `{"flights": [ … ]}`; пара «город — направление» уникальна.
- Ключ направления — `id`, не меняется после публикации.

## 3. Если понадобится БД (ADR-002, «когда пересматриваем»)
```sql
CREATE TABLE destinations (id text PRIMARY KEY, status text NOT NULL CHECK (status IN ('published','draft','retired')),
  city text NOT NULL, country text NOT NULL, type text NOT NULL, daily_cost_per_person int NOT NULL CHECK (daily_cost_per_person > 0),
  visa text NOT NULL, summary text, description text, entry_requirements text, photo jsonb);
CREATE TABLE flights (departure_city text NOT NULL, destination_id text NOT NULL REFERENCES destinations(id),
  flight_cost_per_person int NOT NULL, flight_minutes int NOT NULL, direct_flight bool NOT NULL,
  PRIMARY KEY (departure_city, destination_id));
CREATE TABLE climate (destination_id text REFERENCES destinations(id), month int CHECK (month BETWEEN 1 AND 12),
  air_temp int NOT NULL, rain_mm int NOT NULL, PRIMARY KEY (destination_id, month));
```

## Проверка
- [ ] Каждая сущность словаря из `vision.md` есть здесь — или помечена «не хранится, потому что…».
- [ ] Каждое поле нужно хотя бы одному ФТ; ФТ без нужного поля — дыра.
- [ ] Ключи и связи названы; ограничения из бизнес-правил записаны (статусы, > 0).
