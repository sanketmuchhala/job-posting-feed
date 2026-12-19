"""`job-feed` command line."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from job_feed.adapters.jobright_github import JobrightGitHubAdapter, cadence_hours
from job_feed.github import GitHubClient
from job_feed.models import CollectorState, utc_now
from job_feed.publisher import (
    ReleasePublisher,
    build_bundle,
    bundle_from_dir,
    load_state,
    save_state,
    write_bundle,
)
from job_feed.sync import run_sync
from job_feed.validate import validate_bundle


def _fmt_dt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "-"


def _fmt_hours(h: float | None) -> str:
    if h is None:
        return "-"
    return f"{h:.1f}h" if h < 48 else f"{h / 24:.1f}d"


def cmd_discover(args: argparse.Namespace) -> int:
    """Inventory every repo in the org: classification, rows, README freshness, observed cadence."""
    if args.live:
        client = GitHubClient.from_env()
        adapter = JobrightGitHubAdapter(client, org=args.org)
        now = utc_now()
        state = CollectorState(org=args.org)
        repos = adapter.discover(state, refresh=True, now=now)
        rows = []
        for repo in repos.values():
            try:
                fr = adapter.fetch(repo, force=True)
                parsed = adapter.parse(fr.content or "")
                repo = adapter.describe(repo, fr.content or "", parsed, now).model_copy(update=dict(
                    last_readme_commit_at=fr.committed_at,
                    readme_update_interval_hours=cadence_hours(fr.commit_dates),
                    readme_commits_sampled=len(fr.commit_dates)))
                stale = adapter.staleness(repo, now)
                rows.append((repo, len(parsed.rows), parsed.malformed_row_count, parsed.repaired_row_count,
                             stale, ""))
            except Exception as e:  # report it, keep going
                rows.append((repo, 0, 0, 0, False, str(e)[:60]))
        client.close()
    else:
        state = load_state(Path(args.state_file))
        if not state.repos:
            print(f"No catalog in {args.state_file}. Run with --live, or run `job-feed sync` first.")
            return 1
        rows = [(r, r.rows_parsed, r.malformed_row_count, 0, r.is_stale, r.last_error or "")
                for r in state.repos.values()]

    header = ("repo", "class", "track", "category", "rows", "bad", "fixed", "readme commit", "cadence",
              "stale", "license", "note")
    table = [header]
    for repo, n, bad, fixed, stale, note in sorted(rows, key=lambda t: (t[0].classification, t[0].name)):
        table.append((repo.name, repo.classification, repo.role_track, repo.category[:24], str(n), str(bad),
                      str(fixed), _fmt_dt(repo.last_readme_commit_at),
                      _fmt_hours(repo.readme_update_interval_hours), "yes" if stale else "",
                      repo.license_spdx or "none", note or repo.classification_reason[:48]))
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    for i, r in enumerate(table):
        print("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
        if i == 0:
            print("  ".join("-" * w for w in widths))
    by_class: dict[str, int] = {}
    for repo, *_ in rows:
        by_class[repo.classification] = by_class.get(repo.classification, 0) + 1
    total_rows = sum(t[1] for t in rows)
    print(f"\n{len(rows)} repos: " + ", ".join(f"{k} {v}" for k, v in sorted(by_class.items()))
          + f"; {total_rows} job rows. Cadence is the observed median gap between recent README "
            "commits, not a guarantee.")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    state_path, out_dir = Path(args.state_file), Path(args.out_dir)
    state = load_state(state_path)
    client = GitHubClient.from_env()
    now = utc_now()
    try:
        report = run_sync(state, JobrightGitHubAdapter(client, org=args.org), now,
                          refresh_catalog=args.refresh_catalog, force=args.force)
    finally:
        client.close()
    bundle = build_bundle(state, now, baseline_run=report.baseline_run)
    save_state(state, state_path)
    write_bundle(bundle, out_dir)
    m = bundle.manifest
    print(f"sync: fetched {len(report.fetched)}, unchanged {len(report.unchanged)}, "
          f"degraded {len(report.degraded)}, failed {len(report.failed)}, skipped {len(report.skipped)} "
          f"({client.requests} API requests, {client.remaining} left)")
    print(f"listings: {m.counts.total_listings} total, {m.counts.active_listings} active, "
          f"{len(report.merge.new_ids)} new, {len(report.merge.removed_ids)} removed upstream, "
          f"{len(report.pruned)} pruned; recent 7d {m.counts.recent_7d_listings}; "
          f"baseline run: {report.baseline_run}")
    print(f"content_hash {m.content_hash}  shards {len(m.files.job_shards)}  -> {out_dir}")
    for name, err in report.failed.items():
        print(f"  FAILED {name}: {err}")
    for name in report.degraded:
        print(f"  DEGRADED {name}: {state.repos[name].last_error}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    errors = validate_bundle(Path(args.out_dir))
    for e in errors:
        print(f"ERROR {e}")
    print("valid" if not errors else f"{len(errors)} problem(s)")
    return 1 if errors else 0


def cmd_inspect_url(args: argparse.Namespace) -> int:
    from job_feed.probe import probe_url, write_probe_doc

    result = probe_url(args.url)
    for k, v in result.items():
        print(f"{k}: {v}")
    if args.doc:
        write_probe_doc(result, Path(args.doc))
        print(f"\nwrote {args.doc}")
    return 0


def _publisher(args: argparse.Namespace) -> ReleasePublisher:
    return ReleasePublisher(GitHubClient.from_env(), args.repo, tag=args.tag)


def cmd_fetch_state(args: argparse.Namespace) -> int:
    """Start of an Actions run: bring back the last collector state and manifest from the release."""
    pub = _publisher(args)
    state, manifest = pub.fetch_previous()
    pub.client.close()
    if state is None:
        print(f"No previous state in release {args.tag}: this run starts a fresh baseline.")
        return 0
    Path(args.state_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.state_file).write_bytes(state)
    if manifest is not None:
        Path(args.prev_manifest).write_text(manifest.model_dump_json(), encoding="utf-8")
    print(f"Restored {args.state_file} ({len(state):,} bytes)"
          + (f"; previous content_hash {manifest.content_hash}" if manifest else ""))
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    from job_feed.models import Manifest

    out_dir = Path(args.out_dir)
    errors = validate_bundle(out_dir)
    if errors:
        for e in errors:
            print(f"ERROR {e}")
        print("Refusing to publish an invalid bundle.")
        return 1
    prev_path = Path(args.prev_manifest) if args.prev_manifest else None
    previous = Manifest.model_validate_json(prev_path.read_bytes()) if prev_path and prev_path.exists() else None
    pub = _publisher(args)
    try:
        result = pub.publish(bundle_from_dir(out_dir), previous, force=args.force)
    finally:
        pub.client.close()
    if out := os.environ.get("GITHUB_OUTPUT"):  # lets the workflow skip the Pages deploy on a no-op
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"published={'true' if result.status == 'published' else 'false'}\n")
    if result.status == "noop":
        print("No content change since the last publish: nothing uploaded.")
    else:
        print(f"Published to {args.repo}@{args.tag}: uploaded {len(result.uploaded)} "
              f"({', '.join(result.uploaded[:6])}{' …' if len(result.uploaded) > 6 else ''}), "
              f"deleted {len(result.deleted)} obsolete asset(s).")
    return 0


def cmd_pull(args: argparse.Namespace) -> int:
    """Mirror the published feed locally, e.g. for `job-feed serve`."""
    pub = _publisher(args)
    try:
        manifest, fetched = pub.pull(Path(args.out_dir))
    finally:
        pub.client.close()
    if manifest is None:
        print(f"Release {args.tag} has no manifest yet.")
        return 1
    print(f"Feed from {manifest.generated_at:%Y-%m-%d %H:%M} UTC: {manifest.counts.active_listings:,} active; "
          f"downloaded {len(fetched)} file(s), the rest were already current.")
    return 0


def cmd_build_site(args: argparse.Namespace) -> int:
    from job_feed.site import build_site

    info = build_site(Path(args.out_dir), Path(args.site_dir))
    print(f"Job board: {info['open']:,} open jobs, data {info['bytes'] / 1e6:.1f} MB -> {args.site_dir}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import webbrowser

    from job_feed.serve import make_server
    from job_feed.site import build_site

    out_dir, site_dir = Path(args.out_dir), Path(args.site_dir)
    if not (out_dir / "manifest.json").exists():
        print(f"No bundle in {out_dir}: run `job-feed sync` or `job-feed pull` first.")
        return 1
    info = build_site(out_dir, site_dir)
    server = make_server(site_dir, args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Job board preview on {url} ({info['open']:,} open jobs). Ctrl+C to stop.")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="job-feed", description="Private job-feed collector for jobright-ai.")
    p.add_argument("--org", default="jobright-ai")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("discover", help="classify every repo in the org and print an inventory")
    d.add_argument("--live", action="store_true", help="query GitHub now instead of reading saved state")
    d.add_argument("--state-file", default="state/collector-state.json")
    d.set_defaults(func=cmd_discover)

    s = sub.add_parser("sync", help="run one sync pass and write the v1 bundle")
    s.add_argument("--state-file", required=True)
    s.add_argument("--out-dir", required=True)
    s.add_argument("--refresh-catalog", action="store_true", help="re-classify every repo now")
    s.add_argument("--force", action="store_true", help="ignore ETags and commit SHAs; re-read everything")
    s.set_defaults(func=cmd_sync)

    v = sub.add_parser("validate", help="integrity + privacy checks on a bundle")
    v.add_argument("--out-dir", required=True)
    v.set_defaults(func=cmd_validate)

    i = sub.add_parser("inspect-url", help="probe one jobright.ai job URL and document what it serves")
    i.add_argument("url")
    i.add_argument("--doc", help="also write the result to this Markdown file")
    i.set_defaults(func=cmd_inspect_url)
    repo = os.environ.get("GITHUB_REPOSITORY", "sanketmuchhala/jobboard")
    for name, func, help_ in (("fetch-state", cmd_fetch_state, "download the last collector state + manifest"),
                              ("publish", cmd_publish, "validate, then publish the bundle to the rolling release"),
                              ("pull", cmd_pull, "download the published feed into a local folder")):
        c = sub.add_parser(name, help=help_)
        c.add_argument("--repo", default=repo)
        c.add_argument("--tag", default="latest-feed")
        c.set_defaults(func=func)
        if name == "fetch-state":
            c.add_argument("--state-file", required=True)
            c.add_argument("--prev-manifest", required=True)
        elif name == "publish":
            c.add_argument("--out-dir", required=True)
            c.add_argument("--prev-manifest")
            c.add_argument("--force", action="store_true", help="upload even if content is unchanged")
        else:
            c.add_argument("--out-dir", default="feed")

    b = sub.add_parser("build-site", help="build the static job board from a bundle")
    b.add_argument("--out-dir", required=True)
    b.add_argument("--site-dir", default="site")
    b.set_defaults(func=cmd_build_site)

    w = sub.add_parser("serve", help="build the job board and preview it on 127.0.0.1")
    w.add_argument("--out-dir", default="out")
    w.add_argument("--site-dir", default="site")
    w.add_argument("--port", type=int, default=8787)
    w.add_argument("--open", action="store_true", help="open it in the browser")
    w.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
