# Third-party notices

DocAnonym's own code is MIT-licensed (see `LICENSE`). It depends on the
packages below. The licence column is taken from the installed package
metadata (`importlib.metadata`: `License-Expression` / `License` field,
trove classifiers and the licence files shipped in each `*.dist-info`), as
reported by a fresh virtual environment created from `pyproject.toml`
(`pip install -e ".[dev,pdf]"`) on 2026-11-22. It is not a legal opinion.

## Direct runtime dependencies

| Package | Version | Licence (from metadata) | Source of the information |
|---|---|---|---|
| presidio-analyzer | 2.2.358 | MIT | `License` field, classifier |
| presidio-anonymizer | 2.2.358 | MIT | `License` field, classifier |
| natasha | 1.6.0 | MIT | `License` field, classifier, `LICENSE` file |
| navec | 0.10.0 | MIT | `License` field, classifier, `LICENSE` file |
| slovnet | 0.6.0 | MIT | `License` field, classifier, `LICENSE` file |
| razdel | 0.5.0 | MIT | `License` field, classifier, `LICENSE` file |
| spacy | 3.7.5 | MIT | `License` field, classifier, `LICENSE` file |
| en-core-web-sm (spaCy English model) | 3.7.1 | MIT | `License` field, `LICENSE` and `LICENSES_SOURCES` files |
| click | 8.1.8 | BSD (3-clause wording in the licence file) | classifier `BSD License` and `LICENSE.txt`; no `License` field |
| httpx | 0.28.1 | BSD-3-Clause | `License` field, classifier, `LICENSE.md` |
| pydantic | 2.13.5 | MIT | `License-Expression` |
| pydantic-settings | 2.6.1 | MIT | `License-Expression`, classifier |
| python-docx | 1.1.2 | MIT | `License` field, classifier, `LICENSE` file |
| lxml | 6.1.3 | BSD-3-Clause | `License` field; `LICENSE.txt` and `LICENSES.txt` (bundled libraries) are shipped |
| setuptools | 80.9.0 | MIT | `License-Expression` |

## Optional dependency (`pip install -e ".[pdf]"` from a checkout)

| Package | Version | Licence (from metadata) | Source of the information |
|---|---|---|---|
| pymupdf | 1.26.7 | **AGPL-3.0** or Artifex commercial licence ("Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License") | `License` field and `COPYING` file; no classifier |

PyMuPDF is only needed for PDF files. If you install the `pdf` extra, or use
the Docker image (which includes it), the AGPL-3.0 terms of that component
apply to the combined program you run and distribute (or you need Artifex's
commercial licence). Without the extra, DocAnonym handles DOCX and DOC only.
See the *License* section of the README.

## Development-only dependencies (`pip install -e ".[dev]"`)

| Package | Version | Licence (from metadata) | Source of the information |
|---|---|---|---|
| pytest | 8.3.3 | MIT | `License` field, classifier, `LICENSE` file |
| pytest-asyncio | 0.24.0 | Apache-2.0 (metadata says "Apache 2.0") | `License` field, classifier `Apache Software License` |

## External program (Docker image only)

| Component | Licence | Note |
|---|---|---|
| LibreOffice (`libreoffice-writer`, `libreoffice-core`), used to convert legacy `.doc` to `.docx` | MPL-2.0 (as stated by the LibreOffice project) | Runs as a separate program (`soffice`), is not linked into DocAnonym. Not verified from package metadata in this repository. |

## What could not be determined

* **Transitive dependencies** (everything pip installs on behalf of the
  packages above, for example thinc, numpy, pymorphy2, tldextract, pydantic-core)
  are not listed here; their licences were not collected.
* **Model and data files**: the natasha / navec / slovnet model archives ship
  inside the wheels and are covered only by the packages' own `MIT` metadata
  above; no separate data licence was found in the metadata. The licence terms
  of the training data behind the spaCy English model are listed by the model
  in its `LICENSES_SOURCES` file and were not reviewed here.
* **Docker image contents** other than LibreOffice (the Debian and Python base
  images, `fonts-dejavu-core`, and their own dependencies): not reviewed.
* **click**: the licence file shows 3-clause BSD wording, but the package
  declares no SPDX expression, only the generic classifier `BSD License`.
* **pytest-asyncio**: metadata says "Apache 2.0" without an SPDX version
  string; the classifier is `Apache Software License`.

## English dictionary

The English word list in `src/domain/data/en_words.txt` is a modified subset of SCOWL,
filtered to keep only words made of lowercase ASCII letters.
See [the complete copyright and permission notices](src/domain/data/SCOWL-COPYRIGHT.txt).
