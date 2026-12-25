"""Guards for malformed API input, so a bad request answers 400 instead of crashing with 500.

- ``ObjectJSONParser``: every API body of this app is a JSON object. A list, a string or a
  number used to reach ``request.data.get(...)`` and crash the view.
- ``RejectNulMiddleware``: PostgreSQL refuses the NUL character in any text parameter, so a
  ``%00`` in a query string crashed every search box.
- ``int_param``: read a whole number from the query string within sane bounds.
"""

from __future__ import annotations

from django.http import JsonResponse
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.parsers import JSONParser

# The largest value a PostgreSQL bigint (OFFSET / id) accepts comfortably.
MAX_INT = 2**31 - 1


class ObjectJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        data = super().parse(stream, media_type=media_type, parser_context=parser_context)
        if not isinstance(data, dict):
            raise ParseError("Nội dung gửi lên phải là một đối tượng JSON.")
        return data


class RejectNulMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        query = request.META.get("QUERY_STRING", "")
        if "%00" in query or "\x00" in query or "\x00" in request.path_info:
            return JsonResponse({"detail": "Yêu cầu chứa ký tự không hợp lệ."}, status=400)
        return self.get_response(request)


def int_param(request, name: str, default: int, *, low: int = 0, high: int = MAX_INT) -> int:
    """Whole number from the query string, clamped to [low, high]; 400 when it is not one."""
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValidationError({"detail": f"Tham số “{name}” phải là số nguyên."}) from None
    return max(low, min(value, high))
