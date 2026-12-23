# EventHub

EventHub is a backend API for a simple event ticketing platform. It is built with Django, Django REST Framework, ViewSets and a DefaultRouter.
Users can browse events, reserve seats and cancel reservations.

## How to run the project

```bash
git clone https://github.com/navdeep8990/eventhub.git
cd eventhub
python -m venv venv
venv\Scripts\activate          # Windows  (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
python manage.py makemigrations
python manage.py migrate
python manage.py runserver
```

The API runs at `http://127.0.0.1:8000/api/`.
Every request is logged in the terminal by `RequestLoggingMiddleware`, for example:

```
POST /api/reservations/ - 201 - 0.05s
```

## Project structure

```
eventhub/
├── manage.py
├── eventhub/
│   ├── settings.py
│   └── urls.py
├── events/
│   ├── models.py         # Event, Reservation
│   ├── serializers.py    # EventSerializer, ReservationSerializer
│   ├── views.py          # EventViewSet, ReservationViewSet (+ cancel action)
│   ├── urls.py           # DefaultRouter
│   ├── middleware.py     # RequestLoggingMiddleware
│   └── migrations/
├── db.sqlite3
└── requirements.txt
```

## Endpoints

### Events

| Method | URL | What it does |
|---|---|---|
| GET | `/api/events/` | List all events (ordered by date) |
| GET | `/api/events/?status=upcoming` | Filter events by status (`upcoming`, `ongoing`, `completed`, `cancelled`) |
| GET | `/api/events/?venue=bangalore` | Filter events by venue (case-insensitive, partial match) |
| POST | `/api/events/` | Create an event (`available_seats` cannot exceed `total_seats`) |
| GET | `/api/events/{id}/` | Get one event, including `reservations_count` (confirmed reservations) |
| PUT / PATCH | `/api/events/{id}/` | Update an event |
| DELETE | `/api/events/{id}/` | Delete an event (and its reservations) |

### Reservations

| Method | URL | What it does |
|---|---|---|
| GET | `/api/reservations/` | List all reservations (newest first) |
| GET | `/api/reservations/?event_id=1` | Filter reservations by event |
| POST | `/api/reservations/` | Reserve seats. Checks the seat count (≥ 1), that the event is `upcoming` or `ongoing`, and that enough seats are free, then takes the seats off the event |
| GET | `/api/reservations/{id}/` | Get one reservation |
| PUT / PATCH | `/api/reservations/{id}/` | Update a reservation |
| DELETE | `/api/reservations/{id}/` | Delete a reservation |
| POST | `/api/reservations/{id}/cancel/` | Cancel a reservation and give its seats back to the event (400 if it is already cancelled) |

## Sample requests

**Create event:** `POST /api/events/`
```json
{
  "title": "PyCon India 2025",
  "venue": "NIMHANS Convention Centre, Bangalore",
  "date": "2025-09-20",
  "total_seats": 500,
  "available_seats": 500,
  "status": "upcoming"
}
```

**Reserve seats:** `POST /api/reservations/` returns `201 Created`
```json
{
  "event": 1,
  "attendee_name": "Priya Sharma",
  "attendee_email": "priya@example.com",
  "seats_reserved": 2
}
```

**Overbooking:** returns `400 Bad Request`
```json
{ "non_field_errors": ["Only 1 seat(s) available."] }
```

**Cancel:** `POST /api/reservations/1/cancel/` (no body). It returns the reservation with `"status": "cancelled"`.

## Postman screenshots

All screenshots are in the [`screenshots/`](screenshots/) folder:

- `reservation-201.png`: successful reservation (201 Created)
- `overbooking-400.png`: overbooking failure (400 Bad Request)
- `cancel-200.png`: successful cancellation

## Design decision

**Seat accounting happens in the same place as the write it depends on.**
`ReservationSerializer.create()` takes the seats off `Event.available_seats` and creates the `Reservation` in one method. The `cancel` action likewise gives the seats back and marks the reservation cancelled together.
Because of this, the event's seat count can't drift away from its reservations, and no view or client has to remember to update both.
Seat availability is checked in `validate()` before anything is written, so an overbooking attempt is rejected with a 400 and the database is left untouched.
Cancelling is a status change (`cancelled`), not a delete, so the booking history is kept and `reservations_count` only counts confirmed reservations.
In production with many people booking at once, I would wrap these writes in `transaction.atomic()` with `select_for_update()` on the event. That would stop two requests from taking the last seat at the same time.
