import time


class RequestLoggingMiddleware:
    """
    Prints one line per request: HTTP method, path, response status code and
    the time taken in milliseconds, e.g.

        [CollabDocs] POST /api/documents/ -> 201 (18.42 ms)
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        elapsed_ms = (time.perf_counter() - start) * 1000

        print(
            f"[CollabDocs] {request.method} {request.get_full_path()} "
            f"-> {response.status_code} ({elapsed_ms:.2f} ms)",
            flush=True,
        )
        return response
