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
│   ├── exceptions.py     # JSON safety net for unexpected errors
│   ├── tests.py          # validation and error-handling tests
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
| PUT / PATCH | `/api/events/{id}/` | Update an event. PATCH keeps the fields you leave out, and `total_seats` can't drop below the seats already reserved |
| DELETE | `/api/events/{id}/` | Delete an event (and its reservations) |

### Reservations

| Method | URL | What it does |
|---|---|---|
| GET | `/api/reservations/` | List all reservations (newest first) |
| GET | `/api/reservations/?event_id=1` | Filter reservations by event |
| POST | `/api/reservations/` | Reserve seats. Checks the seat count (≥ 1), that the event is `upcoming` or `ongoing`, and that enough seats are free, then takes the seats off the event |
| GET | `/api/reservations/{id}/` | Get one reservation |
| PUT / PATCH | `/api/reservations/{id}/` | Update a reservation. The event's seats are adjusted for the change, and a cancelled reservation can't be edited |
| DELETE | `/api/reservations/{id}/` | Delete a reservation. A confirmed one gives its seats back to the event |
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

## Error handling

Bad input always gets a JSON error with the right status code, never an HTML error page.

| Status | When | Example body |
|---|---|---|
| **400** | Malformed JSON | `{"detail": "JSON parse error - ..."}` |
| **400** | The body is not a JSON object (e.g. a list) | `{"non_field_errors": ["Invalid data. Expected a dictionary, but got list."]}` |
| **400** | Required fields are missing (every one is listed) | `{"event": ["This field is required."], "seats_reserved": [...]}` |
| **400** | A field has the wrong type or format: `seats_reserved: "abc"`, a bad email or date, or an unknown `status` | `{"attendee_email": ["Enter a valid email address."]}` |
| **400** | `event` in the body is not an ID, or no event has that ID | `{"event": ["Invalid pk \"999\" - object does not exist."]}` |
| **400** | `?event_id=` is not a positive integer | `{"event_id": ["event_id must be a positive integer."]}` |
| **400** | `?status=` is not one of `upcoming`, `ongoing`, `completed`, `cancelled` | `{"status": ["Invalid status. Allowed values: ..."]}` |
| **400** | Fewer than 1 seat, more seats than are free, or an event that isn't `upcoming` or `ongoing` | `{"non_field_errors": ["Only 1 seat(s) available."]}` |
| **400** | `available_seats` > `total_seats`, or `total_seats` below the seats already reserved | `{"non_field_errors": ["total_seats cannot be less than the 3 seat(s) already reserved."]}` |
| **400** | Cancelling twice, or editing a cancelled reservation | `{"error": "Already cancelled."}` |
| **404** | No event or reservation with that ID in the URL (including `/abc/`) | `{"detail": "No Reservation matches the given query."}` |
| **405** | A method the endpoint doesn't support | `{"detail": "Method \"PUT\" not allowed."}` |
| **500** | Any unexpected error. It still returns JSON, and the full error is logged to the terminal (`events/exceptions.py`) | `{"error": "Internal server error."}` |

Run the tests:

```bash
python manage.py test events
```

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
Every seat-changing write (create, update, cancel and delete) runs inside `transaction.atomic()` and locks the event row with `select_for_update()`. The seat check is repeated under that lock, so two requests can't both take the last seat, and two cancel requests can't both give the seats back.
Editing a reservation first gives back its old seats and then takes the new ones. Deleting a confirmed reservation returns its seats. So `available_seats` always equals `total_seats` minus the seats held by confirmed reservations.
