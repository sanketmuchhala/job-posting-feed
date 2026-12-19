"""An in-memory GitHub Releases API behind httpx.MockTransport, logging every write in order."""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlsplit

import httpx

from job_feed.github import GitHubClient
from job_feed.publisher import ReleasePublisher

REPO = "me/feed"


class FakeReleases:
    def __init__(self) -> None:
        self.release: dict | None = None
        self.assets: dict[int, dict] = {}  # id -> {"id", "name", "data"}
        self.next_id = 1
        self.log: list[tuple[str, ...]] = []
        self.fail_upload: set[str] = set()

    def by_name(self) -> dict[str, bytes]:
        return {a["name"]: a["data"] for a in self.assets.values()}

    def _meta(self, a: dict) -> dict:
        return {"id": a["id"], "name": a["name"], "size": len(a["data"])}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        path, m = url.path, request.method
        base = f"/repos/{REPO}/releases"
        if m == "GET" and path == f"{base}/tags/latest-feed":
            return httpx.Response(200, json=self.release) if self.release else httpx.Response(404)
        if m == "POST" and path == base:
            self.release = {"id": 7, "tag_name": json.loads(request.content)["tag_name"], "assets": []}
            self.log.append(("create",))
            return httpx.Response(201, json=self.release)
        if m == "GET" and path == f"{base}/7/assets":
            page = int(parse_qs(url.query).get("page", ["1"])[0])
            items = [self._meta(a) for a in sorted(self.assets.values(), key=lambda a: a["id"])]
            return httpx.Response(200, json=items[(page - 1) * 100: page * 100])
        if m == "POST" and url.netloc == "uploads.github.com" and path == f"{base}/7/assets":
            name = parse_qs(url.query)["name"][0]
            if name in self.fail_upload:
                return httpx.Response(500, json={"message": "upload failed"})
            if name in self.by_name():
                return httpx.Response(422, json={"message": "already_exists"})
            a = {"id": self.next_id, "name": name, "data": request.content}
            self.assets[a["id"]] = a
            self.next_id += 1
            self.log.append(("upload", name))
            return httpx.Response(201, json=self._meta(a))
        if mm := re.fullmatch(rf"{base}/assets/(\d+)", path):
            aid = int(mm[1])
            if aid not in self.assets:
                return httpx.Response(404)
            a = self.assets[aid]
            if m == "GET":
                return httpx.Response(200, content=a["data"])
            if m == "DELETE":
                del self.assets[aid]
                self.log.append(("delete", a["name"]))
                return httpx.Response(204)
            if m == "PATCH":
                new = json.loads(request.content)["name"]
                self.log.append(("rename", a["name"], new))
                a["name"] = new
                return httpx.Response(200, json=self._meta(a))
        return httpx.Response(404, json={"message": f"unrouted {m} {path}"})

    def publisher(self) -> ReleasePublisher:
        client = GitHubClient("t", transport=httpx.MockTransport(self.handler), sleep=lambda s: None)
        return ReleasePublisher(client, REPO)
