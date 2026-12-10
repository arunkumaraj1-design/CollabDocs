import time


class RequestLoggingMiddleware:
    """Print method, path, status code and duration for every request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        # If something escapes get_response we still log it, as a 500, and let it propagate.
        status_code = 500
        try:
            response = self.get_response(request)
            status_code = response.status_code
            return response
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            print(
                f"[REQUEST] {request.method} {request.path} -> {status_code} ({elapsed_ms:.2f} ms)",
                flush=True,
            )
