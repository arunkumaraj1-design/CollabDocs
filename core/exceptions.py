from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound
from rest_framework.views import exception_handler


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"


def api_exception_handler(exc, context):
    """Safety net: turn database exceptions that slip through into clean API errors."""
    if isinstance(exc, ObjectDoesNotExist):
        exc = NotFound("The requested object does not exist.")
    elif isinstance(exc, IntegrityError):
        exc = Conflict("This operation conflicts with existing data.")
    return exception_handler(exc, context)
