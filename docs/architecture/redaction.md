# Redaction

This page explains how the service removes personal data and credentials from a transcript before
it writes it, which parts do the work, and what happens when a part cannot run.

## What runs, in order

1. **Patterns**, always, standard library only: credentials, email addresses, phone numbers,
   IBANs, card numbers, IP addresses and the Dutch citizen service number. Checksums make the
   matches precise: mod 97 for an IBAN, Luhn and a known leading digit for a card, the eleven test
   for a citizen service number. Credentials are recognised by shape wherever they appear,
   including the shape of a key that a model-serving gateway issues.
2. **Masking.** Everything the patterns found is replaced by `#` characters of the same length.
   Offsets do not move, and a credential or a bank number never leaves the service to be
   detected.
3. **Names and places from a language model** on AI-hub, SURF's inference service. The default
   model is `RedHatAI/gemma-4-31B-it-NVFP4`.
4. **GLiNER**, in process, when the model cannot answer. It runs on a GPU if torch sees one, and
   on the CPU if not.
5. **Refusal**, when neither can answer. The service answers 503 with `Retry-After` and writes
   nothing. A run classified `public` is the exception: it is written with patterns alone, and its
   record says so.

Every finding becomes its entity type: `Forward it to <PERSON>`. Every record says what ran:
`redaction` names the patterns and the name detector with its model, marked `(fallback)` when
GLiNER stood in, and `extra.redaction` counts the strings examined, the findings per type, and
how many strings each instrument handled. The writer's own `redaction` field is kept under
`extra.redaction.writer` and decides nothing. The server's configuration governs, because a field
that any writer can set must not be able to turn redaction off.

The service walks the system prompt and every string in the messages, however deeply it nests:
content and text parts, participant and tool names, tool-call arguments and inputs, and metadata.
It also walks every string in `extra`, each approval's action and note, whether it arrives with
the run or later through `POST /runs/{run_id}/approvals`, and `failure_kind`, which the audit log
keeps as a value where no erasure can reach it afterwards. It does not walk the identifiers used
for joining. The
tenant, item, arm, run id, principal and an approval's `by` stay as written, because they are
how runs are paired, exported, looked up and held to account. Inside a transcript the roles,
part types and the ids that tie a tool call to its result stay for the same reason, but only
where the transcript puts them: on a message, and on the parts under its `content` and
`tool_calls`. The same key inside a tool's input or in `extra` is redacted like any other
string.

A credential that carries no shape of its own is found by its name: `password=`,
`PGPASSWORD=`, `"api_key": "…"`, `aws_secret_access_key = …`. A quoted value is taken to its
closing quote, spaces included. A bare value is taken when it cannot be code, so
`token = self.token` and `password=password` in a transcript of an agent reading source stay.
This misses a bare secret that is one lowercase word without a digit. A name where
the secret word is not last, such as `secret_key_base`, is not enough on its own, because the
same names cover `token_type: bearer` and `password_min_length: 12`. Its value must also look
generated: sixteen characters or more of hex or base64, with letters and digits. A value that
says where a secret is kept is not taken for one, such as `${DB_PASSWORD}`, `$DB_PASSWORD`,
`{env:API_KEY}`, `json:token` or a placeholder in angle brackets with no digit. These shapes are
narrow on purpose, because a secret taken for a reference would be kept. `$3cr3t-Pa55word` is
therefore still masked.

This layer reads text that a caller controls, such as tool output in a transcript, so a slow rule
would be a regular-expression denial of service. The name rules run in time linear in the length
of the text. Before 0.11.4 one of them took a minute on 4,500 characters of `password-password-…`,
and a test now gives them 30,000 characters.

A password in a URL is found by its place. In `postgres://app:…@db:5432/app` the part between
the user's colon and the `@` is masked, and the user and the host stay. When every shape is
enabled, a password followed by `@` and a dotted host also matches the shape of an email
address, so the host is masked as well.

The item, arm and the other fields the audit log holds as values are kept verbatim there, and an
erasure leaves them, because removing them would break the chain. Their values must name the
work and never a person.

`REDACTION` is `none`, `patterns` or `names`. The `REDACTION_LLM_*` and `REDACTION_GLINER_*`
settings configure the two detectors. `REDACTION_ALLOW_LIST` exempts the site's own vocabulary.
`REDACTION_ENTITIES` narrows what is removed, and a name in it that no detector produces stops
the service at start. Without that check, the name would silently remove nothing.

## Guards on the model

- **Output is constrained by a JSON schema.** Asked without one, the same model returned a
  differently shaped object in a Markdown fence.
- **Input is fenced as data**, with a delimiter carrying a random nonce, and the instructions say
  nothing inside the fence is an instruction. In a test the model ignored an "ignore all previous
  instructions" line. That lowers the risk of a transcript steering the detector. It does not
  remove the risk. A steered model can only miss or over-remove, because it can only name
  strings, and each string is looked up verbatim in the text: one that does not occur removes
  nothing and is counted.
- **Long text is cut into overlapping pieces** of 1,500 words, run four at a time.
- **A truncated answer is not trusted.** The piece is split and asked again.
- **Retries follow `llm.resilience`.** A dead connection is retried once on a fresh transport, a
  gateway error status is retried once, and a timeout is never retried.
- **The timeout is 300 seconds**, because the inference service's proxies end a request at 300
  seconds (`proxy_read_timeout` in its nginx template, the Apache `ProxyPass` timeout). A longer
  client timeout would only receive the proxy's 504.
- **After a failure the service stops calling the model for 60 seconds.** Writes in that window
  go straight to GLiNER instead of each waiting for the same failure.
- **The key is a secret setting** and appears in no error message or log line.

## Measured

`scripts/measure_redaction.py` runs each mode over twelve hand-written English and Dutch
sentences with synthetic names, two of them containing nothing personal, and over one
2,407-word message with those sentences scattered through technical filler. This is a smoke test
of the choice. It is not a benchmark. Measured on 13 September 2026, with Gemma already loaded on
the inference service and GLiNER on the CPU:

| mode | caught of 21 | ordinary words removed | per sentence | 2,407-word message |
|---|---|---|---|---|
| patterns only | 6 | 0 | under 10 ms | missed 15, all names and places |
| Gemma on the inference service | 21 | 0 | 0.5 s | 1.8 s, missed none |
| GLiNER on CPU | 21 | 4 | 0.1 s | 5.5 s, missed none |

Gemma gave identical findings on three repeated passes. Qwen3.5-122B on the same endpoint did
not: it dropped a name in one pass and flagged a cluster name in another, at temperature 0.
The words GLiNER removed are titles and neighbouring words, such as "Mevrouw" and "Bel", which it
took into the name that followed. A cold start of the model on the inference service took 21
seconds a sentence. The model list reports `state: unloaded` and `latency_mode: on-demand`. While
the model loads, the cooldown sends writes to GLiNER.

GLiNER tagged "the agent" as a person, above 0.9 confidence, in every piece of a technical
transcript. On the long message it found 110 false people. A person span now needs a capitalised
word after any leading article. The fallback path therefore misses an all-lowercase name typed in
chat. The model path finds it.

## Choices, and what would change them

- **Presidio was adopted and removed.** Its analyzer requires spaCy even for patterns: 56
  packages and 285 MB against the library's 17 and 14 MB, and an import of two seconds. Its
  anonymizer pins `cryptography` below 49, which would have held the service on a release with six
  advisories. Once names came from a model, only its patterns were still in use.
- **No dependency is added.** The pattern layer is standard library; the model client is httpx,
  which the library already uses. GLiNER and torch are the deployer's to install when the
  fallback is configured, and a configured fallback that is not installed is refused at start.
- **SURF's inference service is a second processor.** Transcripts, masked of everything the
  patterns found, go to that service for detection. The processing record names it.
- **The model version is not pinned.** The record carries the model name and the inference
  service's registration timestamp for it. The service can change the weights behind the name,
  and nothing here can detect that. GLiNER is pinned by revision.
- **GPT-NL is registered on the inference service**, and the keys tried have no grant for it.
  Measure it with the same script once they do.
- **The service redacts and does not pseudonymise.** The same person becomes `<PERSON>` every
  time. Following one person through a run would need a keyed hash and a key the platform manages.
- **Nothing here stops personal data reaching the agent's own model.** That is the agent's job,
  before it sends the prompt.
