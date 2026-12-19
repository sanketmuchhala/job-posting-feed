"""`job-feed` command line."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from job_feed.adapters.jobright_github import JobrightGitHubAdapter, cadence_hours
from job_feed.github import GitHubClient
from job_feed.models import CollectorState, utc_now
from job_feed.publisher import build_bundle, load_state, save_state, write_bundle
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
    write_probe_doc(result, Path(args.doc))
    for k, v in result.items():
        print(f"{k}: {v}")
    print(f"\nwrote {args.doc}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import webbrowser

    from job_feed.serve import make_server

    out_dir = Path(args.out_dir)
    server = make_server(out_dir, args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Dashboard on {url} (local only), reading {out_dir.resolve()}. Ctrl+C to stop.")
    if not (out_dir / "manifest.json").exists():
        print("No bundle there yet: run `job-feed sync` first, or the pages will say so.")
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
    i.add_argument("--doc", default="docs/jobright_url_probe.md")
    i.set_defaults(func=cmd_inspect_url)
    w = sub.add_parser("serve", help="local dashboard for a bundle (127.0.0.1 only)")
    w.add_argument("--out-dir", default="out")
    w.add_argument("--port", type=int, default=8787)
    w.add_argument("--open", action="store_true", help="open it in the browser")
    w.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
