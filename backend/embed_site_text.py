"""Rebuild a client's saved website text from clients/site_text/<slug>.txt.

    cd backend && python embed_site_text.py leadspilotai

Update the text file whenever the client's website or prices change. Each
paragraph is stored on its own, so a price always stays with its plan's name.
"""
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_openai import OpenAIEmbeddings

HERE = Path(__file__).resolve().parent


def read_paragraphs(slug: str) -> list[str]:
    text = (HERE / "clients" / "site_text" / f"{slug}.txt").read_text(encoding="utf-8")
    return [p.strip() for p in text.split("\n\n") if p.strip()]


if __name__ == "__main__":
    load_dotenv()
    slug = sys.argv[1]
    paragraphs = read_paragraphs(slug)
    out = HERE / "vectorstores" / f"{slug}_vectorstore"
    FAISS.from_texts(paragraphs, OpenAIEmbeddings()).save_local(str(out))
    print(f"Saved {len(paragraphs)} paragraphs to {out}")
