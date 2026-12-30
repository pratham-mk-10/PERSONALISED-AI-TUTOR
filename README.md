# Personalised AI Tutor

A Class 10 physics tutor for **Light – Reflection and Refraction**. Students can study illustrated lessons, manipulate selected diagrams, solve mirror problems, take quizzes and review their progress. A separate **Material AI** panel answers questions about uploaded notes and builds narrated slide decks.

Capstone team — Pratham, Rajat, Rachan and Pavan.

## Run locally

Use Python 3.11 or 3.12, PostgreSQL with the command-line tools available, and Node.js 22.12+ with npm. The locked Vite version also accepts Node 20.19.x or later in the 20.x series. Start in the repository root.

### 1. Configure a development database

Create a fresh database on a running PostgreSQL server. Supply your own PostgreSQL role in place of `postgres` if needed.

```sh
createdb -U postgres question_bank
```

Copy [.env.example](.env.example) to **.env at the repository root** if you do not already have one. Use `Copy-Item .env.example .env` in PowerShell or `cp .env.example .env` in a POSIX shell. Replace the placeholders. Keep credentials out of Git.

| Setting | How the application uses it |
| --- | --- |
| `DATABASE_URL` | Preferred connection string, e.g. `postgresql://postgres:YOUR_PASSWORD@localhost:5432/question_bank`. URL-encode special characters in credentials. |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Alternative connection fields. Remove or empty `DATABASE_URL` to use them. |
| `DB_SSLMODE` | Set when required by the database provider. |
| `GEMINI_API_KEY`, `MISTRAL_API_KEY` | Configure for model-backed features. The [gateway](backend/llm_gateway.py) tries Gemini candidates and can fall back to Mistral Small with a configured key. |
| `GEMINI_MODEL` | Optional preferred Gemini model. The gateway defaults to `gemini-2.5-flash`. Model access depends on the provider and account. |
| `VITE_API_URL` | Optional **frontend** setting in `frontend/.env.local`. Defaults to `http://localhost:8000`. Use a base URL without a trailing slash and restart Vite after changing it. |

### 2. Seed and start the API

```sh
python -m venv .venv
```

Activate with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS/Linux. Then run from the **root**.

```sh
python -m pip install -r backend/requirements.txt
python backend/database/seed_db.py
python run_backend.py
```

The [seed script](backend/database/seed_db.py) creates schema, loads topic misconceptions from [the shared catalog](shared/misconception_tags.json) and upserts descriptive questions and rubrics. It also deduplicates existing topic mappings. Use a development database. The MCQ bank fills during use. Several modules create or update tables on demand, so the application role needs schema permissions.

Open [API docs](http://localhost:8000/docs) and [health](http://localhost:8000/health). Check for **`"database": "ok"`**. A successful HTTP response with `"status": "ok"` can still report an unavailable database. This check runs `SELECT 1` and does not verify seed data or model access.

### 3. Start the React app

In a second terminal from the root, run the following commands. `npm ci` replaces the installed dependency tree using the frontend lockfile.

```sh
cd frontend
npm ci
npm run dev
```

Open the URL Vite prints, normally [localhost:5173](http://localhost:5173). Register a development account, open **Plane Mirror Basics**, work through the lesson and submit a quiz. Return to the dashboard and open progress to check that answers were recorded. Test Material AI separately with a short text file containing a fact you can verify.

## How a session works

1. **Account and topic selection.** [App.jsx](frontend/src/App.jsx) switches between onboarding, dashboard, lesson, progress and sandbox views. Registration and login use bcrypt password hashes. The [Zustand store](frontend/src/state/sessionStore.js) retains the user in browser local storage under `apt_user`. Topic progress and student history use PostgreSQL.
2. **Lesson.** The dashboard opens a topic-specific sequence of explanations, demonstrations, activities and tests. The sequence varies by topic. [RefractionSession](frontend/src/components/session/RefractionSession.jsx) handles the refraction stages. [React/SVG components](frontend/src/svg-engine/) implement the diagrams and interactions. Some lessons use bundled audio, and the API also provides speech through Edge TTS.
3. **Practice.** [QuizPage](frontend/src/components/quiz/QuizPage.jsx) supplies topic context, difficulty and lesson scope to the API. The [question bank](backend/assesment_agent/question_bank.py) looks for unseen questions, generates more when needed and tracks which questions were served. If the bank is unavailable, generation can proceed without history tracking. Repeats are possible.
4. **Feedback.** The API evaluates submissions, records behavior and returns results that can include misconception tags, explanations and visual template identifiers. The client selects available correction components. A tag is an inference about the answer. Some errors have only text feedback.
5. **Review.** [StudentProgress](frontend/src/components/dashboard/StudentProgress.jsx) reads [dashboard aggregates](backend/database/progress_queries.py) including answer counts, accuracy, topic status, frequent misconceptions and descriptive scores.

| Curriculum area | Implemented examples |
| --- | --- |
| Light and reflection | Introduction to light, plane mirror images and applications, laws of reflection, angle and ray activities |
| Spherical mirrors | Real and virtual images, mirror identification, ray tracing, image formation, uses and mirror formula |
| Numerical practice | Solve for image distance, height or magnification, focal length and object distance, identify mirror type and solve combined problems |
| Refraction and lenses | Bending at a boundary, Snell’s law, glass slab, spherical lenses, image formation, lens formula and power |

### What changes after an answer

- **MCQs.** The [assessment code](backend/assesment_agent/) scores answers and associates errors with misconception tags. The [content code](backend/content-agent/) supplies explanation and template choices. For example, measuring an angle from the mirror surface can trigger a diagram showing the normal.
- **Retries.** The [adaptation function](backend/adaptataion-agent/adaptation_agent.py) recommends positive reinforcement for success. For a misconception it recommends visual feedback on attempt one, an explanation on attempt two and simplification with a lesson redirect from attempt three. The API returns strategy and redirect fields. The UI also offers targeted follow-up quizzes. These recommendations do not guarantee a unique animation on every retry.
- **Written answers.** The [descriptive evaluator](backend/assesment_agent/descriptive_evaluator.py) checks length, keyword or formula overlap and keyword-list patterns before model grading. It uses question-specific rubrics, a [grade cache](backend/assesment_agent/grade_cache.py) and error logging for flagged evaluations. Written questions depend on available database entries. Coverage varies by topic.
- **Numericals.** The [numerical activity](frontend/src/svg-engine/reflection/interactive/NumericalChallenge.jsx) handles mirror practice and sends attempt data through a separate numeric endpoint.

## Material AI

Open **Material AI** on the dashboard. Upload notes, ask a question about them, or generate a **quick** or **detailed** deck. The [viewer](frontend/src/components/chat/SlideShowViewer.jsx) supports slide navigation, registered physics widgets and podcast playback.

- [Parsing](backend/material_agent/parser.py) extracts text from text-based PDFs, TXT and DOCX files. The backend also recognizes Markdown. The picker accepts PNG, JPEG and WebP, but the parser returns a placeholder for images. Scanned pages without extractable text need OCR before upload.
- [Retrieval](backend/material_agent/service.py) indexes chunks in the background and combines semantic matching with lexical search. The [vector store](backend/material_agent/vector_store.py) uses local ONNX inference with `BAAI/bge-base-en-v1.5`. The first model download needs Hugging Face access. Lexical fallback can give different results.
- Chat uses selected excerpts. Long documents can be sampled for slides. Check generated explanations against the original material. Invalid slide output can trigger a fallback deck.
- Uploaded material records and decks live in [process memory](backend/material_agent/cache.py). Restarting the API loses that session state. Vector and podcast caches can remain under `backend/cache/`. [Podcast synthesis](backend/material_agent/podcast_audio.py) uses Edge TTS for dialogue audio and timing.

## API and source map

[FastAPI routes](backend/orchestrator/routes.py) define the endpoints. Use the running server’s [/docs](http://localhost:8000/docs) for payloads and parameters. [The frontend API client](frontend/src/services/api.js) shows how the UI calls them.

| Purpose | Routes |
| --- | --- |
| Service | GET `/`, `/health` |
| Accounts and progress | POST `/api/auth/register`, `/api/auth/login` · GET `/api/topics/progress`, `/api/student/{student_id}/dashboard`, `/student/{student_id}`, `/student/{student_id}/memory` |
| Questions and assessment | POST `/get-questions`, `/generate-questions`, `/generate-misconception-quiz`, `/submit-answers`, `/evaluate`, `/submit-numeric-answer`, `/misconception-reason` |
| Written answers and diagnostics | GET `/descriptive-questions/{topic}`, `/debug/allowed-misconceptions` · POST `/eval/descriptive` |
| Speech and materials | GET `/api/tts`, `/api/material/{session_id}/list` · POST `/api/material/upload`, `/api/material/chat` · DELETE `/api/material/{session_id}/{material_id}` |
| Decks and podcasts | POST `/api/material/slides/generate` · GET `/api/material/{session_id}/slides` and its `/{slide_index}/podcast/audio` and `/{slide_index}/podcast/timing` subpaths |

Database access uses [psycopg2](backend/database/connection.py) and [SQL helpers](backend/database/models.py). The folder spellings in the links above match the repository. The orchestrator loads modules from the hyphenated content and adaptation directories dynamically.

## Checks and development tools

Run Python checks in the activated environment from the root. Install pytest separately. Use a disposable seeded PostgreSQL database for the dashboard and question-bank tests because they write data.

```sh
python -m pip install pytest
python -m pytest backend/tests/test_grader.py -q
python -m pytest backend/tests -q
```

Run frontend checks inside `frontend/`.

```sh
npm run test:unit
npm run build
```

`npm test` opens the manual animation gallery at `/test-animations`. The backtick key toggles the in-app sandbox. If the build cannot resolve KaTeX or tests report JSX errors, check `npm ls --depth=0` against [package.json](frontend/package.json) and reinstall with `npm ci` in the frontend directory.

[Evaluation scripts and saved reports](backend/evals/) cover written grading and material retrieval. Reports describe individual runs. [Scratch scripts](backend/scratch/) include experiments and database utilities, some of which change data or contact external services. Review them before running. [Design documents](docs/) and [shared API notes](shared/api_contracts.md) provide background.

## Deployment and privacy limits

Treat this as a development application. The launcher binds to all interfaces, [CORS allows all origins](backend/orchestrator/server.py), and routes accept client-supplied student or session IDs. Login returns an identity without an access token enforcing ownership on subsequent requests. Keep the service on a trusted network and add authorization before exposing student data.

Model-backed operations may send answers or document excerpts to external providers. Speech synthesis sends text to an external service. Use non-sensitive test data. Missing keys, network failures and quotas can affect grading, chat, question generation and narration differently. Local fallbacks cover only some paths.
