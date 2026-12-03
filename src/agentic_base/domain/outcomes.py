"""Outcome vocabulary and the rules that read it.

Split out of ``run_record`` so that a consumer can adopt the *discipline* without adopting our
*storage*. The table in ``run_record`` is one implementation of a record; `agentic-env` already
has its own, holds it in SQLite inside task containers, and is not going to exchange it for a
Postgres model. If applying these rules required our table, the rules would not travel, and a
base layer whose contribution does not travel is a second copy of the code it meant to replace.

So everything here is either a value or a function over a structural protocol. Anything with a
``status``, a ``resolved`` and a ``label_source`` can be judged by it.

On the vocabulary itself. MLflow's assessment model already records who produced a judgement,
typed as human, LLM judge, or code, and attaches it to the trace. That is the same instinct and
it arrived first, so this is not a new idea and should not be presented as one. Two things it
does not do:

* Its taxonomy separates judgements by *modality*. A convenience checker and the benchmark's own
  authoritative harness are both ``CODE`` to it, and those two disagreed on a measured corpus in
  both directions, with the flattering direction accounting for roughly a quarter of the
  disagreements. Modality does not tell you whether a number may be cited. Authority does.
* Its source field is optional and additive, and an optional provenance field is not supplied.
  That second half is an argument by analogy and must be stated as one: **MLflow did not produce
  the corpus below.** We ran the experiment on ourselves, with our own optional field, and across
  33 trace stores holding 10,920 outcomes 4,742 named no scorer and not one named the
  authoritative one. Forty-three percent empty is what optional provenance looks like at scale
  rather than a failure of diligence, and nothing about that mechanism is specific to our
  implementation of it.

Hence :class:`LabelAuthority`, which is the axis MLflow lacks, and a create model that refuses
the write. ``mlflow_source_type`` maps our vocabulary onto theirs so a record can be exported
into their schema without inventing a private dialect.
"""

from __future__ import annotations

import enum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LabelSource(str, enum.Enum):
    """Who decided this run's outcome.

    Benchmarks bring their own scorers and most of these names come from them, but a service
    agent's outcomes are decided too: by the person who used it, by a model asked to judge, or
    by someone whose decision is the reference. Each has a name here, and only the last kind is
    citable.
    """

    UNLABELLED = "unlabelled"
    SELF_REPORTED = "self_reported"
    """The agent's own claim. Never citable; an agent grading itself is not a measurement."""

    CONVENIENCE_VERIFIER = "convenience_verifier"
    """An in-tree check. Useful as a diagnostic, not as a score: such checks have been
    measured erring at rates that differ several-fold across arms, which does not cancel in a
    contrast."""

    OFFICIAL_HARNESS = "official_harness"
    """The benchmark's own authoritative scorer, published as such: the SWE-bench harness."""

    BENCHMARK_GRADER = "benchmark_grader"
    """A benchmark's own grader where the benchmark ships no separate harness: a tau environment
    reward, a Terminal-Bench grader, an ARE validator. Authoritative for that benchmark, and
    named apart from the harness because a reader must not assume the SWE-bench calibration."""

    HUMAN = "human"
    """A person whose judgement is the reference for this label: an annotator working to stated
    criteria, or a reviewer whose decision is the outcome. Not a passing thumbs-up."""

    USER_FEEDBACK = "user_feedback"
    """The person the agent worked for said whether it helped: a rating, an accepted or rejected
    suggestion. Worth recording and worth watching, and not a measurement: people rate what they
    wanted to hear, and the ones who rate are not a sample."""

    MODEL_JUDGE = "model_judge"
    """A model other than the agent scored the outcome. Informative, and not citable until that
    judge has been calibrated against a reference on the same kind of work."""


CITABLE_LABEL_SOURCES = frozenset(
    {LabelSource.OFFICIAL_HARNESS, LabelSource.BENCHMARK_GRADER, LabelSource.HUMAN}
)
"""Sources whose labels may be reported as results. Everything else is a diagnostic."""


class LabelAuthority(str, enum.Enum):
    """Whether a judgement may be cited, independent of what produced it.

    The axis a modality taxonomy cannot express. Two scorers that are both code, run on the same
    artifact, can disagree in both directions; which of them a result may quote is a property of
    their standing, not of their implementation.
    """

    NONE = "none"
    DIAGNOSTIC = "diagnostic"
    """Informative, and not reportable. A floor for a single arm at best, never a contrast."""

    AUTHORITATIVE = "authoritative"


_AUTHORITY: dict[LabelSource, LabelAuthority] = {
    LabelSource.UNLABELLED: LabelAuthority.NONE,
    LabelSource.SELF_REPORTED: LabelAuthority.DIAGNOSTIC,
    LabelSource.CONVENIENCE_VERIFIER: LabelAuthority.DIAGNOSTIC,
    LabelSource.OFFICIAL_HARNESS: LabelAuthority.AUTHORITATIVE,
    LabelSource.BENCHMARK_GRADER: LabelAuthority.AUTHORITATIVE,
    LabelSource.HUMAN: LabelAuthority.AUTHORITATIVE,
    LabelSource.USER_FEEDBACK: LabelAuthority.DIAGNOSTIC,
    LabelSource.MODEL_JUDGE: LabelAuthority.DIAGNOSTIC,
}

_MLFLOW_SOURCE_TYPE: dict[LabelSource, str] = {
    LabelSource.UNLABELLED: "CODE",
    LabelSource.SELF_REPORTED: "LLM_JUDGE",
    LabelSource.CONVENIENCE_VERIFIER: "CODE",
    LabelSource.OFFICIAL_HARNESS: "CODE",
    LabelSource.BENCHMARK_GRADER: "CODE",
    LabelSource.HUMAN: "HUMAN",
    LabelSource.USER_FEEDBACK: "HUMAN",
    LabelSource.MODEL_JUDGE: "LLM_JUDGE",
}


def authority_of(source: LabelSource) -> LabelAuthority:
    """The standing of a label from this source."""
    return _AUTHORITY[source]


def mlflow_source_type(source: LabelSource) -> str:
    """The MLflow assessment source type this maps onto.

    Three of our five sources collapse to ``CODE`` there, which is exactly the information loss
    :class:`LabelAuthority` exists to carry. Export through this, and carry the authority beside
    it as metadata, rather than minting a private vocabulary for something a standard already
    names.
    """
    return _MLFLOW_SOURCE_TYPE[source]


class RunStatus(str, enum.Enum):
    """Terminal disposition of the run itself, independent of its outcome label."""

    COMPLETED = "completed"
    FAILED = "failed"
    """The agent ran and did not succeed. A measurement."""

    INFRASTRUCTURE_ERROR = "infrastructure_error"
    """Something outside the agent broke. Not a measurement; excluded, and the exclusion is
    counted per arm."""

    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


EXCLUDED_STATUSES = frozenset(
    {RunStatus.INFRASTRUCTURE_ERROR, RunStatus.TIMEOUT, RunStatus.CANCELLED}
)
"""Statuses that remove a run from its arm's denominator. Each is an exclusion channel whose
per-arm rate must be checked before any contrast is reported."""


@runtime_checkable
class Judgeable(Protocol):
    """What the rules below need from a record, and nothing more.

    Structural on purpose. A consumer keeps its own row type and still gets the rules.
    """

    @property
    def status(self) -> RunStatus: ...

    @property
    def failure_kind(self) -> str: ...

    @property
    def resolved(self) -> bool | None: ...

    @property
    def label_source(self) -> LabelSource: ...

    @property
    def degraded(self) -> bool: ...


def is_excluded(record: Judgeable) -> bool:
    """Whether this run leaves its arm's denominator."""
    return record.status in EXCLUDED_STATUSES


def exclusion_channel(record: Judgeable) -> str:
    """The channel by which it left, or ``included``."""
    if not is_excluded(record):
        return "included"
    return record.failure_kind or record.status.value


def is_citable(record: Judgeable) -> bool:
    """Whether this run's outcome may be reported as a result.

    Requires a label, from a source with authority, produced by an instrument that was working.
    The third clause is the one people drop: a scorer that failed open returns a result-shaped
    answer, and without the flag it is indistinguishable afterwards from one that ran.
    """
    return (
        record.resolved is not None
        and authority_of(record.label_source) is LabelAuthority.AUTHORITATIVE
        and not record.degraded
    )


class DataClass(str, enum.Enum):
    """What class of data a run touched. Set per tenant or per run, never by the agent.

    The level selects the isolation tier, the logging depth and the retention; that is the rule
    the healthcare advice asked for and it can only be applied if the class is recorded.
    """

    UNCLASSIFIED = "unclassified"
    """Not stated. Its own population: a reader must not assume it means public."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    PERSONAL = "personal"
    """Personal data under the GDPR."""

    HEALTH = "health"
    """Personal health data. NEN 7510 territory if the platform processes it itself."""


class IsolationTier(str, enum.Enum):
    """The platform's isolation tier the run executed under."""

    UNSPECIFIED = "unspecified"
    COMMUNITY = "community"
    VIRTUALISED = "virtualised"
    ISOLATED = "isolated"


SENSITIVE_CLASSES = frozenset({DataClass.PERSONAL, DataClass.HEALTH})
"""Classes that may not run on the community tier."""


class Approval(BaseModel):
    """A person said yes to an action, and the record keeps that beside the run.

    Human oversight under the AI Act and the evidence NIS2 asks for are this: not a prompt that
    was shown, but who decided what, when.
    """

    action: str
    """What was approved: a repository write, a job submission, a message sent for someone."""

    decision: str
    """approved, refused, or overridden."""

    by: str
    """The person's identity, as the federation names it."""

    at: str
    """When, ISO 8601."""

    note: str = ""


class LabelUpdate(BaseModel):
    """Back-fill an outcome. The scorer is mandatory, under the same rule the create model
    enforces: a label attached later is still a label, and one naming no scorer would poison
    every reader that re-validates the stored row."""

    resolved: bool
    label_source: LabelSource
    instrument: str = ""
    degraded: bool = False

    @model_validator(mode="after")
    def an_outcome_requires_a_source(self) -> LabelUpdate:
        """Refuse a label whose scorer is not named."""
        if self.label_source is LabelSource.UNLABELLED:
            raise ValueError(
                "the label names no scorer: label_source is unlabelled. Name the scorer "
                "that decided, or do not attach a label."
            )
        return self


class Sampling(BaseModel):
    """How the model was asked to generate. None means the request left it to the server.

    Two runs of one model at different temperatures are not the same experiment, and a seed is
    what makes a sampled run repeatable at all. The names follow OpenTelemetry's
    ``gen_ai.request.*`` attributes.
    """

    model_config = ConfigDict(extra="forbid")

    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    seed: int | None = None


SOURCE_KEY_MAX_CHARS = 200
"""The longest ``source_key`` a writer may send. A request id or a message offset is far shorter.
The key is indexed, and a database limits how long an indexed value may be."""


class RunRecordCreate(BaseModel):
    """What a caller must supply to record a run.

    Separate from the table model on purpose, and a plain model rather than a table one. SQLModel
    skips validation on table classes, so a validator written there would look like enforcement
    and do nothing. Anything the platform genuinely refuses to accept has to be refused here.

    Two fields have no default, and the fact that this is mildly annoying is the point. Optional
    provenance is never supplied: not through laziness, but through the honest path of least
    resistance while you are trying to get one thing working. Measured across every trace store
    of the project this came from, 10,920 recorded outcomes carried 6,178 attributed to a
    convenience checker, 4,742 attributed to nothing at all, and none attributed to the
    authoritative one, because attribution was a later step that nobody ran. A scorer cannot be
    assigned to a verdict after the fact.
    """

    tenant: str
    code_revision: str
    """The revision that produced this run. Without it the record cannot be placed against a
    later declaration that some field changed meaning, and that placement cannot be recovered."""

    component_versions: dict[str, str] = Field(default_factory=dict)
    """Resolved versions of the libraries that can change behaviour underneath this run.

    Optional rather than required, because an application with no such dependency has nothing to
    record. It stops being optional the moment one exists, and ``epochs`` treats a record with no
    component versions as unplaceable against a boundary declared on a component.
    """

    item: str = ""
    """The unit of work: a benchmark task, a merge request, a ticket, a question. What two runs
    must share to be compared on the same thing. Empty when there is no such unit. The audit log
    keeps it as written and an erasure cannot remove it, so it names the work, never a person."""

    arm: str = ""
    """What is being compared: a benchmark arm, or for a service agent the version, model or
    prompt it ran as. Empty when nothing is being compared; the record needs neither."""

    arm_fingerprint: str = ""
    """A digest of the configuration behind ``arm``, so two runs sharing a label but not a
    configuration are never pooled. Empty when ``arm`` is."""

    trace_id: str = ""
    """The OpenTelemetry trace the run ran under, 32 hexadecimal characters, so the record and its
    spans can be read together. A tool call's line in the call log names it too. Empty when the run
    was not traced."""

    conversation_id: str = ""
    """The conversation (session, thread) the run belongs to, so the runs of one exchange can be
    read together. OpenTelemetry's ``gen_ai.conversation.id``. Empty for a run that stands
    alone."""

    source_key: str = Field(default="", max_length=SOURCE_KEY_MAX_CHARS)
    """The writer's own name for this record, such as a gateway's request id, so that a record sent
    twice is written once. It is unique within a tenant. A second record with the same key and the
    same content is answered as already recorded, and one with the same key and different content
    is refused. Empty when the writer has no such name."""

    system_prompt: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=list)
    model: str = ""
    endpoint: str = ""
    precision: str = ""
    sampling: Sampling = Field(default_factory=Sampling)
    finish_reasons: list[str] = Field(default_factory=list)
    """Why generation stopped, as the provider said it, for example ``stop``, ``length``,
    ``tool_calls`` or ``content_filter``. A run cut off by a length or a filter is not the run
    that finished."""

    principal: str = ""
    """The person the run acted for, as the federation names them. Empty means a service identity,
    which every block will refuse once credentials are delegated; until then it is recorded so
    the corpus can say which runs predate that."""

    classification: DataClass = DataClass.UNCLASSIFIED
    isolation_tier: IsolationTier = IsolationTier.UNSPECIFIED
    redaction: str = "none"
    """What removed personal data from the transcript before it was written: ``none``, or the
    instrument's name and version. A transcript with ``none`` and a personal classification is
    a finding, not a default."""

    disclosure: str = "none"
    """How the person was told they were dealing with an AI, or ``none``.

    The AI Act's article 50 has applied since 2 August 2026: a person interacting with an AI
    system is told so, unless it is obvious. The telling happens where an agent meets a person,
    which is a channel this layer does not own, so what is recorded here is the claim that it
    happened and by what means, for example ``channel-notice`` or ``system-message``. ``none`` on
    a run that acted for a person is a finding, not a default."""

    content_marking: str = "none"
    """How generated output was marked as machine-readable AI output, or ``none``.

    Article 50(2) asks providers of generative systems to mark synthetic output in a
    machine-readable form. The Commission's draft code of practice names Content Credentials
    (C2PA) as the example; the article itself is technology-neutral. Record the standard and the
    identifier it produced, for example ``c2pa:<manifest id>``. Text has no widely adopted open
    marking format, which is a reason to record what was done rather than to assume it."""

    approvals: list[Approval] = Field(default_factory=list)
    status: RunStatus = RunStatus.COMPLETED
    failure_kind: str = ""
    resolved: bool | None = None
    label_source: LabelSource = LabelSource.UNLABELLED
    degraded: bool = False
    instrument: str = ""
    prompt_tokens: int = 0
    """Every input token, those served from or written to a prompt cache included."""
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    """The part of ``prompt_tokens`` served from a provider's prompt cache. Priced lower, so a
    cost comparison without it is wrong as soon as a provider caches."""
    cache_creation_tokens: int = 0
    """The part of ``prompt_tokens`` written to a provider's prompt cache."""
    joules: float = 0.0
    num_steps: int = 0
    total_tool_calls: int = 0
    elapsed_ms: float = 0.0
    extra: dict[str, Any] = Field(default_factory=dict)
    """What the writer records beside the named fields: a benchmark name, a split, the store's own
    run id. It is for the work, never for a person: redaction reaches every string in it at write
    time, and an erasure leaves it, so a writer that puts a person's data here has put it where
    the service will not take it out. The service's own ``redaction`` and ``erasure`` keys live
    here too."""

    @field_validator("source_key")
    @classmethod
    def _source_key_has_no_surrounding_space(cls, value: str) -> str:
        return value.strip()

    @field_validator("trace_id")
    @classmethod
    def _trace_id_is_an_opentelemetry_id(cls, value: str) -> str:
        trace_id = value.strip().lower()
        if trace_id and (
            len(trace_id) != 32 or any(c not in "0123456789abcdef" for c in trace_id)
        ):
            raise ValueError("trace_id is 32 hexadecimal characters, or empty")
        return trace_id

    @model_validator(mode="after")
    def an_outcome_requires_a_source(self) -> RunRecordCreate:
        """Refuse an outcome whose scorer is not named."""
        if self.resolved is not None and self.label_source is LabelSource.UNLABELLED:
            raise ValueError(
                "resolved was supplied without a label_source. Record the run without an "
                "outcome and attach one later, or name the scorer now."
            )
        return self

    @model_validator(mode="after")
    def sensitive_data_does_not_run_on_the_community_tier(self) -> RunRecordCreate:
        """Classification decides the tier. A run that says it touched personal or health data
        and ran on the shared tier is refused, because that is the one combination no regime
        permits. An unspecified tier passes: unknown is not the same as wrong."""
        if (
            self.classification in SENSITIVE_CLASSES
            and self.isolation_tier is IsolationTier.COMMUNITY
        ):
            raise ValueError(
                f"a run classified {self.classification.value} cannot have run on the "
                "community isolation tier"
            )
        return self

    @model_validator(mode="after")
    def a_failure_kind_belongs_to_a_failure(self) -> RunRecordCreate:
        """A detail on a completed run is a mislabelled exclusion waiting to happen."""
        if self.failure_kind and self.status is RunStatus.COMPLETED:
            raise ValueError(
                "failure_kind was supplied on a run whose status is completed"
            )
        return self
