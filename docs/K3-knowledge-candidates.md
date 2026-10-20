# K3: evidence-backed knowledge candidates

Candidates preserve interpretations of uploaded evidence for later review. They
are not approved rules, verified physical facts, or permission to generate hardware.
An exact quote establishes traceability only: it does not establish interpretation,
assumption completeness, mathematics, engineering applicability, or source authority.

## Commands and reusable API

```
l2b kb candidates add --file candidate.json --library-dir library [--json]
l2b kb candidates list --library-dir library [--kind formula] [--basis unknown] [--domain-tag thermal] [--query text] [--limit 50] [--offset 0] [--json]
l2b kb candidates show CANDIDATE_ID --library-dir library [--json]
l2b kb candidates validate CANDIDATE_ID --library-dir library [--json]
```

`python -m src.cli` and `python -m src.cli.main` also expose these routes.
The docs dispatcher remains lightweight. Output is JSON, indented by default and
compact with `--json`. Malformed submissions, unknown IDs and operational errors
use exit code 2; `--json` errors are objects on stderr. A completed `validate`
command returns structured results even if current evidence is invalid; consumers
must inspect each outcome. There is no overall engineering PASS or approval route.

Future automated producers use `Candidates(library_dir).add(content)` directly.
`parse_json(bytes)` / `load_json(path)` enforce the same strict input contract.
Service methods `list`, `show`, and `validate` return ordinary dictionaries.
No models, networking, OCR, embeddings, GPU or new runtime dependency is used.
Only existing PDF extraction optionally imports pypdf; candidate resolution does not.

## candidate-v1 schema

Unknown fields are rejected at every object level. All fields in the following
common schema are required except `supersedes`; optional payload/producer fields
may be omitted or explicitly null for unknown. These two representations have
different identities. No unspecified physical value or authority is inferred.

| Field | Representation |
|---|---|
| schema_version | Exactly `candidate-v1` |
| kind | `formula`, `constraint`, `procedure`, `failure_mode` |
| title / statement | Nonempty short title / interpreted statement |
| domain_tags | Array of text tags; empty means unspecified |
| basis | `specification`, `empirical`, `derived`, `heuristic`, `manufacturer`, `unknown` |
| applicability | Object with `scope`, `conditions`, `unknown_conditions` |
| assumptions / unresolved | Arrays of notes |
| evidence | Ordered nonempty array of `{locator, quote}` |
| producer | `{type: manual or automated, name?: text or null, version?: text or null}` |
| payload | Kind-specific object below |
| supersedes | Optional existing candidate ID, or null |

A note is `{text: nonempty text, evidence_refs?: [zero-based evidence indexes]}`.
This representation is used for each assumption and both lists of applicability
conditions, so unsupported/unmodeled conditions remain text. Empty/omitted
references express no evidence association. `unresolved` also uses notes.

Applicability scope is `unknown`, `conditional`, or `global_assertion`.
`conditions` records represented conditions; `unknown_conditions` records missing
or incompletely modeled ones. Conditional scope requires a represented condition.
An empty list never implies universal applicability. A global assertion is always
reported as unverified. These text conditions are not executable predicates.

| Kind | Required payload fields | Optional payload fields |
|---|---|---|
| formula | `expression` (inert text or null) | `variables` (array or null), `output_quantity` (text or null) |
| constraint | `quantity`, `operator`, `limit` (each text or null) | `units` (text or null) |
| procedure | `steps` (ordered nonempty text array) | `preconditions` (text array or null), `expected_outcome` (text or null) |
| failure_mode | `trigger`, `effect` (text or null) | `mitigation` (text or null) |

Each formula variable has required `symbol` and optional `meaning` / `units`
(text or null). Unknown notation and stated units are retained without parsing,
execution, normalization, or mathematical/dimensional validity claims. Even a
numeric constraint value must be submitted as inert text.

## Exact evidence and validation

Each evidence locator contains `document_id`, explicit `extraction_id`, `start`,
`end`, and either `page` (physical PDF page) or `line_start` plus `line_end`
(inclusive one-based normalized text lines). IDs are full lowercase SHA-256 values.
Offsets are zero-based half-open Unicode code-point positions within the PDF page
or whole normalized text document. Printed page numbers are never invented.

`Navigation.resolve_exact(locator, quote)` uses public K2 selection/read semantics,
requires the canonical structural range of the selected passage, rejects truncated
responses, checks exact full quote equality, and rehashes the managed original.
`Navigation.verify_original(document_id, extraction_id)` separately checks source
identity, document ownership, byte size and hash against the catalog. Submitted
IDs never follow a later active extraction. Descriptive metadata edits do not
change the evidence identity. Match locators from K2 search or read are suitable;
using a snippet requires its own complete `snippet_locator` and exact snippet.

Add rejects invalid schema or any invalid/unavailable evidence and commits all
candidate/evidence records atomically. It accepts explicit incompleteness.
Validation returns separate `schema_validity`, per-item `evidence`, per-item
`managed_original_integrity`, and `completeness_issues`. Both
`mathematical_dimensional_validation` and `semantic_engineering_validation` are
`not performed`; `production_eligibility` is always false. Completeness issues are
advisory observations, never proof that an interpretation is complete.

Add returns the checks made during registration. Show returns stored historical
content and explicitly states it did not revalidate. Validate rechecks current
catalog/evidence/integrity and includes a UTC `checked_at`. Missing or tampered
originals produce `invalid_or_unavailable` results, retaining historical quotes
and candidate records. These are point-in-time checks, not protection against
concurrent external modifications after checking. Duplicate add also rechecks
current evidence before reusing the immutable record.

## Storage, identity, bounds and compatibility

The same explicit library's `knowledge.db` receives additive `candidates_v1` and
`candidate_v1_evidence` tables. Content JSON includes ordered evidence snapshots;
the evidence table separately stores ordinal, locator and bounded quote. Only
selected passages are copied; no complete-page/document duplication policy is
introduced. SQLite primary/unique keys protect identity; write transactions and
parameterized SQL protect atomic publication and literal filters. Connections
are explicitly closed. Registration timestamps are ISO 8601 UTC and never reset
on duplicate submissions. Existing candidates are never edited/deleted by this API.
Supersedes must exist and cannot reference self; corrections preserve old records.

Identity is SHA-256 of `json.dumps(content, sort_keys=True, separators=(",", ":"),
ensure_ascii=True, allow_nan=False)` encoded as ASCII. Schema version, producer,
all text, optional-field presence, steps and evidence order contribute. Object key
order/JSON whitespace do not. Text whitespace, Unicode and array order are never
normalized. Registration/check timestamps are outside the hash.

| Resource | Bound |
|---|---|
| Submitted and canonical JSON | 262144 bytes each |
| Nesting | 12 (also checked before JSON parsing) |
| Object fields / general arrays | 64 |
| General text / each quote | 8000 Unicode code points |
| Title / producer name or version | 200 |
| Note / step / precondition / variable meaning or units | 2000 |
| Domain tags | 32 tags, each 100 code points |
| Variable symbol | 100 code points |
| Evidence / note evidence references | 16 |
| List | default 50, maximum 100 results; offset 0..10000 |
| Query | 0..1000 code points, literal case-insensitive substring of title/statement |

JSON must be UTF-8. Duplicate keys, non-finite values, floats, unknown fields,
wrong types, excessive sizes and unpaired surrogates fail explicitly. Coordinates
and evidence indexes require integers (booleans rejected). All expressions,
quotes and uploaded instructions are inert. No eval/exec is used. List also
supports exact kind/basis/domain-tag filters and deterministic timestamp/ID order.

No legacy sources/chunks/books, manifests, originals, seed facts, Fact loader,
review or synthesis path is modified. A later reviewed mapping could translate
kinds, `specification` to Fact's `spec`, recognized domains and typed conditions
into `Fact` / `Applicability`, and parse expressions with the existing restricted
Expr and Dim interfaces. That requires explicit assumption/notation/unit work:
legacy empty Applicability evaluates true, unknown candidate scope must not become
that default. Fact's mandatory book/page/authority citation cannot represent all
K2 line/offset/extraction locators; an evidence-aware citation evolution is needed.
No fabricated printed pages or default authority should bridge that gap.

K2's 32 MiB original-document cap remains unchanged and excludes some larger
books. PDF reading-order/formula/table fidelity, OCR, automated extraction,
engineering review, approval, promotion and hardware generation remain deferred.

## Executable worked example

This is synthetic teaching material, not an engineering recommendation. Save
this Python block as a scratch script and run it from the checkout using the
prepared Python environment. It creates a tiny document in a temporary library,
uses the actual returned K2 locator, exercises every candidate command and cleans
up the temporary library. It works from unrelated CLI working directories.

```python
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Run from the Logic2Board-v2 checkout, using its prepared Python environment.
repository = Path.cwd()
with tempfile.TemporaryDirectory(prefix="l2b-k3-example-") as temporary:
    work = Path(temporary)
    library = work / "library"
    source = work / "synthetic.txt"
    source.write_bytes(b"Synthetic teaching material.\nInspect the connector before assembly.\n")
    def cli(group, *args):
        result = subprocess.run(
            [sys.executable, "-m", "src.cli", "kb", group, *map(str, args),
             "--library-dir", str(library), "--json"],
            cwd=work, env=dict(os.environ, PYTHONPATH=str(repository)),
            capture_output=True, text=True, check=True, timeout=20)
        return json.loads(result.stdout)
    document = cli("docs", "add", source)["document"]["id"]
    extraction = cli("docs", "extract", document)["extraction"]["id"]
    hit = cli("docs", "search", document, "--extraction-id", extraction,
              "--query", "Inspect the connector before assembly.")["hits"][0]
    # Use the returned exact match locator, not guessed offsets or snippet text.
    candidate = {
        "schema_version": "candidate-v1", "kind": "procedure",
        "title": "Synthetic connector inspection",
        "statement": "The synthetic teaching source calls for inspection before assembly.",
        "domain_tags": [], "basis": "unknown",
        "applicability": {
            "scope": "unknown", "conditions": [],
            "unknown_conditions": [{"text": "Connector type and inspection criteria unknown"}]},
        "assumptions": [],
        "unresolved": [{"text": "Synthetic teaching material; no engineering authority asserted"}],
        "evidence": [{"locator": hit["locator"], "quote": hit["text"]}],
        "producer": {"type": "manual", "name": None, "version": None},
        "payload": {"steps": ["Inspect the connector before assembly."],
                    "preconditions": None, "expected_outcome": None}}
    submitted = work / "candidate.json"
    submitted.write_text(json.dumps(candidate), encoding="utf-8")
    added = cli("candidates", "add", "--file", submitted)
    identity = added["candidate"]["id"]
    assert added["created"]
    assert not cli("candidates", "add", "--file", submitted)["created"]
    assert cli("candidates", "list", "--kind", "procedure")["candidates"][0]["id"] == identity
    assert cli("candidates", "show", identity)["content"] == candidate
    validation = cli("candidates", "validate", identity)
    assert validation["evidence"][0]["status"] == "exact-match"
    assert validation["production_eligibility"] is False
    print(json.dumps({"locator": hit["locator"], "quote": hit["text"],
                      "candidate_id": identity, "production_eligibility": False}, indent=2))
```

Actual output from executing this block on Windows (K2 text extractor version 1):

```json
{
  "locator": {
    "document_id": "30b7ac144e9f995c725027e038de5751412d36e1ec0b1ace913fe492426fae1b",
    "extraction_id": "1581404ccec2dc70d0231bfe652e500fae383145b964fca45279a3d98e34458a",
    "start": 29, "end": 67, "line_start": 2, "line_end": 2
  },
  "quote": "Inspect the connector before assembly.",
  "candidate_id": "508ec0b7d90d96e133d1272e255fc7f5724bffe36160dcda1a1b61568f8c8770",
  "production_eligibility": false
}
```

Always use IDs and coordinates returned by your own extraction; a future K2
extractor context/version may change the extraction and candidate IDs. At the
list offset ceiling, `offset_limit_reached` explicitly marks remaining inaccessible
results and `next_offset` is null; narrow filters to inspect further records.
