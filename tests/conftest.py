"""Offline guard and a fake GitHub API. No test may touch the network."""

from __future__ import annotations

import hashlib
import json
import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("network access in tests is not allowed")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@dataclass
class FakeRepo:
    name: str
    readme: str | None
    commit_date: str = "2027-01-02T10:00:00Z"
    pushed_at: str = "2027-01-02T10:00:00Z"
    description: str = ""
    fork: bool = False
    license: str | None = None
    repo_id: int = 0

    @property
    def sha(self) -> str:
        return hashlib.sha1(f"{self.name}{self.readme}{self.commit_date}".encode()).hexdigest()


@dataclass
class FakeGitHub:
    """An in-memory org behind httpx.MockTransport. Tests change `repos` between syncs."""

    org: str = "example-org"
    repos: dict[str, FakeRepo] = field(default_factory=dict)
    failing: set[str] = field(default_factory=set)
    scripted: list[httpx.Response] = field(default_factory=list)  # served first, in order
    calls: list[str] = field(default_factory=list)
    rate_remaining: int = 4000

    def add(self, repo: FakeRepo) -> FakeRepo:
        repo.repo_id = repo.repo_id or 1000 + len(self.repos)
        self.repos[repo.name] = repo
        return repo

    def _org_items(self) -> list[dict]:
        return [{
            "id": r.repo_id, "name": r.name, "full_name": f"{self.org}/{r.name}", "default_branch": "main",
            "html_url": f"https://github.com/{self.org}/{r.name}", "description": r.description,
            "archived": False, "fork": r.fork, "private": False, "pushed_at": r.pushed_at,
            "license": {"spdx_id": r.license} if r.license else None,
        } for r in sorted(self.repos.values(), key=lambda r: r.name)]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        self.calls.append(f"{request.method} {url.path}")
        if self.scripted:
            return self.scripted.pop(0)
        inm = request.headers.get("If-None-Match")
        parts = url.path.strip("/").split("/")
        if parts[:3] == ["orgs", self.org, "repos"]:
            body = json.dumps(self._org_items())
            etag = '"' + hashlib.sha1(body.encode()).hexdigest() + '"'
            if inm == etag:
                return httpx.Response(304, headers={"ETag": etag})
            headers = {"ETag": etag, "X-RateLimit-Remaining": str(self.rate_remaining)}
            return httpx.Response(200, content=body, headers=headers)
        if parts[0] == "repos":
            repo = self.repos.get(parts[2])
            if repo is None:
                return httpx.Response(404, json={"message": "Not Found"})
            if repo.name in self.failing:
                return httpx.Response(500, json={"message": "boom"})
            tail = parts[3:]
            if tail == ["commits"]:
                if repo.readme is None:
                    return httpx.Response(200, json=[])
                commit = {"sha": repo.sha, "commit": {"committer": {"date": repo.commit_date}}}
                return httpx.Response(200, json=[commit])
            if tail == ["readme"]:
                return httpx.Response(404, json={"message": "Not Found"})
            if tail[:1] == ["contents"]:
                ref = parse_qs(url.query).get("ref", [""])[0]
                if ref != repo.sha:
                    return httpx.Response(404)
                etag = f'"{repo.sha}"'
                if inm == etag:
                    return httpx.Response(304, headers={"ETag": etag})
                return httpx.Response(200, text=repo.readme or "", headers={"ETag": etag})
        return httpx.Response(404, json={"message": f"unrouted {url.path}"})

    def client(self, **kw):
        from job_feed.github import GitHubClient

        return GitHubClient("test-token", transport=httpx.MockTransport(self.handler),
                            sleep=kw.pop("sleep", lambda s: None), clock=lambda: 0.0, **kw)

    def adapter(self, **kw):
        from job_feed.adapters.jobright_github import JobrightGitHubAdapter

        return JobrightGitHubAdapter(self.client(**kw), org=self.org)


@pytest.fixture
def gh() -> FakeGitHub:
    return FakeGitHub()
