# Architecture

```mermaid
flowchart LR
  B[Browser] -->|HTTP, WebSocket| N[web: Nginx + React build]
  N --> D[backend: Django, ASGI]
  D --> P[(PostgreSQL)]
  D --> R[(Redis)]
  D --> O[Ollama]
  D --> V[(Qdrant)]
  D --> A[ai-service: embeddings, reranking]
  R --> W[worker: short tasks]
  R --> M[model-worker: imports]
  R --> X[document-worker: text extraction, OCR]
  X --> P
  R --> I[index-worker: passages, search index]
  I --> P
  I --> V
  I --> A
  S[scheduler] --> R
  W --> P
  M --> P
  W --> O
  M --> O
```

## Code layout

| Path | Holds |
|---|---|
| `backend/ai` | Ollama client, file-format readers, compatibility rules. No Django imports, so the training and retrieval services of later phases can reuse it |
| `backend/ai/documents` | Readers for each file type, OCR, classification rules, and the process that runs them |
| `backend/ai/retrieval` | Passages, BM25 weights, embedding and reranking service, Qdrant client, question planning, citation check |
| `backend/apps/retrieval` | The index, search, and connections between documents |
| `backend/apps/chat` | Conversations, the choice of sources, and the answer |
| `backend/ai/style` | Measures how documents are written, derives rules, checks texts and facts, and words the instructions for the model |
| `backend/apps/styles` | Writing styles with versions and approval, terminology, and writing in a style |
| `backend/apps/documents` | Documents, versions, categories, knowledge bases, and in `access.py` who may see what |
| `backend/apps/accounts` | Users, roles, permissions, departments, sign-in |
| `backend/apps/audit` | The audit log |
| `backend/apps/model_registry` | Models, versions, imports, exports, prompt streaming |
| `backend/apps/monitoring` | Dashboard figures, hardware readings, health checks, live events |
| `frontend/src` | React, TypeScript, Ant Design |

Views validate and check access. The work is in `registry.py`, `importing.py` and `packaging.py`, which background
tasks use too.

## Decisions

**Two kinds of model.** Ollama runs GGUF files, usually quantized. LoRA training needs a Hugging Face checkpoint
in safetensors format. The registry keeps them apart as *runtime* models and *checkpoints*, and `ai/compatibility.py`
explains what a model still needs. An Ollama model is never offered as a training base.

**Checkpoints are not sent to Ollama.** In Ollama 0.40, importing safetensors needs its MLX runtime, which
the standard Linux image does not have; it answers "MLX runtime is not available". Checkpoints are therefore stored for training,
and converting them to GGUF belongs to phase 6.

**Settings are versioned in the platform.** Each save adds an immutable version, and the newest is sent with every
prompt. "Build a custom model" writes settings into Ollama itself, for use outside the platform.

**Every answer has a length limit.** Without one, Ollama can generate forever and block other users. The default
is 4,096 tokens (`DEFAULT_MAX_OUTPUT_TOKENS`).

**Sessions, not tokens.** The interface and the API share one address, so an HttpOnly session cookie with CSRF
protection is simpler and safer than tokens in the browser, and ends at once when an account is disabled.

**Access is denied by default.** Each view names the capability it needs, a view that names none is closed, and a
test checks that all of them do. Roles are rows in the database, seeded from `accounts/capabilities.py`.

**Files are untrusted.** Pickle weights are refused, Python files in model folders are dropped, headers are checked
against the file size, and packages are unpacked only against their own checksum list.

**Offline is enforced, not assumed.** The database, queue, scheduler and bundled Ollama have no route out. The
content security policy stops the browser from loading anything from another address. When the host's own Ollama is used,
the backend and workers join a second network to reach it, which on a connected machine could also reach
the internet; the platform's code makes no such requests.

## Documents

```mermaid
flowchart LR
  U[Upload] --> C[Check type, size, duplicate] --> Q[Queue] --> E[Extract in a separate process]
  E --> S[Structure: headings, lists, tables, pages] --> K[Classify, find reference and date] --> D[(Blocks)]
```

**One result for every format.** Each reader produces the same blocks: heading, paragraph, list item, table, image or
note, with page and section. Passages and citations are built from them without knowing the format.

**One place decides access.** `documents/access.py` is the only code that says who sees a document. Lists, files,
page pictures, counts, knowledge bases, search and chat all start from it. A knowledge base never widens
access: a reader sees only the documents in it that they could open anyway. A duplicate is only reported
when the uploader can see the other copy.

**Uploaded files are opened in isolation.** The web server only checks signatures. Reading happens in the document
worker, which has no network route except to the database and the queue. Each file gets its own process with a time and
memory limit and without the platform's secrets. LibreOffice runs with macros and linked files turned off. Browsers
receive page pictures or a download, never the original for display.

**Page numbers of Word files** come from laying the file out with LibreOffice, so they can differ slightly from Word.

**Classification uses editable phrases, not a language model.** It works without a model, gives the same answer each time
and can show its evidence. A person's choice always wins, also after processing again.

**A new version replaces the old one only after it was read successfully.** Earlier versions stay available.

## Search and chat

```mermaid
flowchart LR
  Q[Question] --> P[Plan: kind of question, parts] --> H[Search by meaning and by words]
  H --> F[Merge ranks] --> G[Follow connections, when asked] --> J[Rerank] --> C[Choose sources]
  C --> L[Language model] --> K[Check citations]
```

**Small passages are searched, whole sections are read.** A passage has about 220 tokens, so that its vector stands for
one thought. The model gets the section around it. Title, reference and section name are indexed with each passage.

**Two searches in one database.** Qdrant holds a vector for the meaning and a sparse vector with BM25 weights for the
words, so document numbers and names are found exactly. Both result lists are merged by rank, and a reranking model
then compares the question with each passage. Its score also decides whether the documents answer the question at all.
If nothing is relevant, the language model is not asked, because it could only make something up.

**The database decides who sees what.** Every search starts from the documents the user can open, and the passages are
loaded from PostgreSQL through the same rule again. Qdrant stores vectors and document numbers, no text and no
permissions, so a change of access works at once. Saved answers hide sources that the reader has lost access to.

**Connections come from the text, by rule.** References to document numbers ("supersedes HR/POL/2023/4"), names and
abbreviations are found with patterns and stored in PostgreSQL. This gives the same result every time and shows the
sentence it came from. When a replaced document and its successor both answer a question, only the successor is used,
unless the question is about the past or names the old one.

**Citations are checked after the answer.** Each sentence is compared with its sources by words and numbers. Source
numbers that don't exist are removed, missing ones are added where a source clearly says the same, and the reader is
told about figures and sentences that no source supports. This catches invented facts, not every wrong conclusion.

**The AI service runs on the processor.** The two models are small, and the GPU stays free for the language model. ONNX
Runtime runs the same models as Sentence Transformers without PyTorch, which keeps the image several times smaller. Its
reporting to Microsoft is switched off, and the service has no route out.

**The work list is in PostgreSQL.** A document is marked when it has to be indexed, and a check each minute picks up
what was missed: after an upgrade, a restart, a change of the embedding model, or a restored backup.

**Quality was measured.** On the sample collection, the answer was among the sources for 22 of 22 questions with the
English models, and for 20 of 22 with the multilingual ones. This collection is small, so test with your own documents.

## Writing styles

```mermaid
flowchart LR
  D[Documents of one kind] --> M[Measure each] --> R[Rules most of them follow] --> A[Draft: a person reviews and approves]
  A --> W[Language model writes] --> C[Check rules, terms and facts] --> T[Text with a report]
```

**Rules are measured, not guessed by a language model.** A program measures each document: parts of a letter, sections,
numbering, length of sentences, passive voice, date format, standard phrases and about 30 other things. What most
documents share becomes a rule, with the number of documents behind it and places that show it. This takes seconds
without a GPU, gives the same result every time, and can be checked by a person.

**A rule is a kind and a value.** Its wording is made from these in `ai/style/rules.py`. So the same rule can be shown to
people, given to the model and checked by a program, and two styles can be compared rule by rule. Free rules are possible too;
the model gets them, but no program can check them.

**Nobody writes with a style before a person approved it.** An analysis only changes a draft. An approved version
never changes, and going back to an earlier one is one click. A new analysis keeps what a person set or turned off.

**The model is trusted with the wording only.** After writing, the text is measured like a document and compared with the
rules. Numbers, dates, document numbers and names are compared with the original text, so a lost or invented figure is
always shown. A sentence that got another meaning is not, and the page says so.

**An example shows the layout, without its content.** When a complete document is written, the model sees the start of a
typical one that the user may open. Dates, numbers and the people it was written to and by are replaced by
placeholders first, because small models copy them into the new text.

**Styles don't widen access.** An approved style serves its department or the whole organization. The documents behind it
keep their own access: titles and example sentences are shown only to people who can open them. Private documents can't be
used. Standard phrases can still come from restricted documents, so the person who approves is told.

**Terms are decided by people.** Suggestions are counted for each person from the documents that person can open. Spellings
that differ ("flow meter", "flow-meter") are brought together, because these need a decision most.

**Style and knowledge stay apart.** Writing in a style uses no facts from the documents. Answers with sources are the work of
the chat, and documents that combine both come with phase 7. Approved texts can become training data in phase 5.

## Left out on purpose

- **Apache Tika, Unstructured and Pandas**: PyMuPDF, python-docx, openpyxl, python-pptx and LibreOffice cover every
  required format and keep more structure. Tika would add a Java server.
- **A training service** arrives with phase 5. The dashboard names its figures as planned instead of showing zeros.
- **LangChain and LlamaIndex**: the steps from question to answer are a few hundred lines, and access checks and citations
  need control over each of them.
- **A graph database**: connections are followed for one or two steps, which PostgreSQL does well.
- **Finding connections with a language model**: it would take minutes per document without a GPU and invent some of them.
- **Tailwind CSS**: Ant Design covers the interface, and two styling systems would overlap.
- **A separate frontend container**: Nginx serves the built files itself.

## Known limits

- The prompt endpoint `POST /api/v1/models/{id}/generate/` streams JSON lines and is not in `openapi.yaml`. Its body
  is `{"prompt": "...", "system_prompt": "...", "parameters": {}}`; only model administrators may send the last two.
- `POST /api/v1/conversations/{id}/ask/` streams JSON lines too. Its body is `{"content": "...", "mode": "documents",
  "thorough": false, "model": null, "knowledge_bases": [], "documents": []}`; the last line holds the checked answer.
- `POST /api/v1/write/` streams JSON lines as well. Its body is `{"mode": "rewrite", "text": "...", "profile": null,
  "whole": true, "wish": "", "model": null, "original": null}`; the last line holds the text and its report.
- Rules about grammar (passive voice, contractions, obligation words, spelling, standard phrases) are made for English.
  Structure, numbering, lengths and formats are measured in every language.
- The newest 100 documents of a style are read, and the first 4,000 blocks of each.
- A long text is rewritten in parts that don't know each other. A very small model (1.5B) gets the layout right but can change
  the meaning of a sentence, so its texts need careful reading.
- Only the version in use of a document can be searched.
- A summary of a document that is longer than the model's context uses parts at even distances, and says so.
- The rules for the kind of question, names and abbreviations are made for English. Other languages are searched by
  meaning and words.
- Word rarity for BM25 is counted over all documents, not only those the user can open.
- Small language models (below about 7B) follow the rules for sources less reliably. The citation check shows it.
- Split GGUF files must be merged before import.
- Tables are found in PDFs only when they have drawn lines. In scans, tables are read as plain text.
- An Excel file written by a program and never opened in Excel has no saved results, so its formulas are shown instead.
- Text files must be UTF-8, UTF-16 or Windows-1252.
- PyMuPDF is licensed under the AGPL or a commercial licence. Using it inside the organization is fine; giving the
  platform to others, or offering it to outside users over a network, needs a look at those terms.
