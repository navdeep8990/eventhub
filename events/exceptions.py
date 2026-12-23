import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


def api_exception_handler(exc, context):
    """
    DRF's handler covers its own errors (400 validation, 404, 405, parse errors).
    This adds a safety net so nothing else ends in an HTML error page:
    Django model validation errors become 400, and anything unexpected becomes
    a JSON 500 (with the full error logged to the terminal).
    """
    response = exception_handler(exc, context)
    if response is not None:
        return response

    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, 'error_dict') else {'non_field_errors': exc.messages}
        return Response(detail, status=status.HTTP_400_BAD_REQUEST)

    logger.exception('Unhandled error in %s', context.get('view').__class__.__name__)
    return Response({'error': 'Internal server error.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
