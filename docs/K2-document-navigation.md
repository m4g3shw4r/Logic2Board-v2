# Document navigation (K2)

K2 provides local access to extracted text with traceable source locations.
Registration and extraction do not establish engineering understanding, authority,
accuracy, or approval. No facts, embeddings, rules, or legacy links are created.

## Commands

Use the full document SHA-256 returned by K1 add/list/show and an explicit library
directory. These PowerShell examples use variables so placeholders are not shell
redirections:

```powershell
$library = "C:\L2B Library"
$id = "FULL_64_CHARACTER_LOWERCASE_DOCUMENT_SHA256"
l2b kb docs extract $id --library-dir $library --json
l2b kb docs outline $id --library-dir $library --limit 20 --offset 0 --json

# Physical PDF page, including pages with no text:
l2b kb docs read $id --library-dir $library --page 3 --max-chars 8000 --json

# Markdown/plain text, inclusive one-based line range:
l2b kb docs read $id --library-dir $library --line-start 10 --line-end 20 --json

# Literal, case-sensitive text search within this one extraction:
l2b kb docs search $id --library-dir $library --query "100%_ ' OR 1=1 --" --limit 20 --offset 0 --json
```

To replay a returned locator exactly, pass its extraction ID and offsets along
with its structural coordinates:

```powershell
$extraction = "EXTRACTION_ID_FROM_RESULT"
l2b kb docs read $id --library-dir $library --extraction-id $extraction --page 3 --start 12 --end 32 --json
l2b kb docs read $id --library-dir $library --extraction-id $extraction --line-start 10 --line-end 11 --start 200 --end 240 --json
```

Offsets above illustrate syntax; use actual coordinates from results. All three
navigation commands accept `--extraction-id`. Without it they select the active
successful extraction and return `defaulted_to_active: true`. With it, they
validate document ownership and return `false`; an unknown extraction fails.
Navigation does not automatically extract. Run extract first.

An installed `l2b` entry point works independently of the working directory.
`python -m src.cli kb docs ...` and `python -m src.cli.main kb docs ...` use the
same dispatcher when this checkout is on PYTHONPATH. K1 add/list/show/edit retain
their existing arguments, behavior, and registration-only status wording.

Human output is indented JSON; `--json` gives compact JSON. Service errors exit 2,
with an `error` object on stderr when JSON is requested. Argument syntax errors
retain argparse's usage/error output.

## Locator semantics

Every passage has `document_id`, `extraction_id`, `start`, `end`, and either
`page` or `line_start`/`line_end`.

* Offsets are zero-based Unicode code points, with a half-open range [start,end).
  They address the **stored extracted text unit**, never original PDF bytes,
  UTF-8 byte positions, or UTF-16 code units.
* A PDF unit is one physical PDF page. `page` is one-based. Empty intermediate
  pages remain present, with `page_status: no-text`. Optional printed page
  labels are separate; this implementation leaves `printed_label` null. A
  physical page number never claims to be a printed book page number.
* A text unit is the complete normalized document. Line numbers are one-based,
  inclusive, and determined only by LF. A final LF belongs to the preceding
  line; it does not create an extra empty line. Blank lines inside the document
  count. A BOM-only document has zero lines. Text formats do not have pages.
* Text offsets are relative to the complete unit, even when selecting a line
  range. `--start` and `--end` optionally narrow the selected page/line range.
  They must remain within that range. Missing or incompatible structural
  coordinates, invalid ranges, and offsets outside them fail clearly.
* Read returns `text`, its exact locator, `total_extent` (page or line count and
  unit character count), and `truncation`: requested end, returned end, omitted
  characters, and an explicit truncated flag. `--max-chars` defaults to 8000,
  maximum 16000. Empty PDF pages return empty text and [0,0).

Old locators always select their original extraction. Changes in parsing context
cannot redirect an explicit extraction ID into newer text. Preserve extraction
IDs when saving citations; the active pointer is a convenience for browsing.

## Supported formats and decoding

Navigation supports PDF, .md, .markdown, and .txt. EPUB, HTML, RST, Org and other
registered formats receive an explicit unsupported-for-navigation error on all
navigation operations; their K1 registration eligibility is unchanged.

Format comes from the immutable first registered original filename, not its
managed hash-only path or editable title. Identical bytes registered again under
another filename retain the first acquisition information, as in K1.

Text decoding is strict UTF-8 with an optional leading UTF-8 BOM removed.
CRLF and bare CR become LF; other Unicode characters are preserved without
normalization, trimming, or replacement. NUL-containing text is rejected.
Invalid UTF-8 reports an actionable conversion/re-registration error. Register
the converted bytes as a new document; never overwrite managed originals.

PDF parsing uses the installed pypdf, imported only inside the requested PDF
worker. It uses strict parsing, plain extraction mode, and preserves emitted page
text unchanged. An extension is not validation of PDF bytes. Malformed files,
parser failures, and encrypted PDFs (including empty-password encryption) fail.
K2 has no password option: supply a decrypted local original and register it.

PDF extraction status is per page: text or no-text, based on non-whitespace
output. Coverage lists all no-text page numbers, total and text-bearing unit
counts, text availability, and whether OCR may be required. Image-only/no-text
PDFs publish complete physical-page navigation with unavailable text. Mixed
documents explicitly retain pages lacking text. No OCR runs.

## Outline and literal search

Markdown outline entries recognize ATX headings (# through ######) outside
backtick/tilde fences opened with at most three leading spaces. Closing fences
must use the same character, at least the opening length, and no trailing
non-whitespace. An unclosed fence hides subsequent headings. Setext headings,
HTML blocks and full CommonMark interpretation are not implemented. Plain text
has no inferred outline.

Entries have a stable global index, level, parent index (nearest preceding
lower-level heading), origin, and a locator covering the source heading line.
Labels are capped at 200 code points with `title_truncated`. Outline pagination
uses `--limit` (CLI default 20, maximum 200) and `--offset` (0..100000), and reports
total entries and has_more. Parent indexes can refer to another result page.
The reusable service defaults to 50 outline entries.

PDFs currently expose no outline; no typography-based chapters or table of
contents are fabricated. Embedded bookmarks are not exposed in this version.
Successful text extraction with no entries returns `no-outline-available`;
missing/failed extraction returns an error instead. An empty page of an existing
outline still reports `available` and the total entry count.

Search uses Python's literal, case-sensitive Unicode code-point substring
matching with no case folding or Unicode normalization. SQL metacharacters,
quotes, wildcard-like text, and uploaded instructions have no executable or
special search meaning. Queries must contain 1..1000 code points. Matches are
non-overlapping, ordered by physical page then offset (or document offset for
text). Search does not cross PDF page boundaries; it can cross normalized text
lines. No regex, wildcard, semantic retrieval, or generated answers are used.

Each hit contains the exact matched text and locator, plus a snippet and its
separate exact locator. Snippets include at most 80 code points on each side.
Search returns at most `--limit` hits (default 20, maximum 100); `--offset` ranges
0..10000. `has_more` and `next_offset` support bounded pagination. All database
values use SQL parameters; search scans bounded stored units without FTS.

## Identity, publication, and storage

Before every extract attempt, including reuse, the managed original is
stream-hashed in 1 MiB blocks and its size/hash compared to the catalog.
Missing originals or mismatches fail. Parser input is also read into a bounded buffer and verified against the source
hash before parsing. After parsing, a second hash/size check
must match before publication. Managed originals are never rewritten.

Extraction ID is SHA-256 over source document ID plus canonical sorted context
JSON. Context includes format, extractor name/version, schema and normalization
versions, parse options, and policy limits. Metadata edits are excluded.
Successful repeated extraction reuses the existing text without appending
copies. Changing context creates a distinct immutable extraction. Reusing an
older existing context does not move an already newer active pointer.

Three additive versioned SQLite tables share <library-dir>/knowledge.db:

* `navigation_v1_extractions`: ID, document ID, source SHA-256, context JSON, UTC
  creation time, success status, coverage JSON and structural outline JSON.
* `navigation_v1_units`: extraction ID/unit primary key, one copy of each unit's
  text, page/unit status, optional printed label.
* `navigation_v1_active`: document-to-successful-extraction pointer.

Schema version is navigation-v1. Text normalization version is
utf8-sig-strict-lf-v1; PDF normalization is pypdf-text-unmodified-v1.
Derived text stays separate from editable catalog metadata. Legacy books,
sources/chunks, facts, manifest, and semantic retrieval are untouched; no
filename/title-based legacy identity links are established.

Parsing occurs outside any SQLite write transaction. Complete extraction, all
units, and active pointer commit atomically in a short transaction. A competing
publisher's existing immutable extraction is reused, never supplemented with
another parser's units. Failed attempts return errors and create no extraction
or active pointer; prior successful data remains available. Failed attempt
history is not persisted. SQLite rollback protects incomplete publication.
Old successful extractions are retained; K2 provides no deletion/GC command.

## Policy limits and limitations

These are conservative policy defaults, not measured performance claims:

| Resource | Limit |
| --- | --- |
| Original input | 32 MiB |
| Physical PDF pages | 2000 |
| Extracted text | 4,000,000 Unicode code points total |
| Normalized text lines | 100,000 |
| Markdown outline entries | 10,000 |
| PDF intermediate JSON output | 32 MiB |
| Extraction duration | 30 seconds |
| Read response | 8000 default / 16000 maximum code points |
| Search results / snippet | 100 maximum / query length + 160 code points |
| Outline results / label | 200 maximum / 200 code points |

The reusable extract service can lower positive policy limits; the CLI uses the
defaults. Limits form part of extraction identity. Output encoding overhead may
hit the intermediate byte cap before the character cap. No partial extraction is
published on page, output, text, duration, or parsing failure.

PDFs run in a separate Python worker. The parent enforces a timeout, kills and
reaps the worker on timeout/interruption, and removes its temporary directory.
Worker JSON output is capped before writing each page; stdout/stderr are
discarded and error details capped at 1000 characters. This design works with
spawn-style execution and uses no inherited SQLite connection. The worker is
**not a complete security sandbox**. pypdf can allocate/decompress page data
before a text-length check; K2 does not promise an OS-enforced memory ceiling.
Use trusted local libraries appropriate to the host. Text parsing uses bounded
input and checks elapsed time before publication.

No diagram, formula, table-layout, or reading-order fidelity is promised.
No-text does not distinguish an intentionally blank page from an image needing
OCR. Text availability is not full document coverage or engineering understanding.
Limitations appear in extraction coverage and read results.

All operations are local. No network requests, model downloads, OCR, GPU,
embeddings, or new dependencies are required. Missing pypdf prevents PDF
extraction with an explicit error; catalog commands and text navigation remain
available. Existing stored extractions can be navigated without pypdf.
