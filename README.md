# SyncDraw

**Real-time collaborative whiteboard over TCP with server-ordered versioning, snapshot recovery, and document RAG.**

SyncDraw is a desktop collaboration application where a group can work on a shared whiteboard through a central TCP server. It combines ordered drawing synchronization, role-controlled board operations, reconnect-and-resynchronize support, AI board summarization, and a separate document-based Retrieval-Augmented Generation (RAG) assistant.

> **Current state:** Production V1 of the whiteboard server is deployed on AWS. Document RAG and Gemini-powered board summarization are implemented. Board state is currently held in server memory; it is not persisted across server restarts.

## Features

### Collaborative whiteboard
- Multiple desktop clients connect to a central TCP server.
- Shared pen and eraser operations are broadcast to connected clients.
- Live cursors and an online-user list provide collaboration presence.
- Each drawing stroke is grouped with a stroke ID, enabling whole-stroke undo.
- An admin can undo the latest stroke or clear the board for everyone.
- The server validates drawing operations and enforces permissions; clients do not rely only on disabled UI controls.

### Roles and access
- New connections join as viewers.
- A single connected client can hold the admin role at a time.
- Admin access always requires a server-configured shared PIN of at least 16 characters.
- Only the admin can draw, undo, or clear the board.
- Board summarization is available to connected clients and is rate-limited per client.

### Synchronization and recovery
- Board-changing operations receive monotonically increasing version numbers assigned by the server. This is a server-side counter, not a Lamport clock or a version-control system.
- Clients apply only the next expected version.
- If a client detects a version gap, it requests a fresh snapshot.
- Reconnecting clients send their last known version and receive the current board snapshot.
- Temporary presence messages (cursors and online status) are kept separate from versioned board state so they do not consume board versions.

### AI capabilities
- **Board summarization:** The server renders the current whiteboard operations into an image and sends it to Gemini for a concise summary.
- **Document assistant:** A FastAPI RAG service retrieves relevant chunks from an indexed PDF and uses Gemini to produce an answer grounded in the retrieved context. Answers include source document and page references.

The document assistant currently uses document content; it does not yet retrieve the live whiteboard or the full discussion history as session context.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
      A[Desktop Client A\nCustomTkinter]
      B[Desktop Client B\nCustomTkinter]
      R1[Local RAG API\nFastAPI]
    end

    S[Central TCP Server\nPython]
    G[Gemini API]
    D[(Embedded document chunks\nJSONL)]

    A <-->|TCP: framed JSON| S
    B <-->|TCP: framed JSON| S
    S -->|Board image + prompt| G
    R1 -->|Load chunks| D
    R1 -->|Retrieve context + generate| G
    A -->|HTTP localhost:8000| R1
    B -->|HTTP localhost:8000| R1
```

The whiteboard server and the RAG API are separate processes:

- The **TCP server** coordinates shared board state and serves board-summary requests.
- Each desktop client calls the **RAG API at `http://127.0.0.1:8000`** for document questions. Run the RAG API on the same machine as the client that uses it.
- Both AI features require a Gemini API key in the project-root `.env`.

## Networking design

### TCP message framing

TCP provides a byte stream, not application message boundaries. SyncDraw implements its own framing in `common/protocol.py`:

1. Serialize a message as compact JSON and encode it as UTF-8.
2. Prefix the payload with a four-byte unsigned, network-byte-order length.
3. Send the header and payload together.
4. On receive, read the exact four-byte header, validate the length, then read exactly that many payload bytes before decoding JSON.

The current maximum payload size is **1,000,000 bytes**.

### Ordered board state

The server protects shared board state with a lock. Each accepted `DRAW`, `UNDO`, or `CLEAR` operation updates the state and receives the next version number. Versioned updates are broadcast in that order.

Cursor and presence messages are intentionally unversioned and best-effort. Cursor updates are rate-limited and may be dropped when a client socket is busy; board operations are not treated as droppable presence data.

### Reconnection

The client retries a lost connection every two seconds. On reconnect it sends a `HELLO` message containing its last known board version. The server replies with a `SNAPSHOT` containing the current version and drawing operations. During a live connection, a version gap also triggers a `SYNC_REQUEST`.

### State persistence limitation

The current server stores `drawing_state` and the version counter in memory. A server restart therefore loses the current board. Durable session storage and chunked large-snapshot transfer are not implemented in this version. The framing layer also rejects messages larger than 1 MB.

## Document RAG pipeline

The document assistant is implemented in the `rag/` package.

1. **Extract:** PyMuPDF extracts text page by page and records the source filename and page number.
2. **Chunk:** Text is split into 1,000-character chunks with 150-character overlap.
3. **Embed:** `sentence-transformers/all-MiniLM-L6-v2` generates local 384-dimensional embeddings.
4. **Retrieve:** The query is embedded with the same model. Cosine similarity ranks the stored chunks and the top 3 are selected.
5. **Generate:** Gemini receives the question and retrieved passages. The prompt asks it to answer from the supplied context, acknowledge missing information, and cite page numbers.

The current implementation stores extracted pages, chunks, and embeddings as JSON Lines files rather than using a dedicated vector database.

### RAG API

The API is defined in `rag/api.py`.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Reports API health and whether the configured embedded-document file exists. |
| `POST` | `/ask` | Retrieves document chunks and generates an answer with source/page metadata. |

Example request:

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the primary functions of the network layer?"}'
```

Example response shape:

```json
{
  "question": "What are the primary functions of the network layer?",
  "answer": "…",
  "sources": [
    {
      "document": "CNUnit03.pdf",
      "page": 4
    }
  ]
}
```

## Tech stack

| Area | Technologies |
|---|---|
| Desktop UI | Python, Tkinter, CustomTkinter |
| Collaboration transport | TCP sockets |
| Application protocol | Length-prefixed JSON |
| Concurrency | Python threading, thread-safe queues, locks |
| PDF processing | PyMuPDF |
| Embeddings | Sentence Transformers, all-MiniLM-L6-v2 |
| Retrieval | Cosine similarity, PyTorch |
| API | FastAPI, Pydantic |
| Generative AI | Google Gemini via the `google-genai` SDK |
| Deployment | AWS EC2 |

## Repository structure

```text
SyncDraw/
├── client/
│   ├── main.py          # TCP client, reconnect logic, message processing
│   ├── ui.py            # CustomTkinter whiteboard and chat interface
│   └── theme.py         # UI theme and styling
├── common/
│   └── protocol.py      # Length-prefixed JSON framing over TCP
├── data/
│   ├── cn_unit_03_extracted.jsonl
│   ├── cn_unit_03_chunks.jsonl
│   └── cn_unit_03_embedded.jsonl
├── rag/
│   ├── api.py            # FastAPI endpoints
│   ├── extract.py        # Page-wise PDF extraction
│   ├── chunk.py          # Overlapping text chunking
│   ├── embed.py          # Local embedding generation
│   ├── retrieve.py       # Similarity-based retrieval
│   └── generate.py       # Gemini answer generation
├── server/
│   ├── main.py           # TCP server and authoritative board state
│   └── summarizer.py     # Board rendering and Gemini summarization
├── tests/
│   ├── test_client.py
│   ├── test_eraser.py
│   ├── test_presence_undo.py
│   ├── test_protocol.py
│   └── test_roles.py
├── docs/
│   ├── development-notes/
│   └── network-captures/
├── .env.example
├── .env.server.example
└── requirements.txt
```

## Getting started

### Prerequisites

- Python 3.10 or later.
- Tk support installed for your Python distribution (on some Linux distributions this is a separate system package, such as `python3-tk`).
- A Gemini API key for board summarization and document answer generation.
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

Install the pinned project dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Configure the server

On the server machine, copy the server-only template:

```bash
cp .env.server.example .env
```

Generate a fresh admin secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the generated value in the server `.env` as `ADMIN_PIN`, replacing the placeholder. Never deploy with the example placeholder. The server will fail to start if the secret is missing or shorter than 16 characters. Keep this server-side file private.

### 3. Configure each desktop client

On every client machine, copy the client template:

```bash
cp .env.example .env
```

Set `SYNCDRAW_SERVER_HOST` to `127.0.0.1` when the server is local, or to the reachable server DNS name/IP for remote clients. Set `SYNCDRAW_SERVER_PORT` if needed. The RAG endpoint is configurable through `SYNCDRAW_RAG_API_URL` and defaults to `http://127.0.0.1:8000`. The client file contains no admin secret.

### 4. Configure server and AI settings

Copy the example environment file:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Set your Gemini key in `.env`:

```dotenv
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.8-flash
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
ADMIN_PIN=choose_a_shared_pin
```

- `GEMINI_API_KEY` is required for AI summarization and RAG generation.
- `ADMIN_PIN` is optional. When it is empty, a client can request admin access without a PIN. When set, the same PIN is required to become admin.
- Keep `.env` private. Never commit API keys or real PINs.

### 5. Configure the TCP server address

The client reads its target from `SYNCDRAW_SERVER_HOST` and `SYNCDRAW_SERVER_PORT` in its local `.env`. No deployment-specific server address is embedded in source code.

The server listens on TCP port `8765` on all interfaces. Allow that port through the server's host firewall and cloud security group only for the client networks that need access.

### 6. Start the TCP server

From the repository root, in the configured virtual environment:

```bash
python -m server.main
```

The server listens on `0.0.0.0:8765`.

### 7. Prepare the document index

The repository includes `data/CNUnit03.pdf` and an embedded JSONL index at `data/cn_unit_03_embedded.jsonl`. If you want to rebuild the index from the included PDF, run these commands from the repository root:

```bash
python -m rag.extract data/CNUnit03.pdf data/cn_unit_03_extracted.jsonl
python -m rag.chunk data/cn_unit_03_extracted.jsonl data/cn_unit_03_chunks.jsonl
python -m rag.embed data/cn_unit_03_chunks.jsonl data/cn_unit_03_embedded.jsonl
```

The embedding step downloads/loads the Sentence Transformers model and can take time, especially on CPU. The API currently reads the fixed path `data/cn_unit_03_embedded.jsonl`; write your generated index to that path or update `EMBEDDED_DATA_PATH` in `rag/api.py`.

### 8. Start the RAG API

Run this on the same computer as the desktop client that will use document chat:

```bash
uvicorn rag.api:app --host 127.0.0.1 --port 8000
```

Check the service:

```bash
curl http://127.0.0.1:8000/health
```

The desktop client currently calls the RAG service at `http://127.0.0.1:8000`. If the API is not running locally, the whiteboard can still be used, but document chat will not be available from that client.

### 9. Launch a desktop client

On each client machine, activate the virtual environment, ensure `SYNCDRAW_SERVER_HOST` in the client `.env` points to the TCP server, and run:

```bash
python -m client.main
```

Enter a display name when prompted. Each new connection starts as a viewer. Use **Become Admin** to request the drawing role; enter the shared PIN if the server has one configured.

## Running tests

From the repository root with the project dependencies installed:

```bash
python -m unittest discover -s tests -v
```

The test suite includes protocol framing, client behavior, eraser handling, presence/undo behavior, and role enforcement.

## Deployment notes

The current whiteboard server V1 has been deployed on AWS EC2. For a deployment of your own:

- Run the TCP server as a managed service (for example, with systemd on Linux).
- Restrict inbound TCP port `8765` to trusted client networks.
- Keep `.env` on the server with appropriately restricted file permissions.
- Run the RAG API on each client machine that needs document chat, or modify the client/API configuration deliberately if you choose a centralized RAG service.
- Monitor server logs and resource usage, particularly when requesting AI summaries.

### Security considerations

The current whiteboard transport is plain TCP; TLS is not implemented. Restrict inbound access to trusted networks (or use a VPN) and do not send sensitive information over untrusted networks. The mandatory shared admin PIN is a role gate, not a full user identity or account system. Set it to a unique random secret on the deployed EC2 server.

## Current limitations

- Board state and version numbers are stored in server memory and are lost when the server process restarts.
- Large-snapshot chunking is not implemented; protocol messages are limited to 1 MB.
- The RAG pipeline indexes document text and does not currently retrieve live whiteboard context or complete session history.
- The RAG index is stored in JSONL files rather than a dedicated vector database.
- Server and RAG endpoints are configurable through client environment variables; the RAG API defaults to localhost.
- The TCP protocol does not currently provide TLS encryption.

## Roadmap

Ideas for future development (not part of the current implemented feature set):

- Persistent board and session storage.
- Chunked snapshot transfer and more robust large-board recovery.
- Session-aware retrieval that combines course documents with whiteboard/session context.
- Audio transcription and session transcript retrieval.
- Multilingual assistance.
- Teacher-facing analytics for recurring questions and topics.
- Structured AI-generated diagrams and visual explanations.

## Contributing

Contributions and issue reports are welcome. For substantial changes, open an issue first to discuss the proposed design.

## License

No license is currently specified in this repository. Until one is added, do not assume the project is available for reuse, redistribution, or modification under an open-source license.
