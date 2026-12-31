"""The bot's saved website text must match the text file it was built from."""
import pickle

import harness as h


def test_leadspilotai_saved_text_matches_its_source():
    store = h.BACKEND / "vectorstores" / "leadspilotai_vectorstore" / "index.pkl"
    docstore, _ = pickle.loads(store.read_bytes())
    source = (h.BACKEND / "clients" / "site_text" / "leadspilotai.txt").read_text(encoding="utf-8")
    saved = {d.page_content for d in docstore._dict.values()}
    assert saved == {p.strip() for p in source.split("\n\n") if p.strip()}, \
        "Run: cd backend && python embed_site_text.py leadspilotai"
