# Operations and details

## Update without losing data

Extract the new version over the old folder, so that `.env` stays, and start it again. The database is updated by itself. Accounts and files live in the Docker volumes `platform_db` and `platform_files`, the language model in `platform_models`; `docker compose down -v` would delete them.

## The language model

The first start downloads bge-m3 (int8, about 590 MB, MIT licence) from Hugging Face and checks its SHA-256. Until it is ready, search compares words only and says so. Texts and questions never leave the computer. ONNX Runtime, the library that runs the model, reports its use to Microsoft by default; this is switched off (`ORT_DISABLE_TELEMETRY`) and tested.

## The model that writes answers

Qwen3.5 4B (Apache 2.0, 4-bit, 2.7 GB) runs in llama.cpp's server, in the container `llm`. With an NVIDIA card on Windows, `BASLAT-TAM.bat` runs the same server outside Docker through `yapay-zeka.ps1`, because Docker Desktop's own virtual machine (Docker VMM) cannot use the graphics card. It listens only on this computer and asks for the key `LLM_KEY` in `.env`. Without a card the container does the work on the processor, much slower. On Linux servers with an NVIDIA card use `docker compose --profile llm -f compose.yaml -f compose.gpu.yaml up`. The `models` container downloads the file and checks its SHA-256. Nothing is sent to a provider and nothing costs money. Another provider needs one class with the methods of `LanguageModel` in `backend/app/llm/client.py`; none is built yet.

How an answer is made: complete a follow-up question, search with the rights of the person, write with a passage number behind each sentence, then check. The quote is copied from the document. The verdict comes from a second question to the model, and a rule lowers it when the claim holds a number the passage does not. Without matching passages the model is not asked.

## Research

A topic becomes a report: the model plans two to five questions from what the documents say about the topic, every question is searched and answered as its own section, a question without an answer is searched once more in other words, a review adds at most two questions, and a summary is written from the supported findings. Every sentence is compared with its passage, as in the workspace. The number of steps is fixed from above (seven sections, two searches each, 30 minutes).

It runs in the API process, not in the worker, because only the API's database role is held to what a person may read. The rights are read again before every step. Finished sections are stored, so work that was interrupted by a restart goes on where it stopped. One run at a time, because the model answers one question at a time. Code: `backend/app/research`.

## Figures and evaluation

The home screen shows questions per day, supported sentences, the median answer time and the state of the documents. Administrators see the organisation, others only themselves; nobody sees whose question it was or what it said. Figures without data say so. Sentences are counted since version 0.10.0.

The evaluation page asks questions with known answers through the normal search and answer path. The model can write questions from the documents (12 at a time, 3 of them without an answer; a pair is kept only if the passage proves the answer), and people add their own. Measured are: right passage found, right answers, nothing invented when there is no answer, supported sentences and time. The same model writes, answers and grades, so the figures show changes better than absolute quality. Questions and results are private to the person, because they contain text from documents. Code: `backend/app/evaluation`, `backend/app/insights.py`; research and evaluation share the runner in `backend/app/background.py`.

## Google Drive

An administrator connects a folder with the access data of the organisation's own Google project (steps on the Integrations page). The worker then keeps a knowledge base equal to that folder: the first run reads everything, later runs (every 15 minutes) ask Google only for changes, and once a day everything is read again. Google Docs, Sheets and Slides are exported to the Office formats.

- **Rights:** a document is open to the members Google would let find it, matched by email address, and to the person who connected the account. Files shared only by link or with a group stay closed to others. Rights are applied before a new version is downloaded.
- **Secrets:** AES-256-GCM with `SECRETS_KEY` from `.env`, bound to the organisation and purpose. The API can write them but not read them; only the worker decrypts. Losing the key means connecting again.
- **Consent:** OAuth 2.0 with state, PKCE and the scope `drive.readonly`. While the Google project is in the state "Testing", Google ends the permission after 7 days.
- **Disconnecting** withdraws the permission at Google and deletes the documents here.
- **Tested** against a stand-in for Google (`backend/tests/fake_google.py`), because Google cannot be reached from the test environment. Limits: 5,000 files, 1,000 subfolders, 50 MB per file, 10 MB for exports.

Code: `backend/app/connectors`. Settings, System shows administrators what runs, how much is used, and work that was given up.

## Security and speed

- **Browser:** a content security policy with a new one-time value for every page; only scripts of this server run, and pages can talk to this server only.
- **Containers:** no special rights, no way to gain any, and the web container cannot reach the database. Only port 3000 is open, and only on this computer.
- **Cleaning up:** every six hours the worker removes ended sessions, expired invitations and finished jobs, and files no document points to. If most files look lost, it deletes nothing. The audit log is never touched.
- **Speed:** measured with 40 people clicking at once, 2,000 documents and 40,000 passages on two processor cores, load generator included: 81 requests per second, search 0.6 s (median). One person alone waits 0.12 s for a search. Answers of the language model are not part of this.

`MODEL-TESTI.bat` compares five models on the Belebele dataset in 13 languages (about 3.5 GB, one to three hours) and writes `model-testi/sonuc.txt`. The chosen model is set with `EMBEDDING_MODEL` in `.env`: `e5-small`, `e5-base`, `bge-m3`, `arctic-l` or `qwen3-0.6b`. The worker then indexes all documents again by itself.

## Run the backend

Needs Python 3.13, [uv](https://docs.astral.sh/uv/), PostgreSQL 16 with pgvector 0.8, Redis 7 and `pdftotext` (package `poppler-utils`).

    createdb colophon
    psql -d colophon -v owner_password=... -v api_password=... -v worker_password=... -f backend/migrations/sql/bootstrap.sql
    cd backend
    cp .env.example .env            # fill in the passwords
    export COLOPHON_MIGRATION_URL=postgresql+psycopg://app_owner:...@localhost/colophon
    uv run alembic upgrade head
    uv run uvicorn --factory app.main:create_app
    # model service, in a second terminal:
    uv run uvicorn --factory app.embedding.server:create_app --port 8010
    # worker, in a third terminal, with the app_worker login and the same COLOPHON_STORAGE_DIR:
    COLOPHON_DATABASE_URL=postgresql+psycopg://app_worker:...@localhost/colophon uv run python -m app.worker

`/readyz` reports whether the database is usable; the API description is at `/api/v1/docs`.

Then start the web app with `BACKEND_URL=http://127.0.0.1:8000 npm start` in `frontend`.

## Known limits

- The model was chosen on 24 December 2026 by a comparison on a computer with 12 cores (`docs/evidence/model-comparison.json`): 250 passages and questions in 13 languages. bge-m3 found the right passage first in 91.5 % (same language) and 85.2 % (other language). The fifth candidate, qwen3-0.6b, stopped in the middle and has no result.
- Interface translations were drafted by an AI model and need review by native speakers.
- The product name is set in `frontend/lib/product.ts` and has not been checked for trademarks.
- There is no email sending yet: invitation links are copied by hand, addresses are not verified and a forgotten password cannot be reset.
- Limits per network address need a proxy in front that sets `X-Forwarded-For`; without one a client can choose its own value. Limits per account do not depend on it.
- Scanned pages are reported, not read: there is no text recognition for images yet.
- Some PDF programs store Arabic letters in the wrong order. In our test files 77 % of the Arabic words were recovered; the other 12 languages reached 98 to 100 %. Word files are not affected.
- Files are kept on the disk of the server. Several servers would need a shared store, which is not built.
- Pillow 13.0.0 (needed by python-pptx) has an open advisory, GHSA-rr9w-vmjp-9cg9, without a fixed version. It concerns ImageMath, which this product does not call.
- Passages below a similarity of 0.361 are left out and those below 0.452 are shown as weaker matches. In the comparison 5 % of the right passages lay below the first limit and about 25 % below the second.
- Results are not reranked by a second model yet.
- The verdict of a small model can be wrong in both directions. It is a help for reading, not a proof.
- An answer that is already written stays in the conversation when a document is deleted or closed; its sources disappear.
