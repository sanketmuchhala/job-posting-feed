"""Technology tags and AI coding-tool mentions from a job's title and description. Deterministic, no LLM.

stack_tags: whole-word, case-insensitive matches against TAGS (canonical tag -> spellings). Short or
ambiguous words ("go", "rust", "swift", "spark", "c") require a technical context word nearby or a
distinctive spelling ("golang"), so "go to market" or "swift delivery" never tag.

ai_coding_tools: employer mentions of 2026 coding agents, for the /stats "coding-agent race" chart:
  claude-code     "Claude Code"
  cursor          "Cursor" the editor, not a database/pagination/mouse/text cursor
  github-copilot  "GitHub Copilot" (or "Copilot" next to GitHub/code)
  codex           "OpenAI Codex" / "Codex CLI"
  mcp             "Model Context Protocol", or "MCP" (upper case) with an AI or tool-integration term within
                  120 characters (agent, LLM, AI, Claude, RAG, A2A, tools, integrations, connectors, servers, or
                  "MCP tools/apps/servers/-based"). The window was a whole sentence, and descriptions without
                  sentence breaks made that as wide as the page. Checked against every match in a 12,948-role
                  snapshot (2026-12-20): no other meaning of "MCP" (certification, chip package) occurs.
A tool named in a list of customers or brands ("trusted by Cursor, ...", "companies like Cursor") is not a
mention of using it, so it does not count.
"""

from __future__ import annotations

import re

# canonical tag -> extra spellings (the tag itself, with "-" read as space or hyphen, always counts)
TAGS: dict[str, tuple[str, ...]] = {
    # languages
    "python": (), "java": (), "javascript": (), "typescript": (), "golang": ("go lang",), "rust": (),
    "c++": ("cpp",), "c#": ("csharp", "c sharp"), "ruby": (), "php": (), "scala": (), "kotlin": (),
    "swift": (), "objective-c": ("objc",), "elixir": (), "erlang": (), "haskell": (), "clojure": (), "ocaml": (),
    "f#": (), "r-lang": ("rstudio", "r programming", "r language", "python and r", "r and python", "python or r"),
    "julia": (), "perl": (), "lua": (), "dart": (), "zig": (), "solidity": (), "sql": (),
    "bash": ("shell scripting",), "powershell": (), "matlab": (), "fortran": (), "cobol": (), "groovy": (),
    "verilog": (), "systemverilog": (), "vhdl": (), "assembly": (), "webassembly": ("wasm",), "cuda": (),
    "triton": (), "mojo": (),
    # frontend
    "react": ("react.js", "reactjs"), "next.js": ("nextjs",), "vue": ("vue.js", "vuejs"), "nuxt": (),
    "angular": (), "svelte": ("sveltekit",), "solidjs": (), "remix": (), "astro": (), "redux": (), "graphql": (),
    "apollo": (), "tailwind": ("tailwindcss",), "css": (), "html": (), "sass": ("scss",), "webpack": (),
    "vite": (), "storybook": (), "jest": (), "cypress": (), "playwright": (), "selenium": (), "d3": ("d3.js",),
    "three.js": ("threejs",), "webgl": (), "webgpu": (),
    # mobile
    "ios": (), "android": (), "react-native": (), "flutter": (), "swiftui": (), "jetpack-compose": (),
    "xcode": (),
    # backend frameworks
    "node": ("node.js", "nodejs"), "deno": (), "bun": (), "express.js": ("expressjs",), "nestjs": (),
    "fastapi": (), "django": (), "flask": (), "rails": ("ruby on rails",), "spring-boot": ("spring framework",),
    "laravel": (), ".net": ("dotnet", "asp.net"), "grpc": (), "rest-api": ("restful", "rest apis"), "protobuf": (),
    "thrift": (), "tokio": (), "actix": (), "phoenix-framework": (), "celery": (), "sidekiq": (),
    # data stores
    "postgresql": ("postgres",), "mysql": (), "mariadb": (), "sqlite": (), "mongodb": ("mongo",), "redis": (),
    "cassandra": (), "scylladb": (), "dynamodb": (), "elasticsearch": (), "opensearch": (), "clickhouse": (),
    "snowflake": (), "bigquery": (), "redshift": (), "databricks": (), "cockroachdb": (), "neo4j": (),
    "couchbase": (), "memcached": (), "etcd": (), "foundationdb": (), "timescaledb": (), "duckdb": (),
    "pinecone": (), "weaviate": (), "milvus": (), "qdrant": (), "pgvector": (), "chromadb": (),
    "vector-database": ("vector db", "vector databases"),
    # data / streaming
    "kafka": (), "pulsar": (), "kinesis": (), "rabbitmq": (), "nats": (), "spark": ("pyspark", "apache spark"),
    "flink": (), "apache-beam": (), "airflow": (), "dagster": (), "prefect": (), "dbt": (),
    "hadoop": (), "apache-hive": (), "presto": (), "trino": (), "iceberg": ("apache iceberg",), "delta-lake": (),
    "parquet": (), "pandas": (), "polars": (), "numpy": (), "scipy": (), "jupyter": (), "tableau": (),
    "looker": (), "power-bi": (), "fivetran": (), "airbyte": (), "debezium": (), "etl": (), "data-warehouse": (),
    "data-lake": (),
    # ML / AI
    "pytorch": (), "tensorflow": (), "jax": (), "keras": (), "scikit-learn": ("sklearn",), "xgboost": (),
    "lightgbm": (), "hugging-face": ("huggingface", "transformers library"), "langchain": (), "llamaindex": (),
    "vllm": (), "tensorrt": (), "onnx": (), "kubeflow": (), "mlflow": (), "weights-and-biases": (
        "wandb", "weights & biases"), "llm": ("llms", "large language models", "large language model"),
    "rag": ("retrieval augmented generation", "retrieval-augmented generation"), "fine-tuning": ("finetuning",),
    "rlhf": (), "transformers": (), "diffusion-models": (), "computer-vision": (), "nlp": (
        "natural language processing",), "reinforcement-learning": (), "deep-learning": (), "machine-learning": (),
    "mlops": (), "llmops": (), "evals": (), "embeddings": (), "openai-api": (), "anthropic-api": (),
    "prompt-engineering": (), "agents": ("ai agents", "agentic"),
    # cloud / infra
    "aws": ("amazon web services",), "gcp": ("google cloud",), "azure": (), "kubernetes": ("k8s",),
    "docker": (), "terraform": (), "pulumi": (), "ansible": (), "helm-charts": ("helm chart",),
    "argocd": ("argo cd",), "istio": (),
    "envoy-proxy": (), "linkerd": (), "nginx": (), "linux": (), "unix": (), "serverless": (), "aws-lambda": (),
    "cloudflare-workers": (), "ec2": (), "s3": (), "ecs": (), "eks": (), "gke": (), "openshift": (),
    "hashicorp-nomad": (), "hashicorp-consul": (), "hashicorp-vault": (), "packer": (), "jenkins": (),
    "github-actions": (),
    "gitlab-ci": (), "circleci": (), "buildkite": (), "bazel": (), "ci/cd": ("cicd",), "gitops": (),
    "prometheus": (), "grafana": (), "datadog": (), "opentelemetry": (), "jaeger": (), "splunk": (),
    "new-relic": (), "pagerduty": (), "sre": ("site reliability",), "observability": (), "ebpf": (),
    "networking": (), "tcp/ip": (), "dns": (), "bgp": (), "cdn": (), "load-balancing": (),
    # security
    "iam": (), "oauth": (), "oidc": (), "saml": (), "zero-trust": (), "siem": (), "soc2": ("soc 2",),
    "penetration-testing": ("pentesting", "pen testing"), "appsec": ("application security",),
    "threat-modeling": (), "cryptography": (), "pki": (), "vulnerability-management": (), "sast": (), "dast": (),
    "edr": (), "incident-response": (),
    # systems / platforms
    "distributed-systems": (), "microservices": (), "event-driven": (), "embedded": (), "firmware": (),
    "rtos": (), "fpga": (), "kernel": (), "compilers": ("compiler",), "llvm": (), "gpu": (), "hpc": (),
    "blockchain": (), "web3": (), "ethereum": (), "unity3d": ("unity engine",), "unreal-engine": (), "opengl": (),
    "vulkan": (), "ros": (), "salesforce": (), "sap": (), "servicenow": (), "shopify": (), "stripe-api": (),
    "git": (), "jira": (), "figma": (), "openapi": ("swagger",), "websockets": ("websocket",), "oauth2": (),
}

# Ambiguous tags: only tagged with a nearby technical context word (same sentence).
CONTEXT = re.compile(r"\b(programming|language|languages|code|coding|developer|engineer|engineering|software|"
                     r"backend|frontend|stack|framework|experience with|proficien\w*|written in|services|"
                     r"libraries|systems)\b", re.I)
AMBIGUOUS = {"rust", "swift", "julia", "dart", "ruby", "remix", "astro", "bun", "ros", "spark", "iam", "sap",
             "git", "jax", "rag", "evals", "agents", "triton", "mojo", "apollo", "redux", "node", "scala", "elixir",
             "assembly", "transformers", "embeddings", "networking", "kernel", "embedded", "dns", "cdn", "s3",
             "ecs", "ec2", "css", "html", "sql", "linux", "unix", "vue", "angular", "react", "flutter", "gpu",
             "ios", "android", "kotlin", "java", "rails", "nuxt", "deno", "nats", "pulsar", "presto", "looker",
             "dbt", "etl", "beam", "hive", "ray", "grpc", "graphql", "lua", "perl", "dagster", "prefect", "vite"}
# Plain "Go" only as a language: "Go" capitalised next to a context word, or "Golang".
_GO = re.compile(r"\bGo\b(?=[\s,/)]*(?:\(golang\)|,|/|\band\b|\bor\b|\bprogramming|\bdeveloper|\bengineer|\bservices|"
                 r"\bbackend|\bmicroservices|\bcode))")


def _spellings(tag: str, extra: tuple[str, ...]) -> list[str]:
    out = {tag, tag.replace("-", " ")}
    out.update(extra)
    return sorted(out, key=len, reverse=True)


def _pattern(words: list[str]) -> re.Pattern[str]:
    alts = "|".join(re.escape(w).replace(r"\ ", r"[\s-]") for w in words)
    # word boundaries that also work for tags ending in symbols (c++, c#, .net, ci/cd)
    return re.compile(rf"(?<![\w.+#/-])(?:{alts})(?![\w+#]|\.\w)", re.I)


_COMPILED = [(tag, _pattern(_spellings(tag, extra))) for tag, extra in TAGS.items()]
_WORD = re.compile(r"[a-z0-9]+")
# A tag can only match if the first word of one of its spellings occurs in the text, so the (much cheaper)
# word-set test skips almost every regex. Same results, about 10x faster.
_KEYS = {tag: {_WORD.findall(sp.lower())[0] for sp in _spellings(tag, extra) if _WORD.findall(sp.lower())}
         for tag, extra in TAGS.items()}
_SENTENCE = re.compile(r"(?<=[.!?\n])\s+")


def stack_tags(title: str, description: str, limit: int = 25) -> list[str]:
    text = f"{title}\n{description or ''}"
    found: dict[str, int] = {}
    words = set(_WORD.findall(text.lower()))
    compiled = [(tag, rx) for tag, rx in _COMPILED if _KEYS[tag] & words]
    sentences = _SENTENCE.split(text) if any(tag in AMBIGUOUS for tag, _ in compiled) else []
    for tag, rx in compiled:
        if tag in AMBIGUOUS or tag in {"golang"}:
            continue
        m = rx.search(text)
        if m:
            found[tag] = m.start()
    for tag, rx in compiled:
        if tag not in AMBIGUOUS:
            continue
        for s in sentences:
            m = rx.search(s)
            if m and CONTEXT.search(s):
                found.setdefault(tag, text.find(s) + m.start())
                break
    golang = re.search(r"\bgolang\b", text, re.I) or _GO.search(text)
    if golang:
        found["golang"] = golang.start()
    return [t for t, _ in sorted(found.items(), key=lambda kv: kv[1])][:limit]


AI_TOOLS: list[tuple[str, re.Pattern[str]]] = [
    ("claude-code", re.compile(r"\bclaude[\s-]code\b", re.I)),
    ("cursor", re.compile(r"\bcursor\b(?!\s*(?:-|\s)?(?:sql|database|db|mouse|text|pagination|position|"
                          r"based|pointer|movement|blink|key|object|variable))(?<!pagination cursor)", re.I)),
    ("github-copilot", re.compile(r"\bgithub[\s-]copilot\b|\bcopilot\b(?=[^.\n]{0,40}\b(code|coding|github|"
                                  r"ide|developer)\b)", re.I)),
    ("codex", re.compile(r"\bopenai[\s-]codex\b|\bcodex[\s-]cli\b|\bcodex\b(?=[^.\n]{0,30}\b(agent|openai|"
                         r"cli|coding)\b)", re.I)),
]
_MCP_LONG = re.compile(r"\bmodel context protocol\b", re.I)
_MCP = re.compile(r"\bMCP\b")  # the acronym as written; "mcp" in lowercase is usually something else
_MCP_STRONG = re.compile(r"\b(?:agents?|agentic|llms?|ai|genai|claude|anthropic|cursor|rag|a2a|tool[\s-]?(?:use|usage|"
                         r"calling|calls?)|tools?|tooling|integrations?|connectors?|servers?)\b|"
                         r"\bmcp[\s-]+(?:servers?|clients?|tools?|apps?|integrations?|ecosystem|based|style|gateway|proxy)\b",
                         re.I)
MCP_WINDOW = 120
# Other meanings of the acronym: Microsoft Certified Professional, multi-chip package.
_MCP_OTHER = re.compile(r"\b(?:certifi\w*|certified|microsoft|multi[\s-]?chip|chip package)\b", re.I)
# "Trusted by Cursor, ...", "AI companies like Cursor, Lovable", "brands such as Meta, Cursor": a customer list.
_TOOL_WORDS = r"\b(?:use|uses|using|used|tools?|tooling|assistants?|coding|agents?|editors?|ide|experience)\b"
_CUSTOMER_LIST = re.compile(
    rf"(?:\btrusted by|\bused by|\b(?:customers|clients|brands|companies|startups|innovators|leaders|partners)\b"
    rf"(?:(?!{_TOOL_WORDS})[^.\n]){{0,40}}?\b(?:such as|like|including|include)\b)"
    rf"(?:(?!{_TOOL_WORDS})[^.\n])*$", re.I)


def _customer_list(text: str, start: int) -> bool:
    """True when the words just before a tool name introduce a list of customers or brands."""
    return bool(_CUSTOMER_LIST.search(text[max(0, start - 100):start]))
# Things that are not the editor even when "cursor" stands alone: "database cursor", "move the cursor".
_CURSOR_NOT_EDITOR = re.compile(r"\b(sql|database|db|pagination|mouse|text|move the|blinking)\s+cursors?\b", re.I)


def ai_coding_tools(title: str, description: str) -> list[str]:
    text = f"{title}\n{description or ''}"
    out = []
    for name, rx in AI_TOOLS:
        for m in rx.finditer(text):
            if name == "cursor" and _CURSOR_NOT_EDITOR.search(text[max(0, m.start() - 20):m.end()]):
                continue
            if _customer_list(text, m.start()):
                continue
            out.append(name)
            break
    if _MCP_LONG.search(text) or any(
            _MCP_STRONG.search(text[max(0, m.start() - MCP_WINDOW):m.end() + MCP_WINDOW])
            and not _MCP_OTHER.search(text[max(0, m.start() - 40):m.end() + 40]) for m in _MCP.finditer(text)):
        out.append("mcp")
    return out
