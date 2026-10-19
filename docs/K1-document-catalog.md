# Local engineering document catalog (K1)

Use an explicit library directory, preferably an absolute path. This directory owns
`knowledge.db` and `documents/`. It can be outside the checkout. No documents are
automatically imported from `books/`.

```powershell
l2b kb docs add "C:\Documents\power supply.pdf" --library-dir "C:\L2B Library" --kind datasheet --author "Manufacturer" --revision "B" --tag power --json
l2b kb docs list --library-dir "C:\L2B Library" --query power --limit 50 --offset 0 --json
l2b kb docs show <full-sha256-id> --library-dir "C:\L2B Library" --json
l2b kb docs edit <full-sha256-id> --library-dir "C:\L2B Library" --title "Power supply datasheet" --tag reviewed-later --json
```

On Linux, supply normal local paths such as `/home/user/l2b-library`.
`python -m src.cli kb docs ...` uses the same dispatcher when the package is on
Python's import path. An installed `l2b` entry point does not require a checkout
working directory. K1 adds no runtime dependencies, though the existing project's
installation metadata still declares its retrieval dependencies.

`add` and `edit` accept `--title`, repeated `--author` (people or organizations),
`--kind`, `--revision`, `--language`, repeated `--tag`, and `--source-url`.
Kinds: `book`, `datasheet`, `application note`, `standard`, `reference design`,
`project document`, `other`. Quote kinds containing spaces.
Missing kind/revision/language/source URL remain null; unknown authors/tags are
empty lists. No author, edition, publication date, authority or approval is inferred.
The filename stem supplies the initial title, marked `title_origin: filename-fallback`.

Edits replace supplied fields only; repeated authors/tags replace that entire list.
Use repeated `--clear FIELD` on edit to clear a field. Clearable field names are
`title`, `authors`, `kind`, `revision`, `language`, `tags`, `source_url`.
Clearing title restores the marked filename fallback. Clearing and supplying the
same field in one command fails. Duplicate registration reports `created: false`
and preserves all first-registration identity, provenance and metadata; use edit
to make deliberate corrections.

List defaults to 50 results (maximum 200); `--offset` must be nonnegative.
Ordering is registration timestamp then ID. Search is literal and Unicode
case-insensitive over title, individual authors/organizations, original filename
and individual tags. `%` and `_` have no wildcard meaning. There is no full-text,
page, chapter or figure search.

All results include stable ID/full SHA-256, byte size, original filename, UTC
registration time, relative and absolute stored location, metadata, and the status
`registered; not parsed or engineering-verified`. Human output is indented JSON;
`--json` emits compact machine-readable JSON. Errors exit 2 (with a JSON error on
stderr when requested). Accepted extensions reuse the extractor's format list;
registration never claims that a file with an accepted extension is readable.
The declared source URL is stored only, never fetched. Uploaded bytes are opaque
data; no parsing, executing, extracting, approving, or model loading occurs.

The standard-library `Catalog` service in `src/knowledge/catalog.py` owns all
catalog operations. `catalog_documents` is an additive table in the existing
knowledge SQLite database, alongside legacy `books`, `sources`, and `chunks` when
present. Catalog identity is deliberately separate from their path-based IDs.
No legacy ID, citation, manifest or chunk is changed or automatically linked.
Future ingestion must establish a full-byte hash match before associating a
legacy source with a catalog document. No vector initialization is required.

Identity is the full lowercase SHA-256 of the original bytes. Internal paths are
`documents/<first-two-hash-characters>/<full-hash>` without user filename/title
components. Metadata edits update only SQLite. Caller files remain untouched.
Hashing/copying uses 1 MiB blocks. A new file is hashed, staged, rehashed to detect
source changes, flushed and fsynced, then published using an exclusive hard link
on the library filesystem. A SQLite immediate transaction serializes registration;
primary-key/hash/path uniqueness constraints prevent duplicate identities. A duplicate
is hashed but never copied again. Ordinary copy/link/insert/commit failures roll
back rows and clean staged/published content. SQLite connections close explicitly
on Windows. Use a local filesystem supporting SQLite locking and hard links
(for example NTFS or ext4); unsupported publication fails without a catalog row.

Crash limitations: filesystem publication and SQLite commit cannot form one atomic
transaction. A process/power failure can leave staging files or a complete orphan
under its hash path. Existing orphan paths are never overwritten: registration
fails clearly until manually inspected and recovered. K1 has no recovery command.
Directory entries are not fsynced; power-loss durability across both stores is not
guaranteed. No automatic integrity scan or repair is provided for externally
modified/missing managed originals. Keep this directory application-managed and
back it up; concurrent hostile replacement of library directories is outside K1.
