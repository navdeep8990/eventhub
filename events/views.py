from django.db import transaction
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import Event, Reservation
from .serializers import EventSerializer, ReservationSerializer

EVENT_STATUSES = [choice for choice, _ in Event.STATUS_CHOICES]


def positive_int_param(request, name):
    """Read an optional ?name= query param that must be a positive integer (400 otherwise)."""
    value = request.query_params.get(name)
    if value is None:
        return None
    value = value.strip()
    if not value.isdigit() or int(value) < 1:
        raise ValidationError({name: [f'{name} must be a positive integer.']})
    return int(value)


class EventViewSet(viewsets.ModelViewSet):
    serializer_class = EventSerializer

    def get_queryset(self):
        queryset     = Event.objects.all()
        status_param = self.request.query_params.get('status')
        venue_param  = self.request.query_params.get('venue')
        if status_param is not None:
            if status_param not in EVENT_STATUSES:
                raise ValidationError(
                    {'status': [f"Invalid status. Allowed values: {', '.join(EVENT_STATUSES)}"]}
                )
            queryset = queryset.filter(status=status_param)
        if venue_param:
            queryset = queryset.filter(venue__icontains=venue_param)
        return queryset


class ReservationViewSet(viewsets.ModelViewSet):
    serializer_class = ReservationSerializer

    def get_queryset(self):
        queryset = Reservation.objects.all()
        event_id = positive_int_param(self.request, 'event_id')
        if event_id is not None:
            queryset = queryset.filter(event_id=event_id)
        return queryset

    # detail=True means URL is /reservations/{id}/cancel/
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        reservation = self.get_object()  # 404 if the id does not exist
        with transaction.atomic():
            # Re-read under a lock so two cancel requests cannot both return the seats.
            reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
            if reservation.status == 'cancelled':
                return Response({'error': 'Already cancelled.'}, status=400)
            event = Event.objects.select_for_update().get(pk=reservation.event_id)
            event.available_seats += reservation.seats_reserved
            event.save()
            reservation.status = 'cancelled'
            reservation.save()
        return Response(self.get_serializer(reservation).data)

    def perform_destroy(self, instance):
        # Deleting a confirmed reservation gives its seats back to the event.
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(pk=instance.pk)
            if reservation.status == 'confirmed':
                event = Event.objects.select_for_update().get(pk=reservation.event_id)
                event.available_seats += reservation.seats_reserved
                event.save()
            reservation.delete()
