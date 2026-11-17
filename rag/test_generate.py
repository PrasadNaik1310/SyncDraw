
import traceback

from rag.retrieve import retrieve
from rag.generate import generate_answer

question = "What are the primary functions of the network layer?"

embedded_path = "data/cn_unit_03_embedded.jsonl"

try:
    chunks = retrieve(question, embedded_path)

    print("\nRetrieved context:")
    for chunk in chunks:
        print(
            f"\nPage: {chunk['page']} | "
            f"Similarity: {chunk['similarity']:.4f}"
        )
        print(chunk["text"][:300])

    answer = generate_answer(question, chunks)

    print("\n" + "=" * 60)
    print("QUESTION:", question)
    print("=" * 60)
    print("\nANSWER:\n", answer)

except Exception:
    traceback.print_exc()

