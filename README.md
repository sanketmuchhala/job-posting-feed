# job-posting-feed

Private personal job-feed collector. It discovers job listings from the public `jobright-ai` GitHub repositories, normalizes and deduplicates them into a versioned JSON contract (`v1`), and publishes them hourly to a rolling GitHub Release (`latest-feed`) for Customize-Resume to consume.

Nothing is built yet. The full build spec is in [`docs/blueprint.md`](docs/blueprint.md).
