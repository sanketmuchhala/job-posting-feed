"""jobright-ai on GitHub: org discovery, conditional README polling and content classification."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Any

from job_feed.adapters.base import FetchResult
from job_feed.classify import category, classify, readme_title, role_track
from job_feed.github import GitHubClient, GitHubError
from job_feed.models import CollectorState, ParseResult, RepoRecord
from job_feed.parsers.markdown_tables import parse_readme

RAW = "application/vnd.github.raw"
STALE_DAYS = 14
CATALOG_TTL = timedelta(hours=24)

_PERMISSIVE = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "unlicense", "0bsd", "cc0-1.0"}


def reuse_status(spdx: str | None) -> str:
    """Recorded for transparency only; this is a private collector and never redistributes."""
    if not spdx or spdx in ("NOASSERTION", "NONE"):
        return "no_license_declared"
    s = spdx.lower()
    if s in _PERMISSIVE:
        return "permissive"
    if "gpl" in s:
        return "copyleft"
    if s.startswith("cc-by"):
        return "attribution_required"
    return f"license:{s}"


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def catalog_due(state: CollectorState, now: datetime) -> bool:
    return state.catalog_refreshed_at is None or now - state.catalog_refreshed_at >= CATALOG_TTL


class JobrightGitHubAdapter:
    name = "jobright-github"

    def __init__(self, client: GitHubClient, org: str = "jobright-ai", stale_days: int = STALE_DAYS) -> None:
        self.client, self.org, self.stale_days = client, org, stale_days

    @property
    def budget_exhausted(self) -> bool:
        """Stop fetching for this run when the API budget is nearly spent; unfetched sources keep their data."""
        return self.client.low_budget

    # ----- discovery -----

    def discover(self, state: CollectorState, *, refresh: bool, now: datetime) -> dict[str, RepoRecord]:
        etag = None if refresh or not state.repos else state.org_etag
        status, items, new_etag = self.client.paginate(
            f"/orgs/{self.org}/repos", etag=etag, params={"per_page": 100, "type": "public"})
        if status == 304:
            return {k: v.model_copy(deep=True) for k, v in state.repos.items()}
        state.org_etag = new_etag
        by_id = {r.repo_id: r for r in state.repos.values()}
        out: dict[str, RepoRecord] = {}
        for item in items:
            if item.get("private"):
                continue
            out[item["full_name"]] = self._record(item, by_id.get(item["id"]))
        return dict(sorted(out.items()))

    def _record(self, item: dict[str, Any], prior: RepoRecord | None) -> RepoRecord:
        spdx = (item.get("license") or {}).get("spdx_id")
        meta = dict(
            repo_id=item["id"], full_name=item["full_name"], name=item["name"],
            default_branch=item.get("default_branch") or "main", html_url=item["html_url"],
            description=item.get("description") or "", archived=bool(item.get("archived")),
            fork=bool(item.get("fork")), license_spdx=None if spdx in (None, "NOASSERTION") else spdx,
            pushed_at=_dt(item.get("pushed_at")), reuse_status=reuse_status(spdx))
        if prior is None:
            return RepoRecord(**meta)
        return prior.model_copy(update=meta)

    # ----- content -----

    def _commits(self, repo: RepoRecord, path: str) -> list[dict[str, Any]]:
        r = self.client.get(f"/repos/{repo.full_name}/commits",
                            params={"path": path, "per_page": 10, "sha": repo.default_branch})
        if r.status_code == 409:  # empty repository
            return []
        if r.status_code != 200:
            raise GitHubError(f"README commits for {repo.full_name}: HTTP {r.status_code}", r.status_code)
        return list(r.json())

    def fetch(self, repo: RepoRecord, *, force: bool) -> FetchResult:
        path = "README.md"
        commits = self._commits(repo, path)
        if not commits:
            r = self.client.get(f"/repos/{repo.full_name}/readme")
            if r.status_code == 404:
                return FetchResult(changed=True, content="")
            if r.status_code != 200:
                raise GitHubError(f"README lookup for {repo.full_name}: HTTP {r.status_code}", r.status_code)
            path = r.json()["path"]
            commits = self._commits(repo, path)
            if not commits:
                return FetchResult(changed=True, content="")
        dates = [d for c in commits if (d := _dt(c["commit"]["committer"]["date"]))]
        sha = commits[0]["sha"]
        result = FetchResult(changed=False, commit_sha=sha, committed_at=dates[0] if dates else None,
                             commit_dates=dates)
        if not force and sha == repo.last_readme_commit_sha:
            return result  # README untouched since the last valid parse
        r = self.client.get(f"/repos/{repo.full_name}/contents/{path}", params={"ref": sha}, accept=RAW,
                            etag=None if force else repo.readme_etag)
        if r.status_code == 304:
            return result
        if r.status_code != 200:
            raise GitHubError(f"README content for {repo.full_name}: HTTP {r.status_code}", r.status_code)
        result.changed, result.content, result.etag = True, r.text, r.headers.get("ETag")
        return result

    def parse(self, content: str) -> ParseResult:
        return parse_readme(content)

    def describe(self, repo: RepoRecord, content: str, parse: ParseResult, now: datetime) -> RepoRecord:
        title = readme_title(content)
        verdict = classify(parse, f"{repo.description} {title}", repo.fork)
        return repo.model_copy(update=dict(
            classification=verdict.classification, parser_kind=verdict.parser_kind,
            classification_reason=verdict.reason, last_classified_at=now,
            category=category(repo.description, content, repo.name) if parse.job_tables else "unknown",
            role_track=role_track(repo.description, title) if parse.job_tables else "unknown"))

    def staleness(self, repo: RepoRecord, now: datetime) -> bool:
        at = repo.last_readme_commit_at
        return bool(repo.is_feed and at is not None and now - at > timedelta(days=self.stale_days))


def cadence_hours(dates: list[datetime]) -> float | None:
    """Median gap between recent README commits: observed cadence, not a promise."""
    ds = sorted(dates, reverse=True)
    gaps = [(a - b).total_seconds() / 3600 for a, b in zip(ds, ds[1:], strict=False)]
    return round(statistics.median(gaps), 2) if gaps else None
