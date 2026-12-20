"""The job data's home on GitHub: release assets for the databases, repository files for run history.

Both scrapers (GitHub Actions and Railway) use this, so they share one store:
  - release "data": main-<stamp>.db.xz and archive-<stamp>.db.xz (see db/pack.py)
  - data/history/YYYY-MM-DD.csv: one row per collection run, committed through the Contents API,
    the same way rtx-tracker commits its check history
  - workflow_dispatch of jobboard.yml (Deploy jobboard) after a successful run, so Pages shows the new data

Token: GITHUB_TOKEN (Actions) or JOBBOARD_GITHUB_TOKEN (Railway; a fine-grained token on this repository
with Contents and Actions read/write). Reading public assets works without one.
"""

from __future__ import annotations

import base64
import csv
import io
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
DEFAULT_REPO = "sanketmuchhala/jobboard"
TAG = "data"
UA = "jobboard-pipeline/0.1 (job board ingest; contact via repository)"
BOT = {"name": "jobboard-bot", "email": "jobboard-bot@users.noreply.github.com"}


@dataclass(frozen=True)
class Asset:
    id: int
    name: str
    size: int
    url: str  # browser_download_url


def newest(assets: list[Asset], prefix: str) -> Asset | None:
    """Assets are named <prefix>-<UTC stamp>.db.xz, so the newest sorts last."""
    mine = sorted((a for a in assets if a.name.startswith(prefix + "-")), key=lambda a: a.name)
    return mine[-1] if mine else None


class GitHubStore:
    def __init__(self, repo: str | None = None, token: str | None = None, client: httpx.Client | None = None,
                 tag: str = TAG):
        self.repo = repo or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
        self.token = token if token is not None else (
            os.environ.get("JOBBOARD_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "")
        self.tag = tag
        headers = {"User-Agent": UA, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        self.http = client or httpx.Client(timeout=httpx.Timeout(30, read=300), follow_redirects=True)
        self.http.headers.update(headers)
        self._release_id: int | None = None

    def _ok(self, resp: httpx.Response) -> httpx.Response:
        if resp.status_code >= 400:
            raise RuntimeError(f"GitHub {resp.request.method} {resp.request.url.path}: {resp.status_code} "
                               f"{resp.text[:200]}")
        return resp

    # ---- release assets (databases) ----
    def assets(self) -> list[Asset]:
        data = self._ok(self.http.get(f"{API}/repos/{self.repo}/releases/tags/{self.tag}")).json()
        self._release_id = data["id"]
        return [Asset(a["id"], a["name"], a["size"], a["browser_download_url"]) for a in data.get("assets", [])]

    def download(self, asset: Asset, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with self.http.stream("GET", asset.url, headers={"Accept": "application/octet-stream"}) as resp:
            self._ok(resp)
            with open(tmp, "wb") as f:
                for chunk in resp.iter_bytes(1 << 20):
                    f.write(chunk)
        if tmp.stat().st_size != asset.size:
            raise RuntimeError(f"{asset.name}: downloaded {tmp.stat().st_size} bytes, expected {asset.size}")
        tmp.replace(dest)
        return dest

    def upload(self, path: Path) -> None:
        if self._release_id is None:
            self.assets()
        with open(path, "rb") as f:
            self._ok(self.http.post(f"{UPLOADS}/repos/{self.repo}/releases/{self._release_id}/assets",
                                    params={"name": path.name}, content=f.read(),
                                    headers={"Content-Type": "application/octet-stream"}))

    def prune(self, prefix: str, keep: int) -> list[str]:
        """Delete all but the newest `keep` assets with this prefix (only after a successful upload)."""
        mine = sorted((a for a in self.assets() if a.name.startswith(prefix + "-")), key=lambda a: a.name)
        gone = mine[:-keep] if keep else mine
        for a in gone:
            self._ok(self.http.delete(f"{API}/repos/{self.repo}/releases/assets/{a.id}"))
        return [a.name for a in gone]

    # ---- repository files (run history) ----
    def append_csv(self, path: str, fields: list[str], row: dict, message: str, attempts: int = 4) -> str | None:
        """Append one row to a CSV in the repository (creating it with a header), retrying on races."""
        url = f"{API}/repos/{self.repo}/contents/{path}"
        for attempt in range(attempts):
            resp = self.http.get(url, params={"ref": "main"})
            if resp.status_code == 404:
                previous, sha = "", None
            else:
                body = self._ok(resp).json()
                previous, sha = base64.b64decode(body["content"]).decode(), body["sha"]
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
            if not previous:
                writer.writeheader()
            writer.writerow(row)
            text = (previous if previous.endswith("\n") or not previous else previous + "\n") + out.getvalue()
            payload = {"message": message, "content": base64.b64encode(text.encode()).decode(),
                       "branch": "main", "committer": BOT}
            if sha:
                payload["sha"] = sha
            put = self.http.put(url, json=payload)
            if put.status_code in (409, 422) and attempt < attempts - 1:  # someone else committed first
                time.sleep(0.5 * (attempt + 1))
                continue
            return (self._ok(put).json().get("commit") or {}).get("sha")
        return None

    # ---- publishing ----
    def dispatch(self, workflow: str, ref: str = "main") -> None:
        self._ok(self.http.post(f"{API}/repos/{self.repo}/actions/workflows/{workflow}/dispatches",
                                json={"ref": ref}))
