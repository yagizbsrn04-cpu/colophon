# Colophon

**Ask questions across your organisation's documents. Every sentence of the answer shows its source, and says whether the source supports it.**

**[Try the interface](https://yagizbsrn04-cpu.github.io/colophon/)** (sample content, no real answers) · [Türkçe](README.tr.md) · [Architecture](docs/ARCHITECTURE.md) · [Deployment](docs/DEPLOYMENT.md) · [Demo script](docs/DEMO.md) · [Operations and limits](docs/OPERATIONS.md)

![A question in Turkish, answered from an English PDF, with the quote beside it](docs/images/answer.png)

*A real answer of the local model: the question is Turkish, the document is English, and the green line marks a sentence its source supports.*

Everything runs on your own computer: search, answers and checks use open models. No paid service, and no text leaves the machine.

## In plain words

A company has hundreds of contracts, manuals and reports. Somebody wants to know when a contract can be ended. Instead of opening file after file, they type the question. The answer names the document and the page, and shows the sentence it comes from.

What makes it different from a general chatbot:

- It answers from your own documents, not from what a model once learned.
- Every sentence shows its source. When the documents do not answer a question, it is built to say so.
- The documents stay on your computer, and people get answers only from what they may read.

It can still be wrong, so look at the source before an important decision.

## Where it helps a company

| Team | A question it can answer from your documents |
| --- | --- |
| **Legal and purchasing** | When can we end this supply contract, and what does it cost? |
| **Human resources** | How many days of leave does a new employee get? |
| **Quality and production** | Which check does the procedure require before delivery? |
| **Support and sales** | Does our warranty cover this case? |
| **Management** | What do all reports together say about delivery delays? (as a research report) |

- **Less searching.** One question instead of opening ten files, and the passage is one click away.
- **Answers one can check.** Every sentence shows its source, so nobody has to trust the model blindly.
- **Across languages.** A Turkish team can ask about a German contract.
- **Everyone sees only their own.** Rights apply to search, answers and reports alike.
- **Documents stay in the house.** No cloud service, no fee per question.

It supports people who decide; it does not replace legal or professional advice.

## What it does

| Area | |
| --- | --- |
| **Workspace** | Questions and follow-ups. Answers come only from documents the person may read. Without an answer it says so instead of guessing. |
| **Evidence** | Each sentence is compared with its passage: supported, partly supported or not supported. Quotes are copied from the document, never written by the model. |
| **Research** | A topic becomes a report: questions are planned, searched one by one, checked and summarised. Open questions are listed. |
| **Search** | By words and by meaning, across 13 languages: a Turkish question finds a German contract. |
| **Knowledge** | PDF, Word, Excel, PowerPoint, text and CSV, with folders, tags, versions and access for single documents. |
| **Google Drive** | Keeps a folder in step, including who may see what. |
| **Evaluation** | Measures the answers with questions whose answers are known. |
| **Administration** | Roles, teams, invitations, API keys, audit log, system state. Several organisations, strictly separated. |

![A research report with checked sentences](docs/images/research.png)

## Start

**Windows:** install [Docker Desktop](https://www.docker.com/products/docker-desktop/), start it, and double-click `BASLAT-TAM.bat`. With an NVIDIA card the answers are written on the card.

**Linux and macOS:**

```sh
for n in DB_ADMIN DB_OWNER DB_API DB_WORKER; do echo "${n}_PASSWORD=$(openssl rand -hex 24)"; done > .env
echo "LLM_KEY=$(openssl rand -hex 24)" >> .env
echo "SECRETS_KEY=$(openssl rand -hex 32)" >> .env
docker compose --profile llm up --build
```

Open http://localhost:3000 and create an account. The first start downloads the models (about 3.3 GB). 16 GB of memory are recommended; without a graphics card, answers take minutes instead of seconds.

**Only the interface, with sample content:** `cd frontend && npm ci && npm run build && npm run preview`

## How it works

```mermaid
flowchart LR
  B[Browser] --> W[Web app<br/>Next.js]
  W --> A[API<br/>FastAPI]
  A --> D[(PostgreSQL<br/>pgvector)]
  A --> R[(Redis<br/>rate limits)]
  A --> L[Answer model<br/>llama.cpp]
  A --> E[Search model<br/>ONNX]
  K[Worker] --> D
  K --> E
  K --> F[(Files)]
  A --> F
  K -. read only .-> G[Google Drive]
```

1. The worker reads a document in a sandbox, cuts it into passages and stores their words and vectors.
2. A question is searched by words and by meaning, only among the documents this person may read. The database enforces that itself, with row-level security.
3. The model writes an answer from these passages and names one behind each sentence.
4. Every sentence is held against its passage, by a second question to the model and by a rule for numbers.

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Measured, not claimed

| What | Result |
| --- | --- |
| Automated tests | 338 backend, 64 unit, 170 browser, all passing ([logs](docs/evidence)) |
| Right passage in first place, 250 questions in each of 13 languages | 91.5 % same language, 85.2 % other language ([data](docs/evidence/model-comparison.json)) |
| 40 people at once, 2,000 documents, two processor cores | 81 requests per second, search 0.6 s ([log](docs/evidence/load.log)) |
| First answers of the real model, 5 questions on a laptop (RTX 4050) | 5 of 5 right, 8 of 10 sentences supported, 6.3 s median |

Five questions are a first look, not a proof of quality.

## Security

Tenant isolation and document rights in the database, not only in the code · sandboxed file parsing · Argon2id passwords · encrypted secrets the API cannot read back · strict content security policy · containers without special rights · an audit log. Tests include attacks: foreign tenants, stolen sessions, hidden instructions in documents, damaged and hostile files.

## Limits

- The verdict of a small model can be wrong. It helps with reading, it does not prove.
- The Google Drive connection is tested against a stand-in, not yet with a real account.
- No email is sent: invitation links are copied by hand, and a forgotten password cannot be reset.
- Scanned pages are reported, not read.
- Translations were drafted by an AI model and need review by native speakers.

The full list is in [docs/OPERATIONS.md](docs/OPERATIONS.md#known-limits).

## Develop

```sh
(cd backend && bash run-checks.sh)     # format, lint, types, tests on a real PostgreSQL
(cd frontend && bash run-checks.sh)    # types, lint, unit, build, browser
```

Python 3.13, FastAPI, SQLAlchemy, PostgreSQL 16 with pgvector · TypeScript, Next.js 16, React 19, Tailwind 4 · Models: Qwen3.5 4B (Apache 2.0) and bge-m3 (MIT).

## License

[MIT](LICENSE), © 2026 Hasan Yağız Başaran. The models and libraries keep their own licenses.

Built with the help of Claude (Anthropic).
