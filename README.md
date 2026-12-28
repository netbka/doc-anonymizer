# DocAnonym - on-premise anonymizer for DOCX, DOC and PDF

DocAnonym finds confidential and personal data in documents and removes it:
semantic placeholders (`[PERSON_1]`, `[INN_1]`, ...) in Word documents, true
black-box redaction in PDFs. Names, organisations, addresses, INN / OGRN /
SNILS / KPP / BIK, bank accounts, passports, phones, e-mails, dates and more
are detected with local models and checksum-validated recognizers, tuned for
Russian documents and also working for English ones. Structure and formatting
are preserved.

You can use it in two ways:

* **Command line**, locally: `docanonym contract.docx` writes
  `contract.anonymized.docx` next to it.
* **VK Teams bot**, in Docker: users send a file in a private chat with the bot and get the
  anonymized file back in the same chat.

Both use the same pipeline (`AnonymizationService`).

## Contract language

DocAnonym uses local dictionaries and the surrounding clauses to separate names
from ordinary contract words. It looks for company suffixes, titles and initials,
recognises Russian case forms, and checks for registration numbers. The supplied
[SCOWL notices](src/domain/data/SCOWL-COPYRIGHT.txt) cover the English dictionary.
Inspect unusual names and words that can also be names before sharing a copy.

## Privacy and verification

* **No cloud, no LLM APIs.** No Azure, no OpenAI / Claude / any LLM service, no
  SaaS. Detection runs entirely in-process with local models (natasha,
  spaCy) and presidio recognizers; the models ship inside the installed
  packages and nothing is downloaded at run time.
* **No database, no queue, no persistent volume, nothing kept.** Documents are
  processed in memory (`bytes` / `BytesIO`) and every byte plus the
  value-to-placeholder mapping is dropped when the job ends. The only things
  written are the output file you asked for and, for a legacy `.doc`, a
  short-lived temporary directory for the LibreOffice conversion that is
  removed afterwards.
* **No document text in logs or messages.** Logging is structurally limited to
  counts, ids and error codes (see *Logging*).
* **Verification and warnings.** The produced file is re-scanned for the values the
  detector found and for structured identifiers. If that re-scan cannot confirm the
  result, you are told (see the exit codes below). A clean re-scan means that no
  value the detector found is still present in the places the re-scan looks at (listed
  under *Security model*); it is not proof that no personal data remains anywhere in
  the file. DOCX is a large format, so review the output before sharing it.
* **Network:** the CLI opens no connections. The bot needs network access only
  to your VK Teams server. Network is needed at install / image-build time to
  fetch the packages.

DocAnonym reduces the risk of leaking personal data; it cannot prove that a
document is free of it. Review the output before sharing it. See *Known
limitations*.

## Quick start

Requires Python 3.12 (`requires-python` is `>=3.12,<3.13`: the pinned spaCy 3.7.5 does not support 3.13).
The project is not published on PyPI; install it from a checkout of this repository.

```bash
# Linux / macOS
python3.12 -m venv .venv
.venv/bin/pip install -e ".[pdf]"     # DOCX, DOC and PDF (see License: PDF uses AGPL-3.0 PyMuPDF)
# or, without PDF support:
.venv/bin/pip install -e .            # DOCX and DOC only
```

```powershell
# Windows
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[pdf]"
```

The English NER model (`en-core-web-sm`) is downloaded from its GitHub release
during `pip install`; after that no network is needed. Legacy `.doc` files
additionally need LibreOffice (`soffice` on `PATH`; set `TMP_ROOT` to a writable
temporary directory on Windows). `.docx` and `.pdf` need nothing else.

`.doc` conversion is tested only on Linux / in the Docker image. The Windows
support in `src/doc/converter.py` (file URL for the LibreOffice profile, the few
environment variables Windows processes need) has not been run against a real
LibreOffice on Windows.

### Command line

```bash
docanonym contract.docx                      # -> contract.anonymized.docx
docanonym a.docx b.pdf c.doc -o out/         # several files into an existing directory
docanonym report.pdf -o report.clean.pdf     # one file, explicit output name
python -m src.cli contract.docx --strict     # same thing without the console script
```

```
docanonym INPUT... [-o OUTPUT] [--overwrite] [--strict]
```

* The default output is `<stem>.anonymized<ext>` next to each input. A `.doc` comes
  back as `.docx`; the format is detected from the file content, not its name.
* `-o` is the output file when there is one input, or an existing directory. With
  several inputs, or when `-o` ends with a path separator, it must be an existing
  directory (it is never created; otherwise usage error, exit code `2`).
* No input file is ever overwritten (every destination is compared with every input of
  the run, including hard links and an input that is another input's output), and an
  existing output is refused unless you pass `--overwrite`.
* An invalid setting (for example `MAX_FILE_SIZE_MB=abc`) is a one-line message
  naming the setting, exit code `2`.
* Files above `MAX_FILE_SIZE_MB` (default 20) are rejected. The detection
  settings are the environment variables in *Environment variables* (a `.env`
  file in the current directory is read too).
* `--strict`: a result that could not be verified as clean is **not written**.

| Exit code | Meaning |
|---|---|
| `0` | every file was anonymized and the built-in re-scan found nothing left (not a guarantee that no personal data remains) |
| `1` | at least one file failed; the message shows the error code (for example `UNSUPPORTED_FILE`, `SCANNED_PDF`, `PDF_SUPPORT_NOT_INSTALLED`), never document text |
| `2` | usage error |
| `3` | at least one result is unverified: the re-scan could not confirm it is clean. The file is written with a warning on stderr (same meaning as the bot's warning caption); with `--strict` it is not written. If a run has both failures and unverified results, the exit code is `1` |

With `SEND_UNVERIFIED_WITH_WARNING=false` the CLI behaves as with `--strict`.

### VK Teams bot (Docker)

```bash
docker build -t docanonym:1.1.0 .
cp .env.example .env         # fill in VK_TEAMS_BASE_URL and VK_TEAMS_BOT_TOKEN
docker compose up -d
```

See *Docker run* and *VK Teams setup* below.

### Command line through the Docker image

The image contains the CLI (and PDF support). Its entrypoint is the bot, so
override it:

```bash
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD:/data" \
  --entrypoint python docanonym:1.1.0 -m src.cli /data/contract.docx
```

The image runs as uid `10001` by default; `--user "$(id -u):$(id -g)"` lets the
container write the output into your mounted directory with your own
permissions (alternatively make the directory writable for uid 10001).
Outputs appear next to the inputs inside `/data`.

---

## What the VK Teams bot does

1. Long-polls `events/get` on the VK Teams Bot API (no webhooks, no inbound ports).
2. On a message with an attachment: `files/getInfo` → download URL → download bytes.
3. Rejects everything that is not a real `.docx` / `.doc` / `.pdf` (by extension
   as a cheap pre-check, then authoritatively **by magic bytes** — a `.doc`
   renamed to `.docx` takes the `.doc` path), everything above
   `MAX_FILE_SIZE_MB`, and anything that looks like a zip bomb or a zip-slip
   archive.
4. Replies `Обрабатываю документ...`.
5. Anonymizes the document in memory (see *Architecture* and *Supported
   formats*).
6. Re-scans the produced file and sends it back as
   `anonymized_<short-job-id>.docx` / `.pdf`. If the re-scan is clean the caption is
   `Документ обезличен.`; if it could not confirm the result, the file is by default
   still sent (`SEND_UNVERIFIED_WITH_WARNING=true`) with a warning caption asking
   the user to check it manually, and with `SEND_UNVERIFIED_WITH_WARNING=false` it
   is not sent.
7. Drops every byte and the whole value→placeholder mapping.

---

## Architecture

The diagram shows the bot; the command line (`src/cli.py`) calls the same
`AnonymizationService` directly on local files.

```
VK Teams  --long polling-->  anonymizer-bot (Python 3.12 / asyncio)
                                  |
                   +--------------+-------------------------------+
                   |                                              |
             VK Teams client                        magic-byte format detection
        (httpx, retries, TLS, CA)                               |
                   |                  +----------------+---------+---------+
                   |                  |                |                   |
                   |               .docx             .doc                .pdf
                   |                  |                |                   |
                   |                  |     LibreOffice --convert-to docx  |
                   |                  |                |                   |
                   |                  +-------+--------+                   |
                   |                          |                            |
                   |                  OOXML rewriter (lxml)        PyMuPDF redactor
                   |                  runs / field codes /         words -> boxes ->
                   |                  rels / docProps              add_redact_annot +
                   |                          |                    apply_redactions
                   |                          |                            |
                   |            shared: recognizers + multilingual NER
                   |                     -> entity resolver -> PlaceholderMap
                   |                          |                            |
                   |                  fail-closed verification (both paths)
                   |                          |                            |
                   +---- anonymized.docx <----+        anonymized.pdf <----+
                   |
             messages/sendFile  -->  VK Teams  -->  user
```

Layout:

```
src/
  main.py                    VK Teams bot entrypoint: poll -> dispatch jobs
  cli.py                     command line entrypoint (docanonym / python -m src.cli)
  healthcheck.py             heartbeat-file liveness probe (Docker HEALTHCHECK)
  config.py                  pydantic-settings, env only
  logging_config.py          structured, PII-safe logging
  domain/                    entities, detection helpers, placeholders, errors,
                             formats.py (magic-byte format detection)
  anonymization/
    service.py               the pipeline
    presidio_engine.py       presidio recognizers driven in-process
    entity_resolver.py       overlap/priority resolution
    recognizers/             INN, KPP, OGRN, OGRNIP, SNILS, BIK, accounts,
                             passport, contract/document numbers, dates,
                             address, RU phone
    ner/                     NerProvider protocol + RussianLocalNerProvider
  doc/
    converter.py             legacy .doc -> .docx via headless LibreOffice
  pdf/
    text_map.py              logical page text <-> word bounding boxes
    redactor.py              true redaction (add_redact_annot/apply_redactions)
                             (needs PyMuPDF, the optional `pdf` extra)
  docx/
    validator.py             zip/container safety, content-type checks
    reader.py                in-memory package, safe XML parsing, repack
    security_scan.py         tracked changes / hidden text / OLE / macros
    text_map.py              logical text <-> w:t run offset mapping
    rewriter.py              applying replacements to the XML
    metadata.py              docProps scrubbing
  integrations/vkteams/      client.py, polling.py, models.py
  jobs/processor.py          concurrency, timeout, error mapping, replies
```

### The runs problem (the part that matters most)

Word regularly splits one logical phrase across many `<w:r>` runs. The document
is therefore **never** rebuilt from paragraph strings. Instead, for each
paragraph (including table cells, nested tables and `w:txbxContent` text boxes):

1. all `<w:t>` nodes that belong to *that* paragraph are collected in document
   order (nested paragraphs are skipped and visited separately);
2. their texts are concatenated into one logical string, remembering each node's
   `[start, end)` offsets;
3. detection runs against the whole logical string;
4. resulting character spans are translated back through the offset map;
5. the replacement is written into the **first** affected run (so that run's
   `rPr` — bold/italic/font/colour — is kept), and the covered text is removed
   from the following runs. Runs themselves are never deleted, so run-level
   `rPr`, hyperlinks and bookmarks stay structurally valid.

Everything else in the package (sections, page size, margins, styles, numbering,
images, headers/footers) is left byte-identical.

Two locations are not reachable from that `w:t` offset map and get their own
passes, because PII hides there routinely:

* **`w:instrText` field codes** — `HYPERLINK "mailto:ivanov@…"`, `MERGEFIELD`,
  `DOCPROPERTY`. Each instruction is anonymized as a standalone string, with the
  *pattern-only* recognizer set (never NER, which would mangle field switches
  such as `\* MERGEFORMAT`).
* **External relationship targets** — the address behind a hyperlink lives in a
  `Target` attribute of a `.rels` part, where no `w:t` pass can reach it. The
  target is anonymized in place, so the link element itself stays valid.

### Parts that are processed

`word/document.xml`, every `word/header*.xml` and `word/footer*.xml`, plus
`word/comments.xml`, `word/footnotes.xml`, `word/endnotes.xml` and
`word/glossary/document.xml` when present. A document is not considered clean
unless its headers and footers were processed.

---

## Security model

**Verification policy.** By default, a failed verification returns the file with a warning.
Use `--strict` in the CLI or set `SEND_UNVERIFIED_WITH_WARNING=false` for the bot to withhold it.

* **Verification pass.** After the anonymized bytes are produced they are
  re-opened and re-scanned, with two independent checks:
  1. **Replacement integrity** — not one of the values the detector claimed in
     the source may still be readable in any location the rewriter touched
     (paragraph text, `w:instrText` and `w:fldSimple` field codes, external
     relationship targets, alt text / titles / tooltips, picture names, bookmark
     names and anchors, form-field texts and similar label attributes; for PDF every
     page's text). This is what catches a replacement that silently did not happen.
  2. **Deterministic re-detection** — the precise, checksum-backed structured
     recognizers are run again over the paragraph text and field codes of the text
     parts, over the text nodes of every other XML part, and over the attribute
     locations listed in (1). All other XML attribute values are **not** scanned
     (they are mostly ids, measurements and style names, and scanning them produced
     false positives), and neither are non-XML parts of the package (images,
     embedded binaries, other HTML or text parts). For PDF the recognizers run over
     every page's text, and the output must contain no annotation, link, bookmark,
     JavaScript / document action or non-standard Info key.

  NER is deliberately **not** re-run over the rewritten text: its output is not
  stable under substitution. Inserting `[CONTRACT_NUMBER_1]` into
  `ДОГОВОР ПОСТАВКИ № 45/2024` makes natasha tag the whole heading as an
  `ORGANIZATION`, which it does not do for the original sentence — failing closed
  on that would reject entirely ordinary documents while proving nothing, since
  check (1) already guarantees everything NER found in the source is gone.

  Any failing check → `VERIFICATION_FAILED`. By default
  (`SEND_UNVERIFIED_WITH_WARNING=true`) the file is sent anyway with a clear
  warning caption rather than blocked outright — verification can fail on
  content that was never actually unsafe (see *Known limitations*), and
  rejecting those documents made the service unusable for some real-world
  cases. Set `SEND_UNVERIFIED_WITH_WARNING=false` to restore strict
  fail-closed behaviour: the file is never sent when verification fails.
* **Known places outside the paragraph text are handled too** (this list is what is
  covered, not a guarantee about every attribute of the format):
  * Image alt text and titles (`wp:docPr`, `pic:cNvPr`, VML `alt`/`title`, hyperlink
    tooltips) are removed when `SANITIZE_METADATA=true` (the default) and anonymized
    like other text otherwise.
  * Picture and shape names (`name` of `wp:docPr` / `pic:cNvPr`, often the original
    file name) are always replaced by `Object N`, and VML `o:title` is always removed.
  * `w:fldSimple` instructions are treated like `w:instrText` field codes.
  * Bookmarks that contain a detected value (a 10-digit INN, an e-mail ...) get one
    identifier-safe new name (`b7707083893` becomes `bINN_1`), applied identically to
    the bookmark, the `w:hyperlink` anchors and the names inside `REF` / `PAGEREF` /
    `HYPERLINK \l` field codes, so links keep working. Word's own bookmarks
    (`_Toc…`, `_Ref…`, `_Hlk…`, `_GoBack`) are never renamed.
  * Legacy form-field defaults, help and status texts, drop-down entries and
    content-control list items go through the full detection; form-field names,
    `w:docVar` and content-control alias/tag use the pattern recognizers only.
  * `word/people.xml` (comment authors with account ids and e-mails) is dropped
    together with its relationship; the author names remain only as placeholders in
    the comments.
  * `w:altChunk` (an HTML/RTF chunk that Word merges on open) cannot be anonymized:
    under `STRICT_MODE=true` (the default) such a document is rejected
    (`UNSUPPORTED_DOCX_FEATURE`); with `STRICT_MODE=false` the element, its
    relationship and its part are removed and **that content is lost**.
  * PDF: every annotation (sticky notes, comments, stamps), every link (`mailto:` and
    other URI targets), the bookmark outline, the catalog `/OpenAction` and `/AA`,
    page `/AA`, the document JavaScript tree and every non-standard Info key
    (`/Company` ...) are removed; the standard Info keys are blanked and the XMP
    packet is dropped (`SANITIZE_METADATA`). Normal in-page text is untouched. Form
    fields and embedded files are still rejected under `STRICT_MODE`.
* **STRICT_MODE (default `true`)** rejects documents whose content cannot be
  guaranteed-anonymized: hidden text (`w:vanish`), embedded OLE objects.
* **TRACK_CHANGES_POLICY=reject (default).** Documents containing `<w:ins>` /
  `<w:del>` / `<w:moveFrom>` / `<w:moveTo>` are rejected — redacting both
  revision layers is deliberately out of scope for this version.
* **COMMENTS_POLICY=redact (default).** `word/comments.xml` is anonymized like
  any other text part; with `reject` such documents are refused instead.
* **Identity-bearing attributes are scrubbed**, not only element text:
  `w:author`, `w:initials` and `w:lastModifiedBy` on comments and revisions are
  replaced with placeholders (a value no recognizer claims is still replaced
  wholesale, rather than leaked).
* **Macros are always refused** (`.docm` content types, `vbaProject.bin`) —
  detected by inspecting `[Content_Types].xml`, not just the file extension.
* **`customXml/` parts are stripped** (and their relationships and content-type
  overrides pruned). They are an arbitrary application data store that cannot be
  anonymized reliably; removing them keeps ordinary Word documents (which
  routinely contain such parts) usable while guaranteeing nothing leaks there.
* **Zip hardening:** entry count, total uncompressed size, per-entry compression
  ratio, absolute paths and `..` traversal (`zip slip`) are all checked *before*
  any XML is parsed.
* **XXE hardening:** every XML parse uses `resolve_entities=False`,
  `no_network=True`, `load_dtd=False`, `huge_tree=False`.
* **TLS:** `verify=False` is never a default; `SSL_CA_BUNDLE` injects the
  custom CA.
* **Statelessness:** the DOCX and PDF pipelines are `bytes`/`BytesIO` end to
  end; nothing is written to disk (the CLI writes only the output file you
  asked for). The two filesystem users are the tmpfs
  heartbeat file and the `.doc` conversion (see *Supported formats*), which
  works only under `$TMP_ROOT/doc-<uuid>/` and removes it with
  `shutil.rmtree(ignore_errors=True)` in a `finally` block on every exit path;
  `/tmp/job-<id>` is removed the same way as a belt-and-braces guarantee.
  `/tmp` is mounted as tmpfs and the root filesystem is read-only.
* **Filenames:** the original name may itself contain PII, so by default it is
  discarded (`PRESERVE_FILENAME=false` → `anonymized_<job-id>.docx` or
  `.pdf`). `PRESERVE_FILENAME=true` can only keep a name whose extension already
  matches the *output* format, so a `.doc` never comes back under its old name.

### Logging

Never logged: document content, names, INN/OGRN/SNILS/accounts/passport data,
e-mail, phone, address, organisation names, original filenames, the bot token.

Logged: `job`, `chat` (SHA-256 prefix of the chat id, never the raw id),
`durationMs`, `size`, `entities`, `entity_types`, `parts` (PDF: pages), `status`,
`error_code`, and `source_format` / `format` — structural only, one of
`docx` / `doc` / `pdf` (a `.doc` job logs `source_format=doc format=docx`).

```
2026-09-16 10:00:00 INFO anonymizer.job job job=550e8400 status=success size=184223 entities=17 durationMs=812
```

Two independent mechanisms enforce this:

1. `job_log()` accepts only a whitelist of field names and coerces every value
   through an ASCII identifier alphabet — a raw string never has a path into a
   record.
2. `PiiRedactionFilter`, installed on the root handler, rewrites **every**
   record (third-party ones included): non-ASCII runs → `<redacted>`, digit runs
   of 6+ → `<num>`, e-mail addresses → `<email>`, registered secrets →
   `<token>`, and exception tracebacks are dropped entirely.

---

## Supported formats

The format is decided from the **content**, not from the filename — the
extension is only a cheap pre-download reject. `src/domain/formats.py` inspects
the magic bytes (`PK\x03\x04` → OOXML, `D0 CF 11 E0 A1 B1 1A E1` → OLE2,
`%PDF-` → PDF) and picks the pipeline.

| In | Pipeline | Out |
|---|---|---|
| `.docx` | OOXML rewrite in place (runs, field codes, identity attributes, relationship targets) | `.docx` |
| `.doc` | headless LibreOffice → `.docx`, then the **same, unchanged** OOXML pipeline | `.docx` |
| `.pdf` | true redaction with PyMuPDF (optional `pdf` extra, AGPL-3.0) | `.pdf` |

### `.doc` — converted, always returned as `.docx`

There is no reliable in-place editor for the binary Word format, so a `.doc` is
converted to `.docx` at job time with `soffice --headless --convert-to docx`
and then goes through the existing DOCX pipeline byte-for-byte unchanged. **The
user always gets a `.docx` back, never a `.doc`.**

`soffice` has no stdin/stdout streaming mode, so this is the one path in the
codebase that touches the filesystem. It is fenced accordingly
(`src/doc/converter.py`):

* input, output *and* LibreOffice's own profile live under a single
  `$TMP_ROOT/doc-<uuid>/` directory, which is tmpfs in the container;
* that directory is removed with `shutil.rmtree(ignore_errors=True)` in a
  `finally` block on **every** exit path — success, conversion failure, timeout
  or unexpected exception (the tests cover the success and the failure/timeout
  paths);
* each invocation gets its own `-env:UserInstallation=file:///…/loffice_profile`,
  so `MAX_CONCURRENT_JOBS` parallel jobs can never share or corrupt LibreOffice
  state;
* the child runs in its own process group under a hard
  `LIBREOFFICE_TIMEOUT_SECONDS` timeout; on expiry the whole group is killed
  (Debian's `soffice` is a wrapper script whose real work happens in a
  grandchild that survives a plain `kill`);
* the child's environment is rebuilt from scratch — no bot token, no proxy
  variables;
* a timeout, a non-zero exit, a missing output file or a non-zip output all map
  to one clean `DOC_CONVERSION_FAILED`, never a raw traceback. `soffice`'s
  stdout/stderr are never read or logged, because they can quote document text.

Since OLE2 also covers `.xls`/`.ppt`, anything LibreOffice Writer cannot turn
into a wordprocessing document simply fails closed here. A macro-bearing `.doc`
loses its VBA in conversion (DOCX cannot carry macros), and the converted
package still goes through the normal macro/content-type checks.

### `.pdf` — true redaction, returned as `.pdf`

Requires the optional `pdf` extra (PyMuPDF, AGPL-3.0, see *License*). Without it a
PDF is refused with `PDF_SUPPORT_NOT_INSTALLED` (the bot replies in Russian that
PDF processing is unavailable, the CLI prints an install hint); DOCX and DOC are
unaffected.

Black rectangles that merely *cover* text are not redaction: the text stays
selectable and copy-pasteable. `src/pdf/redactor.py` uses PyMuPDF's
`page.add_redact_annot(rect, fill=(0,0,0))` + `page.apply_redactions()`, which
deletes the covered text objects from the content stream, and saves with
`garbage=4`, which purges the now-orphaned objects instead of leaving them
recoverable in the file. There is a test asserting the removed value is absent
from the **raw output bytes**, not just from the extracted text.

This is a parallel pipeline (a PDF has no runs, paragraphs or relationship
parts), but it does **not** fork detection: the same `DetectionEngine`
(multilingual NER + every RU/international structured recognizer), the same
`PlaceholderMap`, the same `MAX_CHARS_PER_CALL` chunking and the same
fail-closed philosophy.

Per job:

1. Open from memory. A genuinely password-protected PDF (`is_encrypted` and
   `authenticate("")` fails) is rejected — no password is ever guessed. A PDF
   with AcroForm fields or embedded files/attachments is also rejected under
   `STRICT_MODE=true` (the default): a filled form field's value and an
   attachment's payload are both invisible to `get_text()`, so neither the
   redaction pass nor the verification re-scan below could ever see PII
   placed there — this system cannot prove such a document is safe, so it
   fails closed instead of silently mis-declaring it clean.
2. `MAX_PDF_PAGES` is enforced before any heavy work.
3. Each page is turned into one logical string with a character-offset → word
   bounding-box map (`src/pdf/text_map.py`, the PDF analogue of
   `src/docx/text_map.py`'s run-offset mapping).
4. Detection runs **per page**, split further on sentence boundaries when a page
   exceeds `MAX_CHARS_PER_CALL` — a whole document is never concatenated into
   one NER call.
5. A second sweep, after every page has been read, blacks out every exact
   repeat of any value already detected anywhere in the job — the same guarantee
   `PartRewriter.sweep_residual_literals` gives in the DOCX path.
6. Redactions are applied only after both passes (applying them earlier would
   destroy the text the sweep still has to search), all annotations, links, bookmarks,
   document JavaScript / actions and non-standard Info keys are removed, the standard
   Info keys are blanked (with `SANITIZE_METADATA`) and the XMP packet, which
   duplicates the author, is dropped, and
   the file is serialised with `garbage=4, deflate=True, clean=True`.
7. The output is re-opened and re-scanned: no known source value may be readable
   on any page, and the structured/checksum recognizers must find nothing.
   Otherwise `VERIFICATION_FAILED` — sent anyway with a warning caption by
   default (`SEND_UNVERIFIED_WITH_WARNING=true`), or blocked outright with
   `SEND_UNVERIFIED_WITH_WARNING=false`.

Because there is no "insert a visible placeholder" option in a PDF, the
`PlaceholderMap` is used purely for its consistency role — `[PERSON_1]` is never
rendered into the file.

**Scanned / image-only PDFs are rejected.** A page with fewer than
`PDF_MIN_CHARS_PER_PAGE` extractable characters that nonetheless carries an
image is treated as a scan. OCR is explicitly out of scope, so under
`STRICT_MODE=true` (the default) the whole document is rejected rather than
passed through with unredacted personal data baked into pixels.

---

## Supported entities

| Entity | How it is found |
|---|---|
| `PERSON`, `ORGANIZATION`, `LOCATION` | local NER (natasha), lemmatised to a normal form |
| `INN` | 10/12 digits + official weighted checksum (both check digits for the 12-digit form) |
| `OGRN` | 13 digits, `mod 11` checksum |
| `OGRNIP` | 15 digits, `mod 13` checksum |
| `SNILS` | 11 digits, weighted-sum-with-adjustment checksum, plain and `123-456-789 01` forms |
| `KPP` | 9 chars `NNNN[0-9A-Z]{2}NNN`, context word required (no checksum exists) |
| `BIK` | 9 digits, RF country code `04`, context boost |
| `BANK_ACCOUNT` | 20 digits, validated against a BIK found in the same text (`7-1-3` weights); without a BIK it needs banking context |
| `CORRESPONDENT_ACCOUNT` | 20 digits starting `301`, same checksum with the `0` + BIK[5:6] prefix rule |
| `PASSPORT` | `NNNN NNNNNN`, context word (`паспорт`, `серия`, `выдан`, …) required |
| `CONTRACT_NUMBER` | number anchored on `договор/контракт/соглашение № …` (only the number is replaced) |
| `DOCUMENT_NUMBER` | number anchored on `приказ/акт/счёт/накладная/исх./вх./…` |
| `DATE` | `14 сентября 2026 года`, `14.09.2026`, `14/09/2026`, `2026-09-14`; a bare 4-digit number is never a date. Toggle with `ANONYMIZE_DATES` |
| `ADDRESS` | postal index and/or ≥2 address chunks (`г.`, `ул.`, `д.`, `кв.`, …) |
| `EMAIL`, `PHONE`, `URL`, `IP_ADDRESS` | presidio built-ins + a Russian phone pattern |

Replacement uses **semantic placeholders** — `[PERSON_1]`, `[ORGANIZATION_2]`,
`[INN_1]`, `[DATE_3]` — numbered per unique normalised value within one
document and consistent across the whole file (including headers and footers).
Normalisation is NFKC + quote folding + whitespace collapse + casefold; for
persons the natasha lemma is used, so `Иванову Ивану Петровичу` and
`Иванов Иван Петрович` collapse to the same placeholder. The mapping exists
only in RAM for the duration of one job and is cleared in a `finally` block.

**Overlap resolution priority:** validated structured (checksum) > custom
structured > NER > generic; ties broken by longest span, then by score. A
10-digit run seen as a generic number by NER but as an `INN` by the checksum
recognizer becomes `INN`.

---

## Known limitations / engineering decisions

* **`.doc` always comes back as `.docx`.** No reliable in-place binary-Word
  editor exists, so the file is converted. Conversion is LibreOffice-faithful,
  not byte-faithful: exotic legacy layout can shift slightly. A failed or timed
  out conversion is reported as `DOC_CONVERSION_FAILED`. Note that LibreOffice's
  Word 97 import filter is *tolerant*, not strict: fed a malformed or non-Word
  OLE2 payload it will usually produce an essentially empty `.docx` rather than
  fail. That result still goes through the full pipeline including the
  fail-closed verification, so it is a cosmetic oddity, not a leak.
* **Scanned / image-only PDFs are rejected, not OCR'd.** OCR is out of scope;
  passing a scan through untouched would ship unredacted PII, so `STRICT_MODE`
  fails closed instead. Set `STRICT_MODE=false` only if you accept that.
* **Password-protected PDFs are rejected.** No password is ever guessed or
  cracked; an empty-password permissions placeholder is still opened normally.
* **PDFs with AcroForm fields or embedded files/attachments are rejected**
  (`UNSUPPORTED_PDF_FEATURE`) under `STRICT_MODE=true`. Their content does not
  appear in `get_text()`, so this system has no way to detect or verify PII
  inside a form field value or an attachment's payload — accepting such a
  document would mean declaring it "anonymised" on faith. Setting
  `STRICT_MODE=false` disables this check along with the scanned-PDF one; do
  so only if you separately guarantee such documents carry no PII.
* **PDF redaction can take neighbouring glyphs.** PyMuPDF removes any text
  object intersecting a redaction rectangle, so a character touching the box of
  a redacted word can disappear with it. That errs on the safe side and is
  accepted. Every redaction rectangle also gets a small (1.5pt) margin on
  each side for the same reason - `get_text("words")`'s bounding box is tight
  around glyph ink and can leave a sliver of the word just outside it,
  especially in a stamped or rotated signature block.
* **Common Russian contract-role nouns are filtered out of PERSON/
  ORGANIZATION/LOCATION detection** (`src/domain/generic_terms.py`:
  "Договор", "Исполнитель", "Заказчик", "Сторона(ы)", "Работы" and similar).
  These are capitalised *defined terms* in virtually every Russian contract
  template, not real names - natasha's NewsNERTagger, trained on news text,
  occasionally mistags one. Left unfiltered, the fail-closed verification
  pass (which checks whether a value's *normalised* form still appears
  anywhere) would then demand every bare occurrence of that completely
  ordinary word be redacted throughout the whole document, while the
  redaction sweep - keyed on the specific surface form NER actually flagged -
  only ever covered a subset of them, guaranteeing `VERIFICATION_FAILED` on
  any contract using this vocabulary. `PlaceholderMap` also registers an
  entity's *normalised* form for the sweep now, not just its raw surface
  text, so the two no longer disagree on what "the same value" means.
  A name that no detector finds can remain in the output even when verification succeeds.
  Review the result before sharing it.
* **Text drawn as vector paths in a PDF is invisible to this system** — it has
  no extractable text, and if such a page carries no image either it is not
  detected as a scan. Rare in practice for documents produced by office tools.
* **PDF output is not re-flowed.** Redacted words leave gaps; the layout is
  preserved, not re-typeset.
* **LibreOffice makes the image much larger and cold start slower.** See
  *Docker build*. Accepted tradeoff for `.doc` support.
* **Tracked changes are rejected, not redacted.** Redacting both the
  insertion and deletion layers correctly is future work.
* **`customXml/` is removed rather than anonymized** (see *Security model*).
* **presidio is used as a library, not through `AnalyzerEngine`.**
  `AnalyzerEngine` requires a loaded spaCy pipeline and would pull a language
  model download into runtime, which is impossible in an air-gapped network.
  The custom recognizers, presidio's built-ins and presidio's
  `RecognizerResult`/`Pattern`/`PatternRecognizer`/`EntityRecognizer` classes are
  driven directly, and context handling is done explicitly
  (`RuPatternRecognizer`) instead of via presidio's lemma-based enhancer.
  `presidio-anonymizer`'s `AnonymizerEngine` is used for genuinely plain-text
  values — XML *attributes* that carry identities (`w:author`, `w:initials`,
  `w:lastModifiedBy` on comments and revisions). The run-bearing OOXML path
  deliberately does its own rewriting, because presidio's anonymizer works on
  flat strings and would destroy run structure.
* **NER confidence is a constant (0.85).** natasha does not expose calibrated
  per-span probabilities; `NER_SCORE_THRESHOLD` therefore acts as an on/off gate
  rather than a fine-grained knob.
* **`LOCATION` is a separate type from `ADDRESS`** (NER geo-entities vs. postal
  addresses). Both are anonymized.
* **Vehicle numbers and driving licences are not recognized** (no `CAR_NUMBER` /
  `DRIVER_LICENSE` entity types).
* **The verification re-scan uses structured recognizers only** — running NER
  over `theme1.xml`/`styles.xml` produced false positives on font names, and
  re-running it over rewritten body text produced false positives caused by the
  inserted placeholders themselves (see "Security model"). NER coverage is
  verified through the replacement-integrity check instead.
* **Placeholder consistency across Russian declensions is best-effort.** natasha's
  `span.normalize` maps most declined forms of a name back to the nominative, so
  they share one placeholder — but not all of them, and a name split into two NER
  spans can end up as `[PERSON_3] [PERSON_4]`. This affects readability of the
  output, never the privacy guarantee.
* **Address and phone recognizers** (`address.py`, `phone.py`) are pattern based
  and less strict than the checksum recognizers; `_base.py` holds the shared
  checksum algorithms.
* **Known detection gaps.**
  * In PDFs a soft hyphen (U+00AD) between digits is read as `-`, other soft hyphens
    and zero-width characters are removed, and non-breaking / thin spaces are read as
    spaces, so `112\u00ad233\u00ad445\u00a095` is found as a SNILS (the SNILS pattern
    also accepts a non-breaking or thin space before the check digits in DOCX). Other
    invisible or look-alike characters are not normalized.
  * A passport written as `серия 4509 номер 123456` is recognized only partly: only
    the number is replaced and the series stays. The recognizer expects
    `NNNN NNNNNN` together with a context word.
  * NER can miss an organization or a person in a short header or all-caps line.
    A value that no detector finds anywhere in the document cannot be replaced;
    the fail-closed check only covers values that were detected somewhere.
* **Channels that are still not covered.** DOCX can keep content in many places. Not
  covered, or covered only partly: bookmark names, form-field names and `w:docVar`
  values that hold a *person's name* (they get the pattern recognizers only, no NER);
  the content of non-XML parts such as images (a scanned passport in a picture),
  embedded binaries or other HTML/text parts; attribute values other than the ones
  listed under *Security model*; XML parts that Word or a third-party tool adds and
  that are not text parts, beyond their text nodes and the attributes above; the
  *names* of parts and relationships; PDF content drawn as vector paths or inside
  images. **Content in places not listed may survive, so always review the output
  before sharing it.**
* **Rich-text comments, embedded charts and SmartArt text** are not walked
  beyond the parts listed above; documents with embedded OLE objects are
  rejected in `STRICT_MODE`, which covers the risky cases.
* **The verification pass roughly doubles detection cost.** With
  `JOB_TIMEOUT_SECONDS=120` this is comfortable for ordinary contracts; very
  large documents (hundreds of pages) may need a higher timeout.

---

## Environment variables

The detection and document-policy variables apply to the CLI too; the `VK_*`
and heartbeat ones are used by the bot only.

| Variable | Default | Meaning |
|---|---|---|
| `VK_TEAMS_BASE_URL` | `https://myteam.mail.ru/bot/v1` | Bot API base URL (never hardcoded) |
| `VK_TEAMS_BOT_TOKEN` | — | Bot token. Required for the bot (not used by the CLI). Never logged |
| `VK_TEAMS_POLL_TIMEOUT` | `30` | `pollTime` for `events/get` |
| `VK_REQUEST_TIMEOUT_SECONDS` | `30` | per-request timeout |
| `VK_MAX_RETRIES` | `3` | retries for *transport-level* failures only |
| `VK_RETRY_BASE_SECONDS` | `1` | exponential backoff base |
| `MAX_FILE_SIZE_MB` | `20` | checked from `files/getInfo` and again on the bytes |
| `MAX_CONCURRENT_JOBS` | `4` | `asyncio.Semaphore`, no queue |
| `JOB_TIMEOUT_SECONDS` | `120` | overall per-job `asyncio.wait_for` |
| `PII_SCORE_THRESHOLD` | `0.65` | pattern recognizer threshold |
| `NER_SCORE_THRESHOLD` | `0.70` | NER threshold |
| `ANONYMIZE_DATES` | `true` | enable the `DATE` recognizer |
| `NER_PROVIDER` | `local_multilingual` | `local` (Russian only) or `local_multilingual` (Russian + English, routed per script) |
| `NER_MODEL_PATH` | `/app/models/ru-ner` | optional vendored navec archive; packaged models are used when empty/absent |
| `SANITIZE_METADATA` | `true` | scrub `docProps` |
| `SANITIZE_METADATA_TITLES` | `true` | also scrub title/subject/keywords/description/category |
| `STRICT_MODE` | `true` | fail closed on unsafe content |
| `TRACK_CHANGES_POLICY` | `reject` | only `reject` in this version |
| `COMMENTS_POLICY` | `redact` | `redact` or `reject` |
| `PRESERVE_FILENAME` | `false` | `true` reuses the original name (not recommended) |
| `SEND_UNVERIFIED_WITH_WARNING` | `true` | send a `VERIFICATION_FAILED` result anyway, captioned as a warning; `false` restores strict fail-closed (never send) |
| `MAX_DOCX_UNCOMPRESSED_MB` | `100` | zip-bomb guard |
| `MAX_DOCX_ENTRIES` | `5000` | zip-bomb guard |
| `MAX_COMPRESSION_RATIO` | `100` | zip-bomb guard |
| `LIBREOFFICE_BINARY` | `soffice` | converter executable for `.doc` |
| `LIBREOFFICE_TIMEOUT_SECONDS` | `60` | hard timeout for one `.doc` → `.docx` conversion; on expiry the whole soffice process group is killed and the job fails with `DOC_CONVERSION_FAILED`. Keep it comfortably below `JOB_TIMEOUT_SECONDS` |
| `MAX_PDF_PAGES` | `500` | rejected before any heavy work |
| `PDF_MIN_CHARS_PER_PAGE` | `16` | below this, a page carrying an image is treated as a scan (rejected under `STRICT_MODE`) |
| `SSL_VERIFY` | `true` | never defaults to `false` |
| `SSL_CA_BUNDLE` | — | e.g. `/certs/company-ca.pem` |
| `LOG_LEVEL` | `INFO` | |
| `TMP_ROOT` | `/tmp` | must be tmpfs |
| `HEARTBEAT_PATH` | `/tmp/anonymizer.heartbeat` | touched on every successful poll |
| `HEARTBEAT_MAX_AGE_SECONDS` | `180` | healthcheck staleness limit |

No secrets live in the repository, the Dockerfile or the compose file.

---

## Docker build

```bash
docker build -t docanonym:1.1.0 .
```

The build stage fails loudly if the natasha/navec/slovnet model archives are not
present inside the installed wheels, so a broken offline image can never ship.
The runtime stage does the same for the two dependencies added for `.doc`/`.pdf`
support: it runs `soffice --version` and a real PyMuPDF save **as the non-root
user** (the image installs `.[pdf]`), so an image where LibreOffice cannot start or PyMuPDF cannot write
never ships either.

### Image size / cold start — the LibreOffice tradeoff

LibreOffice must be installed in the **runtime** stage, not just the builder:
conversion happens per job. Even limited to `libreoffice-writer` +
`libreoffice-core` with `--no-install-recommends` (no Calc/Impress/Draw, no
Java), it roughly doubles the image. The figures below were measured for the 1.0.0
image; the 1.1.0 image (which now installs `.[pdf]`) has not been built yet, so
expect similar but unmeasured numbers:

| | Image size (1.0.0, measured) |
|---|---|
| before (`.docx` only) | **708 MB** |
| after (`+ libreoffice-writer`, `+ pymupdf`) | **1.34 GB** |

Measured with `docker images`; PyMuPDF itself accounts for only ~20 MB of that.
The first `.doc` conversion in a fresh container also pays a one-off LibreOffice
cold start (profile creation, ~2–4 s here) on top of the per-conversion cost;
subsequent jobs each still start their own isolated `soffice` process, so there
is no warm-pool benefit — this is the price of never sharing profile state
between concurrent jobs. `JOB_TIMEOUT_SECONDS=120` leaves ample headroom, and
`LIBREOFFICE_TIMEOUT_SECONDS=60` caps the worst case. This is an accepted,
deliberate tradeoff for `.doc` support.

LibreOffice needs a writable `HOME`; the container sets `HOME=/tmp`, mounts
`/tmp` as tmpfs and keeps every LibreOffice profile under
`/tmp/doc-<uuid>/loffice_profile`, so `read_only: true` on the root filesystem
is unaffected. This was checked on the 1.0.0 image (the 1.1.0 image has not been built
yet); see the smoke test below.

## Docker run

```bash
cp .env.example .env         # fill in VK_TEAMS_BASE_URL and VK_TEAMS_BOT_TOKEN
docker compose up -d
docker compose logs -f
```

`docker-compose.yml` already sets `read_only: true`, `cap_drop: [ALL]`,
`no-new-privileges`, `/tmp` as `tmpfs` (`size=256m,noexec,nosuid`) and publishes
no ports.

Plain docker:

```bash
docker run -d --name docanonym \
  --env-file .env \
  --read-only --tmpfs /tmp:size=256m,noexec,nosuid \
  --security-opt no-new-privileges:true --cap-drop ALL \
  --restart unless-stopped \
  docanonym:1.1.0
```

With a custom CA:

```bash
docker run ... -v /etc/ssl/company-ca.pem:/certs/company-ca.pem:ro \
  -e SSL_CA_BUNDLE=/certs/company-ca.pem docanonym:1.1.0
```

## VK Teams setup

1. Create a bot via `@metabot` on your VK Teams server and copy its token.
2. Put the token in `VK_TEAMS_BOT_TOKEN` and the server's Bot API base URL in
   `VK_TEAMS_BASE_URL` (typically `https://<your-teams-host>/bot/v1`).
3. Allow the container outbound access to that host only.
4. Send a `.docx` in a private chat. The bot ignores group messages.
   It accepts forwarded files and ignores quoted attachments in replies.

Nothing else has to be configured on the VK Teams side: the bot uses long
polling, so no public endpoint, no webhook URL and no inbound firewall rule are
needed.

## Offline deployment

* Network is needed **only** during `docker build` (pip install).
* natasha's embeddings (`navec_news_v1_1B_250K_300d_100q.tar`, ~27 MB) and the
  slovnet NER/morph weights ship inside the `natasha` wheel itself, so no model
  is fetched at runtime; the build asserts their presence.
* No spaCy language model is downloaded — presidio is driven without
  `AnalyzerEngine`'s NLP pipeline.
* `tldextract` is pinned to its bundled public-suffix snapshot
  (`suffix_list_urls=()`, `cache_dir=None`) in `src/anonymization/presidio_engine.py`.
  presidio's `EmailRecognizer` validates every hit through `tldextract.extract()`,
  whose default extractor downloads the suffix list from `publicsuffix.org` /
  `raw.githubusercontent.com` and caches it on disk — an outbound call on every
  document containing an e-mail, and a write to a read-only filesystem.
  `tests/unit/test_recognizers.py::test_detection_never_opens_a_socket` guards this.
* To move the image into an air-gapped network:

```bash
docker save docanonym:1.1.0 | gzip > docanonym-1.1.0.tar.gz
# on the target host
gunzip -c docanonym-1.1.0.tar.gz | docker load
```

* Smoke-check that nothing reaches out at start-up:

```bash
docker run --rm --network none --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges:true \
  -e VK_TEAMS_BOT_TOKEN=x --entrypoint python docanonym:1.1.0 -c \
  "from src.anonymization.ner.base import build_ner_provider; \
   p=build_ner_provider('local',''); p.warmup(); \
   print([(e.entity_type,e.text) for e in p.analyze('Иванов Иван работает в ООО Ромашка')])"
```

## Testing

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev,pdf]"
.venv/bin/python -m pytest -q
```

With `.[dev]` only (no PyMuPDF) the PDF tests are skipped and the tests of the
"PDF support not installed" path run instead. The CLI is covered by
`tests/golden/test_cli.py`.

The suite covers: checksum recognizers (valid vs. tampered vs. random numbers),
run-offset mapping, entity resolution and placeholder allocation, golden DOCX
tests on real generated files (split runs, tables, headers/footers, images,
bold/italic, text boxes, metadata, tracked changes, malformed/zip-bomb/zip-slip
/macro documents), a whole-zip privacy regression, a fail-closed verification
test, a logging test asserting no PII literal ever reaches a record, a
no-persistence test, the real offline natasha provider (including a
"no socket may be opened" assertion), and a mocked end-to-end VK Teams flow
(events → getInfo → download → anonymize → sendFile) checking the chat id,
the safe output filename and that the source bytes are not echoed back.

For `.doc` and `.pdf` it additionally covers: magic-byte format detection
(including a `.doc` renamed to `.docx`), the PDF offset↔bounding-box map, golden
PDF tests on PDFs generated with PyMuPDF itself (single-page redaction, the same
name removed from *every* page, the residual sweep catching a repeat that
per-page detection missed, a long page being chunked rather than truncated,
Russian text, structured identifiers without any NER, metadata scrubbing,
encrypted and image-only rejection, the page limit, fail-closed verification and
the debug escape hatch), an assertion that the redacted value is absent from the
**raw output bytes** rather than merely from the extracted text, a real
LibreOffice `.doc` round trip, no-persistence tests for the conversion path on
both the success and the failure path, and mocked VK Teams flows for a `.doc`
and a `.pdf` attachment.

`.doc` tests need `soffice` and skip without it; **in the container they run for
real**:

```bash
docker run --rm -v "$PWD:/work:ro" -w /tmp --entrypoint sh docanonym:1.1.0 -c \
  "pip install --quiet --target /tmp/testdeps pytest==8.3.3 pytest-asyncio==0.24.0 \
   && cp -r /work/tests /work/src /work/pyproject.toml /tmp/ \
   && PYTHONPATH=/tmp:/tmp/testdeps python -m pytest /tmp/tests -q"
```

---

## License

* The code in this repository is released under the **MIT License** (`LICENSE`,
  Copyright (c) 2026 EZRUN TECH).
* **PDF redaction uses PyMuPDF, which is licensed under AGPL-3.0** (or under a
  commercial licence from Artifex). PyMuPDF is an optional extra: installing
  it (`pip install -e ".[pdf]"` from a checkout, or `pip install pymupdf==1.26.7`) or using the Docker image, which
  includes it, means that component's terms apply to the combined program you
  run and distribute. Without the extra, DocAnonym handles DOCX and DOC only
  and a PDF is refused with the error `PDF_SUPPORT_NOT_INSTALLED`.
* **LibreOffice** in the Docker image (used only to convert legacy `.doc` to
  `.docx`) is MPL-2.0 and runs as a separate program.
* All other direct dependencies and their licences are listed in
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), together with what could
  not be determined.

---

## Кратко по-русски

DocAnonym - локальный (on-premise) обезличиватель документов DOCX, DOC и PDF.
Находит персональные и конфиденциальные данные (ФИО, организации, адреса, ИНН,
ОГРН, СНИЛС, КПП, БИК, банковские счета, паспорта, телефоны, e-mail, даты и
др.) и удаляет их: в Word-документах заменяет на метки вроде `[PERSON_1]`, в
PDF закрашивает с реальным удалением текста. Структура и оформление
сохраняются. Облачные сервисы и LLM не используются, база данных не нужна.
Команда сохраняет результат рядом с исходным файлом. Для преобразования DOC
используется временная папка, которая удаляется после обработки.

Как запустить:

* из командной строки: `pip install -e ".[pdf]"` (без `[pdf]` - только DOCX и
  DOC), затем `docanonym договор.docx` - рядом появится
  `договор.anonymized.docx`. Файл `.doc` возвращается как `.docx`. Код выхода:
  `0` - автоматическая проверка ничего не нашла (это не гарантия, что в файле не осталось персональных данных: проверьте результат вручную), `1` - ошибка обработки, `2` - неверные параметры, `3` -
  не удалось подтвердить, что результат чист (с `--strict` такой файл не
  записывается);
* через личный чат с ботом VK Teams в Docker. Настройка: `docker build`, заполнить `.env`
  (`VK_TEAMS_BASE_URL`, `VK_TEAMS_BOT_TOKEN`), `docker compose up -d`.

Лицензия: код репозитория - MIT. Для PDF используется PyMuPDF под лицензией
AGPL-3.0 (или коммерческой лицензией Artifex); при установке расширения `pdf`
или использовании Docker-образа условия этого компонента распространяются на
собранную программу. Без расширения обрабатываются только DOCX и DOC.
LibreOffice в образе - MPL-2.0, запускается как отдельная программа. Результат
всегда стоит проверять вручную.

---

Made by [EZRUN TECH](https://ezrun.tech).
