# AgentGuard

**Local AI security lab** · FastAPI · React · PostgreSQL · Qwen2.5

Which passages did the model use, and who authorized the agent to act? AgentGuard lets you trace both decisions. Ask questions about a document, inspect the evidence behind each answer, and follow a simulated refund from request to human review.

[Setup guide](LOCAL_USER_MANUAL.md) · [Project report](output/pdf/AgentGuard-product-report.pdf) · [Validation results](VALIDATION.md) · [Mobile preview](docs/images/mobile.png)

![Document Q&A showing a local model answer and its source passage](docs/images/desktop.png)

## Run the demo on Windows

Start Docker Desktop in Linux container mode. With Git installed and access to this repository, run these commands in PowerShell.

```powershell
git clone https://github.com/Muhammad-Soban-10/AgentGuard.git
cd AgentGuard
& ".\Start AgentGuard AI.cmd"
```

On first launch the script downloads a 491 MB [Qwen2.5 0.5B Instruct model](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF), verifies its checksum, creates local settings and starts the services. Internet access is needed for the first build. No hosted model key is required.

1. Open [Document Q&A](http://localhost:5173/knowledge) and sign in with the local demo account `demo-admin` / `demo-change-me`.
2. Upload [Aurora.txt](examples/Aurora.txt) and ask **What is the refund deadline for Project Aurora?** Check for **37 days after delivery** in the answer and the source passage. Select the × beside the file to remove it.

Use synthetic documents. Anyone with the same demo login shares its library. The application stores extracted text in PostgreSQL. To stop the stack while retaining the database, run `docker compose --profile ai stop`. If an older copy is running on the same ports, stop that copy first.

## How document retrieval works

```mermaid
flowchart LR
    A[Question] --> B[Authorized library]
    B --> C[BM25 ranking]
    C --> D[Passage inspection]
    D -->|Up to 3 passages| E[Local Qwen]
    D -->|No usable match| F[Skip generation]
    E --> G[Answer and sources]
```

The API inspects up to twelve candidates. Compare the returned passages with the answer before relying on it. The support agent uses a separate policy workflow.

## What to explore

| Workflow | Behavior in this build |
| --- | --- |
| Document Q&A | Keycloak identifies the user. FastAPI splits text, stores chunks, ranks authorized passages with BM25 and inspects the selected text. The local model receives up to three passages. The UI shows the answer and evidence. |
| Model gateway | Compose routes authenticated prompt requests through a shared backend generation service. It applies prompt rules and output redaction. The stream endpoint buffers the entire answer for inspection. |
| Prompt & RAG security | The manual inspector evaluates passages entered by the reviewer. This is separate from automatic retrieval. |
| Support agent | Fixed rules call the authorization service. An approved fictional refund updates the local ledger. No real payments are issued. |
| Governance | The application includes registry, session, MCP trust, memory, policy, approval, investigation and audit views. Integration depth varies by workflow. |

## Limits

- Keyword retrieval may miss paraphrases. There is no embedding index or vector search. A small model may give wrong answers even with a relevant passage.
- The library supports searchable PDFs, UTF-8 TXT and Markdown. Limits are 20 documents per library, 2 MB and 100,000 characters per file, and 60 pages per PDF. Scans require OCR elsewhere.
- The live model handles one generation at a time per API process. Non-prompt gateway event hooks remain observation-only. Some standalone tests use fixtures.
- The sample credentials, local HTTP configuration and synthetic integrations are for development. Production deployment and independent evaluation remain outstanding.

## Repository map

| Path | Contents |
| --- | --- |
| [backend](backend/) | FastAPI, SQLAlchemy, document ingestion and policy services |
| [frontend](frontend/) | React, TypeScript and Vite dashboard |
| [gateway](gateway/) | Client authentication and model proxy |
| [workers](workers/) | Background processing |
| [database](database/) | Alembic migrations |
| [deployments](deployments/) | Keycloak realm, telemetry and deployment examples |
| [fixtures](fixtures/) and [tests](tests/) | Synthetic cases and cross-service tests |
| [scripts](scripts/) | Launchers, checks and operational utilities |
| [docs](docs/) | Design decisions, API contracts and historical engineering records |

The [current project report](output/pdf/AgentGuard-product-report.pdf) and [validation notes](VALIDATION.md) describe this snapshot. Earlier handover and evidence documents refer to prior milestones.

## License and use

Internal project deliverable. Participation terms, confidentiality, ownership and
permitted use are governed by the written agreement between the contributors and
the project coordinator.

This repository grants no open-source license. Review the [sharing checklist](PUBLISHING.md) before distributing any part of the project.
