# Observability: what the service emits, and where to point it

The service emits three signals over three standard channels. An operator configures it the way
they configure every other OpenTelemetry service.

| signal | mechanism | configured by |
|---|---|---|
| logs | structlog, one JSON line per record, a correlation id per request | `LOG_JSON_FORMAT`, `LOG_LEVEL` |
| metrics | Prometheus, via the FastAPI instrumentator | `METRICS_PORT`, or scrape the app |
| traces | OpenTelemetry SDK: HTTP server spans, and every MCP call the SDK traces | the standard `OTEL_*` variables below |

The service opens no agent or LLM spans, because it keeps the record and runs no agent. It makes
one model call, to the redaction detector when `REDACTION` is `names`. The service opens no span
for that call, and writes its outcome on the record itself, in `redaction` and
`extra.redaction`. The span vocabulary in `agentic_base.observability.conventions` is for a
consumer that runs an agent and wants its spans labelled the way Phoenix, Langfuse and LangSmith
read them.

## Traces: the variables

```bash
OTEL_SDK_DISABLED=true                       # off
OTEL_SERVICE_NAME=runs-referee               # default: surf-agentic-base
OTEL_TRACES_EXPORTER=otlp|console|none       # default: otlp when either endpoint variable is set, else none
OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318
OTEL_EXPORTER_OTLP_HEADERS=key=value,key2=value2
```

With no exporter and no endpoint, spans are recorded and dropped. That is the one configuration
that drops spans without a warning. `configure_tracing` returns the provider, so a caller can
check which configuration took effect. An unknown exporter name is refused, and is never read as
`none`.

## Recipes

Each block below is held by a test (`tests/observability/test_recipes.py`) that sets these
variables and checks the exporter the SDK builds from them: the endpoint it will post to and the
headers it will send. The test covers this service's side and does not contact any backend.

### An OpenTelemetry Collector, Jaeger, or Grafana Tempo

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
```

The HTTP exporter appends `/v1/traces`.

### Langfuse

Langfuse ingests OTLP over HTTP at `/api/public/otel`, authenticated with a Basic header built
from a public and a secret key.

```bash
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=https://cloud.langfuse.com/api/public/otel/v1/traces
OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic $(printf '%s:%s' "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64 -w0)"
```

The traces-specific variable is used as given. The generic
`OTEL_EXPORTER_OTLP_ENDPOINT=https://cloud.langfuse.com/api/public/otel` reaches the same path,
because the exporter appends `/v1/traces` to it. Set one of the two. For a self-hosted
Langfuse replace the host.

### Arize Phoenix

Phoenix ingests OTLP over HTTP on its own port.

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://phoenix:6006
```

A hosted Phoenix needs an API key: `OTEL_EXPORTER_OTLP_HEADERS="api_key=$PHOENIX_API_KEY"`.

## A tool server's calls

A tool server built on the library half keeps its own record of each call it serves: one JSON
line per call, in a local file, with no service involved. `agentic-base calls` reads it back. The
README's section on building a tool server shows the output and where the file is. Each line
carries the trace and span ids of its call. When the server also exports spans, those ids match
a line in the file to its span in Jaeger or Tempo.

## Provenance is a separate export

`GET /runs/{run_id}/provenance?format=...` returns a run's provenance in W3C PROV, OpenLineage or
a Process Run Crate. An export into MLflow comes from `agentic-base-mlflow`, which reads a tenant
from the service's database, or from `agentic_base.provenance.mlflow_export`. These exports record
what a run was. The signals above record what this service did while it served requests.
