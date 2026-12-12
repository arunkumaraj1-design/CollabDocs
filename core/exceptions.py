"""
Custom API exceptions and a project-wide exception handler.

Every error response has the same shape:

    {
        "status_code": 409,
        "error": "Human-readable summary",
        "details": {...}            # field-level errors, when there are any
    }
"""

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.views import exception_handler


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with an existing resource."
    default_code = "conflict"


class SimulatedFailure(APIException):
    """Raised on purpose (DEBUG only) to demonstrate a transaction rollback."""

    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_detail = "Simulated failure: the transaction was rolled back and nothing was saved."
    default_code = "simulated_failure"


def _not_found_message(context):
    view = context.get("view")
    lookup = (getattr(view, "kwargs", None) or {}).get("pk")
    try:
        model_name = view.get_queryset().model.__name__
    except Exception:  # noqa: BLE001 - best effort only, fall back to a generic message
        model_name = "Resource"
    if lookup:
        return f"{model_name} with id '{lookup}' was not found."
    return f"{model_name} not found."


def _first_message(data):
    """Pull the first human-readable message out of DRF's nested error data."""
    if isinstance(data, dict):
        for key, value in data.items():
            message = _first_message(value)
            if message:
                return message if key in ("detail", "non_field_errors") else f"{key}: {message}"
    elif isinstance(data, list) and data:
        return _first_message(data[0])
    elif data:
        return str(data)
    return None


def custom_exception_handler(exc, context):
    # Translate Django/database exceptions into DRF exceptions with useful messages.
    if isinstance(exc, Http404):
        exc = NotFound(_not_found_message(context))
    elif isinstance(exc, ObjectDoesNotExist):
        exc = NotFound(str(exc) or "Resource not found.")
    elif isinstance(exc, IntegrityError):
        exc = Conflict("The request violates a uniqueness or integrity constraint.")
    elif isinstance(exc, DjangoValidationError):
        exc = ValidationError(exc.message_dict if hasattr(exc, "error_dict") else exc.messages)

    response = exception_handler(exc, context)
    if response is None:
        return None  # unhandled -> Django's standard 500 handling

    data = response.data
    is_simple = isinstance(data, dict) and set(data.keys()) == {"detail"}
    if is_simple:
        message, details = str(data["detail"]), None
    elif response.status_code == status.HTTP_400_BAD_REQUEST:
        message, details = "Validation failed: " + (_first_message(data) or "invalid input."), data
    else:
        message, details = _first_message(data) or "Request failed.", data

    body = {"status_code": response.status_code, "error": message}
    if details is not None:
        body["details"] = details
    response.data = body
    return response
