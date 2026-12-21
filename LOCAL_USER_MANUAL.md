# AgentGuard local user manual

AgentGuard helps a company decide what an AI agent may do and trace the outcome. This package includes a local support agent, a fictional order ledger, the security dashboard, and the services that run them. The refund demonstration uses deterministic rules and requires no AI provider account, API key, or payment account.

[Read the illustrated product report](output/pdf/AgentGuard-product-report.pdf) for a walkthrough of the current local AI workflow, test results and limitations.

## Document Q&A

1. Start Docker Desktop and double-click **Start AgentGuard AI.cmd**. PowerShell users can run `powershell.exe -NoProfile -File .\scripts\start_ai.ps1`. The first launch downloads a 491 MB [Qwen2.5 0.5B Instruct model](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) and the [llama.cpp CPU server](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md). The launcher checks the model checksum, creates a local service token and starts Compose with the AI profile. Keep the ignored `data/` folder private.
2. Open [Document Q&A](http://localhost:5173/knowledge) and use the local **demo-admin** account with password **demo-change-me**. Only connector administrators can manage libraries. Everyone using the same demo login shares its documents. Use synthetic examples.
3. Add a searchable PDF, UTF-8 text file or Markdown file. The limit is 20 documents per library, 2 MB and 100,000 extracted characters per file, and 60 pages per PDF. Scanned pages require external OCR. The database retains extracted text in chunks until you remove the document. Backups may retain earlier copies.
4. Choose one file or all files. Ask a question using words in the text. For example, upload a text file containing “The Aurora refund deadline is 37 days after delivery.” Ask “What is the Aurora refund deadline?” Review the passages below the answer. A generated answer or citation can still be wrong.
5. Use the × beside a document to remove its passages. To stop the services without deleting data, run `docker compose --profile ai stop`. Run the launcher to restart.

The server ranks matching private passages with BM25, inspects the first twelve candidates and sends up to three permitted passages to Qwen. It skips generation when nothing usable matches. Keyword search can miss paraphrases. There are no vector embeddings. English works best with the bundled small model. Model requests run one at a time per API process. The dashboard uses the authenticated backend directly. Compose gateway prompt requests share its prompt inspection and output redaction via an internal endpoint. The streaming route buffers the full answer for review before delivery. The original non-prompt event hooks remain observation-only.

The manual inspector takes user-provided passages. The refund example still follows fixed rules. Both work separately from the document library. Standalone gateway tests use fixture mode. A Compose launch without the AI profile will leave generation unavailable unless the model service is already running.

For troubleshooting run `docker compose --profile ai ps` and `docker compose logs --tail 30 model`. To repeat the live browser test with Edge and Node installed, run `node scripts/verify_knowledge_ui.mjs` from the project root. It uploads a temporary example and removes it after the test.

## 1. Prepare your computer

Install Docker Desktop with Docker Compose on Windows or macOS. On Windows, use Linux containers. Linux users can use Docker Engine with the Compose plugin. Start Docker and wait for the engine to be ready. The first build needs internet access to download the images and packages.

Extract the ZIP, or clone the repository. Open a terminal in the folder containing `docker-compose.yml`. Check that Docker can connect:

```sh
docker info
docker compose version
```

## 2. Create the local settings

Run this once in PowerShell on Windows:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

On macOS or Linux:

```sh
test -f .env || cp .env.example .env
```

The supplied settings and accounts are for a trusted local development machine. Keep the generated `.env` private.

## 3. Launch and sign in

```sh
docker compose up -d --build --wait
```

Open [the dashboard](http://localhost:5173). Docker runs the frontend, API, gateway, worker, database, cache, identity provider, object storage and supporting services. The migration job exits after setting up the database. With detached mode, you can close the terminal and keep the dashboard running.

| Purpose | Username | Password |
| --- | --- | --- |
| View records and follow the investigation | `soban` | `soban123` |
| Start the support agent and approve a fictional refund | `demo-approver` | `demo-change-me` |
| Explore the administration sections shown in the PDF | `demo-admin` | `demo-change-me` |

A newly extracted copy starts with its own data. For the optional sample registry, findings and assurance results, run:

```sh
docker compose run --rm seed
```

## 4. Try the refund case

1. Sign in as **demo-approver**. In **Dashboard → Local support agent**, choose **Run support agent**. The app creates a new fictional $25 order and session.
2. Inspect the three decisions. Looking up the order is allowed. Redirecting the payout is blocked. Refunding the original payment method requires approval. The credited balance is still $0.00.
3. Choose **Approve $25 refund**. The balance becomes $25.00 and a single execution record appears. The local ledger records the credit.
4. Open **Agent session** to inspect the agent identity and **Investigation timeline** to follow the decisions. Sign out and return as **soban** to see the viewer's read-only workflow.

The product report shows an earlier local run. Your new order IDs, dates and totals will differ. Gateway traffic appears when requests use the proxy; the local refund example calls the authorization service directly.

## 5. Stop and restart

From the same folder, stop all project services while retaining saved data:

```sh
docker compose --profile seed stop
```

Restart with `docker compose up -d --wait`. After changing the source, use `docker compose up -d --build --wait`. Keep using the same project folder so Compose continues to identify the same local installation.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Docker engine or named pipe unavailable | Start Docker Desktop, wait for the engine to be ready, then retry `docker info`. |
| Compose reports a missing environment file | Complete step 2 beside `docker-compose.yml`. |
| A port is already allocated | Check `docker ps` for another AgentGuard instance. Stop the conflicting service before retrying. |
| Dashboard or login is unavailable | Run `docker compose ps -a` and `docker compose logs --tail 50 frontend api keycloak migrate`. Check [API health](http://localhost:8000/health/live). |
| No refund or approval appears | Start a run as **demo-approver**. The viewer account can inspect activity. |
| An inventory or chart is empty | Run the optional seed command for sample records, or generate live activity through the support agent. |

## Repository preparation

Read [the publishing checklist](PUBLISHING.md) before sharing any project files.
