
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from rag.retrieve import retrieve
from rag.generate import generate_answer


PROJECT_ROOT = Path(__file__).resolve().parent.parent

EMBEDDED_DATA_PATH = (
    PROJECT_ROOT / "data" / "cn_unit_03_embedded.jsonl"
)

app = FastAPI(
    title="SyncDraw RAG API",
    description="Document-based question answering for SyncDraw",
    version="1.0.0",
)


class AskRequest(BaseModel):
    question: str = Field(
        min_length=1,
        max_length=2000,
        description="Student's question",
    )


class Source(BaseModel):
    document: str
    page: int


class AskResponse(BaseModel):
    question: str
    answer: str
    sources: list[Source]


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "SyncDraw RAG API",
        "document_loaded": EMBEDDED_DATA_PATH.is_file(),
    }


@app.post("/ask", response_model=AskResponse)
def ask_question(request: AskRequest):
    question = request.question.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty.",
        )

    if not EMBEDDED_DATA_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="No embedded document is available.",
        )

    try:
        # Retrieve relevant document chunks
        chunks = retrieve(
            question,
            EMBEDDED_DATA_PATH,
        )

        # Generate an answer using Gemini
        answer = generate_answer(
            question,
            chunks,
        )

        # Collect unique source document/page combinations
        unique_sources = {
            (chunk["source"], chunk["page"])
            for chunk in chunks
        }

        sources = [
            Source(document=document, page=page)
            for document, page in sorted(unique_sources)
        ]

        return AskResponse(
            question=question,
            answer=answer,
            sources=sources,
        )

    except Exception:
        import logging
        logging.exception("RAG question answering failed")

        raise HTTPException(
            status_code=500,
            detail="Unable to process the question.",
        )
