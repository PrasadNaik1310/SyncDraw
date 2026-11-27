# SyncDraw

**Real-time collaborative whiteboard over TCP with server-ordered versioning, snapshot recovery, and document RAG.**

SyncDraw is a desktop collaboration application where multiple clients work on a shared whiteboard through a central TCP server. It combines server-ordered drawing operations, role-controlled board access, snapshot-based resynchronization, Gemini-powered board summarization, and a separate document-based Retrieval-Augmented Generation (RAG) assistant.

> **Current state:** Production V1 of the whiteboard server is deployed on AWS. Document RAG and Gemini-powered board summarization are implemented. Board state is held in server memory and is not persisted across server restarts.

## Features

### Collaborative whiteboard
- Multiple desktop clients connect to a central TCP server.
- Shared pen and eraser operations are broadcast to connected clients.
- Live cursors and an online-user list provide collaboration presence.
- Stroke IDs group drawing segments so the most recent stroke can be undone as a unit.
- An admin can undo the latest stroke or clear the board for everyone.
- Drawing operations are validated and authorized by the server.

### Roles and access
- New connections join as viewers.
- Only one connected client can hold the admin role at a time.
- **Admin access always requires a server-configured shared PIN of at least 16 characters.**
- Only the admin can draw, undo, or clear the board.
- Board summarization is available to connected clients and is rate-limited per client.

### Synchronization and recovery
- The server assigns monotonically increasing version numbers to accepted `DRAW`, `UNDO`, and `CLEAR` operations.
- Clients apply only the next expected version.
- If a client detects a version gap, it requests a fresh snapshot.
- On reconnect, a client sends its last known version and receives the current board snapshot.
- Cursor and presence messages are unversioned, best-effort updates and are kept separate from board state.

### AI capabilities
- **Board summarization:** The server renders the current whiteboard operations into an image and sends it to Gemini for a concise summary.
- **Document assistant:** A FastAPI RAG service retrieves relevant chunks from an indexed PDF and uses Gemini to generate an answer grounded in retrieved context. Answers include document and page references.

The document assistant currently retrieves document content only. It does not yet retrieve live whiteboard state or the full discussion history as session context.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
      A[Desktop Client A\nCustomTkinter]
      B[Desktop Client B\nCustomTkinter]
      R[Local RAG API\nFastAPI]
    end
    S[Central TCP Server\nPython]
    G[Gemini API]
    D[(Embedded document chunks\nJSONL)]
    A <-->|TCP: framed JSON| S
    B <-->|TCP: framed JSON| S
    S -->|Board image + prompt| G
    A -->|HTTP localhost:8000| R
    B -->|HTTP localhost:8000| R
    R -->|Retrieve context + generate| G
    R -->|Load chunks| D
```

The TCP server and RAG API are separate processes:
- The **TCP server** coordinates shared board state and serves board-summary requests.
- The **RAG API** runs locally beside each desktop client that uses document chat by default. Configure its URL with `SYNCDRAW_RAG_API_URL` if you use a different address.
- The server and RAG process each need a Gemini API key for the AI feature they provide.

## Networking design

### TCP message framing

TCP provides a byte stream, not application message boundaries. SyncDraw implements framing in `common/protocol.py`:

1. Serialize each message as compact JSON encoded as UTF-8.
2. Prefix the payload with a four-byte unsigned, network-byte-order length.
3. Read the header and payload exactly before decoding the JSON message.

The current maximum message size is **1,000,000 bytes**.

### Server-ordered board state

The server protects shared board state with a lock. Each accepted drawing, undo, or clear operation updates the state and receives the next monotonically increasing version. The server broadcasts these updates in version order.

This is a **server-assigned version counter**, not a Lamport clock, distributed logical clock, or version-control system.

Cursor and presence messages are intentionally unversioned and best-effort. Cursor updates are rate-limited and may be dropped when a client socket is busy; board-state updates use the ordered versioning path.

### Reconnection and snapshots

- The client retries a lost connection every two seconds.
- On reconnect it sends a `HELLO` message with its last known board version.
- The server responds with a `SNAPSHOT` containing the current version and drawing operations.
- During an active connection, a version gap triggers a `SYNC_REQUEST`.

### State persistence limitation

The current server stores `drawing_state` and the version counter in memory. A server restart loses the current board. Durable session storage and chunked large-snapshot transfer are not implemented. The framing layer rejects messages larger than 1 MB.

## Document RAG pipeline

The document assistant is implemented in `rag/`:

1. **Extract:** PyMuPDF extracts text page by page and records source filename and page number.
2. **Chunk:** Text is split into 1,000-character chunks with 150-character overlap.
3. **Embed:** `sentence-transformers/all-MiniLM-L6-v2` generates local 384-dimensional embeddings.
4. **Retrieve:** The query is embedded with the same model. Cosine similarity ranks stored chunks and the top 3 are selected.
5. **Generate:** Gemini receives the question and retrieved passages. The prompt instructs it to answer from the supplied context, acknowledge missing information, and cite page numbers.

Extracted pages, chunks, and embeddings are stored as JSON Lines files in `data/`; no dedicated vector database is used in this version.

### RAG API

Defined in `rag/api.py`:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | API health and embedded-document availability |
| `POST` | `/ask` | Retrieve chunks and generate an answer with source/page metadata |

Example:

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the primary functions of the network layer?"}'
```

## Tech stack

| Area | Technologies |
|---|---|
| Desktop UI | Python, Tkinter, CustomTkinter |
| Collaboration transport | TCP sockets |
| Application protocol | Length-prefixed JSON |
| Concurrency | Python threading, queues, locks |
| PDF processing | PyMuPDF |
| Embeddings | Sentence Transformers, all-MiniLM-L6-v2 |
| Retrieval | Cosine similarity, PyTorch |
| API | FastAPI, Pydantic |
| Generative AI | Google Gemini via `google-genai` |
| Deployment | AWS EC2 |

## Repository structure

```text
SyncDraw/
├── client/
│   ├── main.py
│   ├── ui.py
│   └── theme.py
├── common/
│   └── protocol.py
├── data/
│   ├── CNUnit03.pdf
│   ├── cn_unit_03_extracted.jsonl
│   ├── cn_unit_03_chunks.jsonl
│   └── cn_unit_03_embedded.jsonl
├── docs/
│   ├── development-notes/
│   │   └── SyncDraw_Changes_Summary.docx
│   └── network-captures/
│       ├── README.md
│       ├── SyncDraw_EC2_TrafficCapture.pcapng
│       └── SyncDraw_EC2_TrafficCapture_ACKRTT.pcapng
├── rag/
├── server/
├── tests/
├── .env.example
├── .env.server.example
└── requirements.txt
```

## Getting started

### Prerequisites
- Python 3.10 or later.
- Tk support installed for your Python distribution (on some Linux distributions this is a separate system package, such as `python3-tk`).
- A Gemini API key for AI features.
- Network connectivity between desktop clients and the machine running the TCP server.

### 1. Clone and install dependencies

```bash
git clone https://github.com/PrasadNaik1310/SyncDraw.git
cd SyncDraw
python -m venv .venv
```

Activate the environment:

**Linux / macOS**
```bash
source .venv/bin/activate
```

**Windows PowerShell**
```powershell
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Configure the TCP server

On the **server machine**, create its private `.env` from the server template:

```bash
cp .env.server.example .env
```

Generate a fresh admin secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the generated value in the server's `.env` as `ADMIN_PIN`, replacing the example placeholder. Never deploy with the example placeholder. The server refuses to start if the secret is missing or shorter than 16 characters. Keep this file private and share the secret only with people who should be able to request the admin role.

For EC2, keep `SYNCDRAW_BIND_HOST=0.0.0.0` and restrict inbound TCP port `8765` in the EC2 security group and host firewall to intended client IPs or a trusted network.

### 3. Configure each desktop client

On every **client machine**, create its local `.env`:

```bash
cp .env.example .env
```

Set:
- `SYNCDRAW_SERVER_HOST`: `127.0.0.1` if the server runs on the same computer; otherwise, the server's reachable DNS name or IP.
- `SYNCDRAW_SERVER_PORT`: normally `8765`.
- `SYNCDRAW_RAG_API_URL`: normally `http://127.0.0.1:8000` when the RAG API runs on that client.
- `GEMINI_API_KEY`: required by the local RAG API.

The server address is no longer embedded in source code. The server's `ADMIN_PIN` belongs only in the server-side `.env`; clients enter it through the admin prompt when requesting the role.

### 4. Start the TCP server

On the server machine, from the repository root:

```bash
python -m server.main
```

By default it listens on `0.0.0.0:8765`. Set `SYNCDRAW_BIND_HOST` or `SYNCDRAW_SERVER_PORT` in the server environment to change that.

### 5. Prepare the document index

The repository includes `data/CNUnit03.pdf` and an embedded index at `data/cn_unit_03_embedded.jsonl`. Rebuild the index from the included PDF with:

```bash
python -m rag.extract data/CNUnit03.pdf data/cn_unit_03_extracted.jsonl
python -m rag.chunk data/cn_unit_03_extracted.jsonl data/cn_unit_03_chunks.jsonl
python -m rag.embed data/cn_unit_03_chunks.jsonl data/cn_unit_03_embedded.jsonl
```

The embedding step loads the Sentence Transformers model and can take time, especially on CPU.

### 6. Start the RAG API

On each client machine that needs document chat:

```bash
uvicorn rag.api:app --host 127.0.0.1 --port 8000
```

Check it:

```bash
curl http://127.0.0.1:8000/health
```

### 7. Launch a desktop client

With the client `.env` configured and the server reachable:

```bash
python -m client.main
```

Each connection starts as a viewer. Use **Become Admin** and enter the server's shared PIN to request the admin role.

## Running tests

Stop any server already using port 8765, then run:

```bash
python -m unittest discover -s tests -v
```

The role and synchronization tests start a local test server using a test-only PIN. They do not use your production PIN.

## Deployment and security notes

- Production V1 of the whiteboard server has been deployed on AWS EC2.
- The repository's TCP protocol is plain TCP; TLS is not implemented. Restrict inbound access to trusted networks (or use a VPN) and do not send sensitive information over untrusted networks.
- Keep server and client `.env` files private and set restrictive permissions on the server file.
- The mandatory shared admin PIN is a role gate, not a full user identity or account system.
- The RAG API runs locally beside each desktop client by default; configure it deliberately if you change that architecture.
- Packet captures under `docs/network-captures/` are diagnostic artifacts, not formal benchmarks. Review them for IP addresses and other metadata before sharing.

## Current limitations

- Board state and version numbers are held in server memory and are lost when the server process restarts.
- Large-snapshot chunking is not implemented; protocol messages are limited to 1 MB.
- RAG retrieves document text only, not live whiteboard context or full session history.
- The RAG index uses JSONL files rather than a dedicated vector database.
- The TCP protocol does not currently provide TLS encryption.

## Roadmap

Planned work, not implemented in the current version:
- Persistent board and session storage.
- Chunked snapshot transfer and improved large-board recovery.
- Session-aware retrieval combining course documents with whiteboard/session context.
- Audio transcription and session transcript retrieval.
- Multilingual assistance.
- Teacher-facing analytics for recurring questions and topics.
- Structured AI-generated diagrams and visual explanations.

## Contributing

Contributions and issue reports are welcome. For substantial changes, open an issue first to discuss the proposed design.

## License

No license is currently specified in this repository. Until one is added, do not assume the project is available for reuse, redistribution, or modification under an open-source license.
