# Architecture

## Containers

| Container | Job | Database role |
| --- | --- | --- |
| `web` | Next.js. Pages, and a proxy that passes API calls on. Cannot reach the database. | none |
| `api` | FastAPI. Accounts, documents, search, answers. Also runs research and evaluation in the background. | `app_api`: sees one organisation and only documents the person may read |
| `worker` | Reads documents, builds the search index, follows Google Drive, cleans up. | `app_worker`: sees one organisation per job |
| `models` | Turns text into vectors (bge-m3, ONNX). Downloads both models once and checks them. | none |
| `llm` | Writes answers (Qwen3.5 4B, llama.cpp). On Windows with an NVIDIA card it runs outside Docker. | none |
| `db`, `redis` | PostgreSQL 16 with pgvector; Redis only counts requests for rate limits. | |

Migrations run as a third role, `app_owner`, which no running service uses.

## From question to checked answer

```mermaid
sequenceDiagram
  participant P as Person
  participant A as API
  participant D as PostgreSQL
  participant M as Models
  P->>A: Question
  A->>M: Vector of the question
  A->>D: Search by words and by meaning, with the person's rights
  D-->>A: Up to eight passages
  alt nothing found
    A-->>P: Your documents do not answer this
  else
    A->>M: Write from these passages, name one per sentence
    M-->>P: Text appears while it is written
    A->>M: Does the passage support this sentence? (one by one)
    A->>A: Do all numbers stand in the passage?
    A-->>P: Sentences with quotes and verdicts
  end
```

## Research

```mermaid
flowchart TD
  T[Topic] --> S0[Look at what the documents say]
  S0 --> PL[Plan 2 to 5 questions]
  PL --> Q{Next question}
  Q --> SE[Search] --> WR[Write a section] --> CH[Check every sentence] --> Q
  WR -- no answer --> RE[Search once more in other words] --> WR
  RE -- still nothing --> MI[List as not answered] --> Q
  Q -- all done --> RV[Review: at most 2 further questions] --> Q
  RV --> SU[Summary from supported findings, checked again]
```

The number of steps is limited from above. Every step is stored, so a restart loses at most one section.

## Decisions

| Decision | Reason |
| --- | --- |
| Rights live in the database (row-level security) | A forgotten condition in the code cannot show a foreign document |
| Research and evaluation run in the API, not in the worker | Only the API's role is held to what a person may read |
| Own job queue in PostgreSQL | A job is stored together with the change that needs it, and one service fewer has to run |
| Words and meaning are ranked apart and then merged | Names and numbers need words, other languages need meaning |
| bge-m3 for search | Best of the candidates in our comparison of 13 languages |
| A small local model for answers | No cost and no text leaves the computer; every sentence is checked because small models make mistakes |
| Quotes are copied, never generated | A quote that the model wrote would prove nothing |
| The API can store secrets but not read them | A break-in there does not open connected accounts |

## Code

```
backend/app/core         settings, database, secrets, errors, limits
backend/app/identity     accounts, sessions, roles, teams, keys, audit
backend/app/knowledge    knowledge bases, documents, versions, storage
backend/app/ingestion    reading files, language, passages
backend/app/embedding    the search model and its comparison
backend/app/retrieval    search
backend/app/assistant    answers and their check
backend/app/research     reports
backend/app/evaluation   measured questions
backend/app/connectors   Google Drive
backend/migrations       database changes, forwards and backwards
frontend/app             pages
frontend/messages        texts in 13 languages
```
