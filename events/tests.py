"""
Tests for EventHub's validation and error handling.
Run with: python manage.py test events
"""
from rest_framework.test import APITestCase

from .models import Event, Reservation

EVENT = {
    'title': 'PyCon India 2025', 'venue': 'NIMHANS Convention Centre, Bangalore',
    'date': '2025-09-20', 'total_seats': 5, 'available_seats': 5, 'status': 'upcoming',
}


class BaseTest(APITestCase):
    def setUp(self):
        self.event = Event.objects.create(**{k: v for k, v in EVENT.items()})

    def reserve(self, seats=2, event=None, **extra):
        body = {'event': (event or self.event).pk, 'attendee_name': 'Priya Sharma',
                'attendee_email': 'priya@example.com', 'seats_reserved': seats, **extra}
        return self.client.post('/api/reservations/', body, format='json')

    def seats_left(self, event=None):
        return Event.objects.get(pk=(event or self.event).pk).available_seats

    def assertStatus(self, response, status):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response['Content-Type'], 'application/json')


class MalformedRequestTests(BaseTest):
    def test_malformed_json(self):
        for url in ('/api/events/', '/api/reservations/'):
            response = self.client.post(url, '{"event": 1,', content_type='application/json')
            self.assertStatus(response, 400)
            self.assertIn('JSON parse error', response.json()['detail'])

    def test_body_not_an_object(self):
        response = self.client.post('/api/reservations/', '[1, 2]', content_type='application/json')
        self.assertStatus(response, 400)

    def test_missing_fields(self):
        response = self.client.post('/api/reservations/', {}, format='json')
        self.assertStatus(response, 400)
        self.assertEqual(set(response.json()),
                         {'event', 'attendee_name', 'attendee_email', 'seats_reserved'})
        response = self.client.post('/api/events/', {}, format='json')
        self.assertStatus(response, 400)
        self.assertIn('title', response.json())

    def test_wrong_types(self):
        self.assertStatus(self.reserve(seats='abc'), 400)
        self.assertStatus(self.reserve(attendee_email='not-an-email'), 400)
        bad_event = {**EVENT, 'date': 'tomorrow', 'total_seats': -1, 'status': 'done'}
        response = self.client.post('/api/events/', bad_event, format='json')
        self.assertStatus(response, 400)
        self.assertTrue({'date', 'total_seats', 'status'} <= set(response.json()))

    def test_zero_and_negative_seats(self):
        self.assertStatus(self.reserve(seats=0), 400)
        self.assertStatus(self.reserve(seats=-1), 400)


class InvalidIdTests(BaseTest):
    def test_invalid_event_id_in_body(self):
        response = self.client.post('/api/reservations/', {
            'event': 'abc', 'attendee_name': 'A', 'attendee_email': 'a@b.com', 'seats_reserved': 1,
        }, format='json')
        self.assertStatus(response, 400)
        self.assertIn('event', response.json())

    def test_nonexistent_event_in_body(self):
        response = self.reserve(event=Event(pk=999))
        self.assertStatus(response, 400)
        self.assertIn('does not exist', response.json()['event'][0])

    def test_invalid_event_id_filter(self):
        for bad in ('abc', '-1', '0', '1.5', ''):
            response = self.client.get('/api/reservations/', {'event_id': bad})
            self.assertStatus(response, 400)
            self.assertIn('event_id', response.json())

    def test_invalid_status_filter(self):
        response = self.client.get('/api/events/', {'status': 'bogus'})
        self.assertStatus(response, 400)
        self.assertIn('status', response.json())

    def test_unknown_ids_return_404(self):
        for method, url in (('get', '/api/events/999/'), ('get', '/api/events/abc/'),
                            ('get', '/api/reservations/999/'), ('post', '/api/reservations/999/cancel/'),
                            ('post', '/api/reservations/abc/cancel/'), ('delete', '/api/events/999/')):
            self.assertStatus(getattr(self.client, method)(url), 404)


class SeatAccountingTests(BaseTest):
    def test_reserve_and_overbook(self):
        self.assertStatus(self.reserve(seats=4), 201)
        self.assertEqual(self.seats_left(), 1)
        response = self.reserve(seats=2)
        self.assertStatus(response, 400)
        self.assertEqual(response.json(), {'non_field_errors': ['Only 1 seat(s) available.']})
        self.assertEqual(self.seats_left(), 1)

    def test_reserve_on_closed_event(self):
        Event.objects.filter(pk=self.event.pk).update(status='completed')
        self.assertStatus(self.reserve(), 400)

    def test_cancel_twice(self):
        rid = self.reserve(seats=2).json()['id']
        self.assertStatus(self.client.post(f'/api/reservations/{rid}/cancel/'), 200)
        self.assertEqual(self.seats_left(), 5)
        self.assertStatus(self.client.post(f'/api/reservations/{rid}/cancel/'), 400)
        self.assertEqual(self.seats_left(), 5)

    def test_patch_reservation_without_event(self):
        rid = self.reserve(seats=2).json()['id']
        response = self.client.patch(f'/api/reservations/{rid}/', {'seats_reserved': 4}, format='json')
        self.assertStatus(response, 200)
        self.assertEqual(self.seats_left(), 1)
        response = self.client.patch(f'/api/reservations/{rid}/', {'seats_reserved': 6}, format='json')
        self.assertStatus(response, 400)
        self.assertEqual(response.json(), {'non_field_errors': ['Only 5 seat(s) available.']})
        self.assertEqual(self.seats_left(), 1)

    def test_move_reservation_to_another_event(self):
        other = Event.objects.create(**{**EVENT, 'title': 'DjangoCon', 'total_seats': 3, 'available_seats': 3})
        rid = self.reserve(seats=2).json()['id']
        response = self.client.patch(f'/api/reservations/{rid}/', {'event': other.pk}, format='json')
        self.assertStatus(response, 200)
        self.assertEqual(self.seats_left(), 5)
        self.assertEqual(self.seats_left(other), 1)

    def test_cannot_edit_cancelled_reservation(self):
        rid = self.reserve(seats=2).json()['id']
        self.client.post(f'/api/reservations/{rid}/cancel/')
        response = self.client.patch(f'/api/reservations/{rid}/', {'seats_reserved': 1}, format='json')
        self.assertStatus(response, 400)
        self.assertEqual(self.seats_left(), 5)

    def test_delete_confirmed_reservation_returns_seats(self):
        rid = self.reserve(seats=3).json()['id']
        self.assertEqual(self.client.delete(f'/api/reservations/{rid}/').status_code, 204)
        self.assertEqual(self.seats_left(), 5)
        self.assertFalse(Reservation.objects.filter(pk=rid).exists())

    def test_delete_cancelled_reservation_does_not_return_seats_twice(self):
        rid = self.reserve(seats=3).json()['id']
        self.client.post(f'/api/reservations/{rid}/cancel/')
        self.client.delete(f'/api/reservations/{rid}/')
        self.assertEqual(self.seats_left(), 5)


class EventUpdateTests(BaseTest):
    def url(self):
        return f'/api/events/{self.event.pk}/'

    def test_available_cannot_exceed_total_on_create(self):
        response = self.client.post('/api/events/', {**EVENT, 'available_seats': 6}, format='json')
        self.assertStatus(response, 400)
        self.assertEqual(response.json(), {'non_field_errors': ['available_seats cannot exceed total_seats.']})

    def test_patch_available_only_uses_current_total(self):
        response = self.client.patch(self.url(), {'available_seats': 4}, format='json')
        self.assertStatus(response, 200)
        response = self.client.patch(self.url(), {'available_seats': 6}, format='json')
        self.assertStatus(response, 400)

    def test_patch_total_only_moves_available(self):
        self.reserve(seats=2)
        response = self.client.patch(self.url(), {'total_seats': 10}, format='json')
        self.assertStatus(response, 200)
        self.assertEqual(response.json()['available_seats'], 8)

    def test_total_cannot_drop_below_reserved(self):
        self.reserve(seats=4)
        response = self.client.patch(self.url(), {'total_seats': 3, 'available_seats': 0}, format='json')
        self.assertStatus(response, 400)
        self.assertIn('already reserved', response.json()['non_field_errors'][0])

    def test_available_cannot_exceed_unreserved_seats(self):
        self.reserve(seats=2)
        response = self.client.patch(self.url(), {'available_seats': 5}, format='json')
        self.assertStatus(response, 400)
        self.assertEqual(self.seats_left(), 3)


class FiltersStillWorkTests(BaseTest):
    def test_valid_filters(self):
        self.reserve()
        self.assertEqual(len(self.client.get('/api/events/', {'status': 'upcoming'}).json()), 1)
        self.assertEqual(len(self.client.get('/api/events/', {'venue': 'bangalore'}).json()), 1)
        self.assertEqual(len(self.client.get('/api/reservations/', {'event_id': self.event.pk}).json()), 1)
        self.assertEqual(self.client.get('/api/reservations/', {'event_id': 999}).json(), [])
