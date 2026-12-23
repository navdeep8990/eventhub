from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers

from .models import Event, Reservation


def confirmed_seats(event):
    """Seats currently held by confirmed reservations for this event."""
    total = event.reservations.filter(status='confirmed').aggregate(total=Sum('seats_reserved'))['total']
    return total or 0


class EventSerializer(serializers.ModelSerializer):
    reservations_count = serializers.SerializerMethodField()

    class Meta:
        model  = Event
        fields = ['id', 'title', 'venue', 'date', 'total_seats',
                  'available_seats', 'status', 'created_at', 'reservations_count']

    def get_reservations_count(self, obj):
        return obj.reservations.filter(status='confirmed').count()

    def validate(self, data):
        instance = self.instance

        # On a partial update (PATCH), fall back to the event's current values
        # for any field the client did not send.
        total_seats = data.get('total_seats', instance.total_seats if instance else 0)
        if instance and 'total_seats' in data and 'available_seats' not in data:
            # Changing only total_seats moves available_seats by the same amount.
            data['available_seats'] = max(
                0, instance.available_seats + total_seats - instance.total_seats
            )
        available_seats = data.get('available_seats', instance.available_seats if instance else 0)

        if available_seats > total_seats:
            raise serializers.ValidationError('available_seats cannot exceed total_seats.')

        if instance:
            booked = confirmed_seats(instance)
            if total_seats < booked:
                raise serializers.ValidationError(
                    f'total_seats cannot be less than the {booked} seat(s) already reserved.'
                )
            if available_seats > total_seats - booked:
                raise serializers.ValidationError(
                    f'available_seats cannot exceed {total_seats - booked} '
                    f'(total_seats minus {booked} seat(s) already reserved).'
                )
        return data


class ReservationSerializer(serializers.ModelSerializer):
    class Meta:
        model            = Reservation
        fields           = ['id', 'event', 'attendee_name', 'attendee_email',
                            'seats_reserved', 'status', 'created_at']
        read_only_fields = ['status', 'created_at']

    def validate_seats_reserved(self, value):
        if value < 1:
            raise serializers.ValidationError('Must reserve at least 1 seat.')
        return value

    def validate(self, data):
        instance = self.instance
        if instance and instance.status == 'cancelled':
            raise serializers.ValidationError('Cannot modify a cancelled reservation.')

        # On a partial update (PATCH), fall back to the reservation's current values.
        event = data.get('event', instance.event if instance else None)
        seats = data.get('seats_reserved', instance.seats_reserved if instance else 0)

        if event.status not in ('upcoming', 'ongoing'):
            raise serializers.ValidationError(
                f'Cannot reserve seats for a {event.status} event.'
            )
        available = available_for(event, instance)
        if seats > available:
            raise serializers.ValidationError(f'Only {available} seat(s) available.')
        return data

    def create(self, validated_data):
        # Lock the event row so two requests cannot book the same last seat.
        with transaction.atomic():
            event = Event.objects.select_for_update().get(pk=validated_data['event'].pk)
            seats = validated_data['seats_reserved']
            if seats > event.available_seats:
                raise serializers.ValidationError(
                    {'non_field_errors': [f'Only {event.available_seats} seat(s) available.']}
                )
            event.available_seats -= seats
            event.save()
            validated_data['event'] = event
            return Reservation.objects.create(**validated_data)

    def update(self, instance, validated_data):
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(pk=instance.pk)
            if reservation.status == 'cancelled':
                raise serializers.ValidationError(
                    {'non_field_errors': ['Cannot modify a cancelled reservation.']}
                )
            new_event_id = validated_data.get('event', reservation.event).pk
            # Lock both events in a fixed order so concurrent updates cannot deadlock.
            events = {
                e.pk: e for e in Event.objects.select_for_update()
                .filter(pk__in={reservation.event_id, new_event_id}).order_by('pk')
            }
            old_event, new_event = events[reservation.event_id], events[new_event_id]
            new_seats = validated_data.get('seats_reserved', reservation.seats_reserved)

            # Give the old seats back, then take the new ones.
            old_event.available_seats += reservation.seats_reserved
            if new_seats > new_event.available_seats:
                raise serializers.ValidationError(
                    {'non_field_errors': [f'Only {new_event.available_seats} seat(s) available.']}
                )
            new_event.available_seats -= new_seats
            old_event.save()
            if new_event is not old_event:
                new_event.save()

            validated_data['event'] = new_event
            for field, value in validated_data.items():
                setattr(reservation, field, value)
            reservation.save()
            return reservation


def available_for(event, reservation=None):
    """Seats this reservation could hold: the free seats plus its own, if on the same event."""
    available = event.available_seats
    if reservation and reservation.event_id == event.pk and reservation.status == 'confirmed':
        available += reservation.seats_reserved
    return available
