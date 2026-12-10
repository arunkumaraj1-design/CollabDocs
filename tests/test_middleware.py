from unittest import mock

from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from core.middleware import RequestLoggingMiddleware

LINE = r"^\[REQUEST\] {method} {path} -> {status} \(\d+\.\d{{2}} ms\)$"


class RequestLoggingMiddlewareTests(SimpleTestCase):
    def run_request(self, method, path, view):
        request = RequestFactory().generic(method, path)
        with mock.patch("core.middleware.print", create=True) as printed:
            try:
                RequestLoggingMiddleware(view)(request)
            finally:
                self.line = printed.call_args.args[0]
        return self.line

    def test_logs_method_path_status_and_duration(self):
        for method in ("GET", "POST", "PUT", "DELETE"):
            line = self.run_request(method, "/api/x/", lambda r: HttpResponse(status=201))
            self.assertRegex(line, LINE.format(method=method, path="/api/x/", status=201))

    def test_still_logs_when_an_exception_propagates(self):
        def broken(request):
            raise ValueError("boom")

        with self.assertRaises(ValueError):
            self.run_request("GET", "/api/x/", broken)
        self.assertIn("-> 500", self.line)

    def test_registered_in_settings(self):
        self.assertIn("core.middleware.RequestLoggingMiddleware", settings.MIDDLEWARE)

    def test_runs_on_real_requests(self):
        with mock.patch("core.middleware.print", create=True) as printed:
            self.client.get("/api/workspaces/")
        self.assertIn("GET /api/workspaces/ -> 401", printed.call_args.args[0])
