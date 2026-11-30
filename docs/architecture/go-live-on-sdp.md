# Going live on the SURF Developer Platform

The software is public and released. The repository is on GitHub, and PyPI carries
`surf-agentic-base`. The service does not run on the platform yet. This page gives the steps to
get it there, taken from the platform's own onboarding documentation.

## What the deployment repository is

The deployment repository is this repository plus SURF's private overlay. `scripts/overlay.py`
composes the two, and merging `main` keeps the result current. The overlay carries everything that
says where the software runs: the pipeline definition that includes the platform's pipeline
component for Python applications, the Flux and Kustomize manifests per environment, the
Backstage catalogue entry, the owners file, the platform's Renovate configuration, and this
runbook's site-specific half. See `deployment-overlay.md` for the contract and the commands.

On the software side, the service was built from the platform's FastAPI template, so its layout,
Dockerfile and Helm chart are the platform's. The chart derives its grace period from the request
timeout, and the registries are build arguments.

## What a person has to do

1. **Access.** Get a platform forge account through SURFconext, and ask SURF's internal IT service
   desk in a ticket to activate it. Then get permission to create a project in the target group.
2. **Create the project.** Repository and group settings live in the platform's GitLab
   configuration repository and are applied by GitOps, so the project is created by a merge
   request to that repository. Create it in the group that owns the AI Factory work, and never in
   a personal namespace.
3. **Compose and push.** Run `overlay.py compose` against the released tag, then push to the new
   project. The overlay's `sync-upstream` job keeps it current afterwards and opens a merge
   request per sync.
4. **Request a tenant** through the developer portal's self-service form: a namespace, access,
   PostgreSQL and S3 object storage. The platform team reviews it.
5. **Accept the SURFconext invite** that comes with team membership. Set up `kubectl` with the
   kubelogin plugin.
6. **Match the names.** `project_name`, `tenant_namespace` and `helm_release_name` in the
   overlay's pipeline read `surf-agentic-base` and `services-surf-agentic-base`. They must match
   the tenant that is granted.
7. **Point `database_url` at the tenant PostgreSQL** through the platform's secret management, in
   the Secret the chart's `envFromSecret` names. The chart runs `agentic-base-migrate` as a
   pre-install and pre-upgrade hook, and the service refuses to start against an older schema.
   SQLite is for local development only.
8. **Issue a token per writer** in `API_TOKENS`, through the same secret management, each mapped
   to the tenants that writer records for. A writer that runs an authoritative scorer or records
   a person's decisions gets the object shape with those sources under `label_sources`. Every
   other token gets the plain list and can record only diagnostic outcomes. By design, the service
   refuses every data request until `API_TOKENS` is set.
9. **Name the ingress controller's addresses** in `config.forwardedAllowIps`. The service trusts
   forwarded client addresses from those only. If the setting is empty, every log line and trace
   names the proxy as the client.
10. **Push, and let the pipeline deploy** to development first, then promote.

## What to settle before it is useful

**Where the execution plane lives.** The platform's Kubernetes is the right home for this
service: the API, the record store, the validity checks. Agent runs execute on batch-scheduled
HPC. So the service needs an authenticated path from a platform namespace to a Slurm cluster.
Four clients for that exist at SURF today, and none is shared. The survey and the proposal are in
`archive/docs/architecture/blocks.md`, under the hpc block. This needs agreement with the
platform team and the cluster owners.

**Secrets never reach a job script.** A user's model credential or object-store key must not be
interpolated into a submitted script or exported into a job environment on a shared filesystem.
The platform has a secret-management guide, and the execution plane has to follow it. Settle this
before a service runs on top of the execution plane. The larger form of the same question is
delegated credentials: an agent acting for a person needs a token issued for that person and that
session. The plan in `archive/docs/architecture/blocks.md` is to design it together with SRAM,
which issues the token, before any agent that SURF runs goes live.

**Redaction.** Set `REDACTION=names` before the tenant sees personal data. The primary detector is
a model on AI-hub, SURF's inference service. Its settings are `REDACTION_LLM_URL`,
`REDACTION_LLM_MODEL`, and the key through the platform's secret management into
`REDACTION_LLM_API_KEY`. The service's tenant needs an AI-hub grant for that model. Without the
grant, AI-hub answers 403 and every write uses the fallback detector, GLiNER. Install `gliner` and
`torch` in the image, and put the model at its pinned revision in the image too, so nothing is
downloaded at start. Give the pod a GPU if one is available, because on CPU a long transcript
delays the write by tens of seconds. Put the site's cluster and service names in
`REDACTION_ALLOW_LIST` in the overlay, never in this repository. `redaction.md` has the
measurements and what happens when both detectors fail.

**Retention.** `agentic-base-retention sweep` erases transcripts older than each tenant's policy
and records every erasure in the audit log. Run it once without `--apply` to see what it would
erase. The chart runs it nightly when `retention.enabled` is set, with the policies in
`retention.policies` or `RETENTION_POLICIES`. The deployment still needs the policies themselves,
agreed per tenant and each at least 183 days, and a decision on who is told what was erased. To
erase a run at a person's request, use `agentic-base-retention erase --run-id ... --reason ...`.

**What the tenant sets.** Every run carries the class of data it touched and the isolation tier
it ran under. Today the writer states both. On the platform the tenant's use case should set
them, so the service needs a place in the tenant configuration to read them from.

## What the platform enforces regardless

- Containers do not run as root; admission policy enforces it.
- Namespaces carry resource quotas, small by default.
- Dependency vulnerabilities are tracked and gated in the pipeline.
- Settings changed by hand outside GitOps are reverted.
