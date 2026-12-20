"""httpx.MockTransport routes for the four ATS APIs, built from tests/fixtures."""

import json
from pathlib import Path

import httpx

from ingest.http import PoliteClient

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


class FakeWeb:
    def __init__(self, routes=None, robots=None):
        self.routes = dict(routes or {})
        self.robots = robots or {}
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/robots.txt":
            body = self.robots.get(request.url.host)
            return httpx.Response(200, text=body) if body else httpx.Response(404)
        key = f"{request.url.host}{request.url.path}"
        handler = self.routes.get(key)
        if handler is None:
            return httpx.Response(404, json={"ok": False, "error": "Document not found"})
        if callable(handler):
            return handler(request)
        status, body = handler if isinstance(handler, tuple) else (200, handler)
        return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)

    def client(self, **kw) -> PoliteClient:
        kw.setdefault("rand", lambda: 0.0)  # deterministic: no jitter unless a test asks for it
        return PoliteClient(transport=httpx.MockTransport(self), sleep=lambda s: None, **kw)


def lever_pages(postings):
    def handler(request):
        skip = int(request.url.params.get("skip", 0))
        return httpx.Response(200, json=postings[skip:skip + int(request.url.params.get("limit", 100))])
    return handler


def ats_routes():
    sr_list = load("smartrecruiters_list.json")
    return {
        "boards-api.greenhouse.io/v1/boards/acme/jobs": load("greenhouse_acme.json"),
        "api.lever.co/v0/postings/acme": lever_pages(load("lever_acme.json")),
        "api.ashbyhq.com/posting-api/job-board/acme": load("ashby_acme.json"),
        "api.smartrecruiters.com/v1/companies/AcmeCo/postings": sr_list,
        "api.smartrecruiters.com/v1/companies/AcmeCo/postings/7001": {
            "postingUrl": "https://jobs.smartrecruiters.com/AcmeCo/7001-mechanical-engineer",
            "jobAd": {"sections": {"jobDescription": {"text": "<p>Design machines.</p>"}}}},
        "api.smartrecruiters.com/v1/companies/AcmeCo/postings/7002": {
            "postingUrl": "https://www.remoteok.com/remote-jobs/7002",   # planted aggregator URL
            "jobAd": {"sections": {}}},
    }
