import os
import certifi
from pymongo import MongoClient
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv

load_dotenv()

# Initialize core services to be shared
MONGO_URI = os.getenv("MONGO_URI")
client = MongoClient(MONGO_URI, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=3000)
db = client['leadsPilotAI']

#collections
conversations_collection = db['conversations']
clients_collection = db['clients']
leads_collection = db['leads']
faqs_collection = db['faqs']
admin_users_collection = db['admin_users']


# Chat model — override via OPENAI_CHAT_MODEL (e.g. "gpt-6.1-terra" for higher quality).
# Embeddings stay on OpenAI's default (text-embedding-ada-002) since the FAISS
# vectorstores were built with it — do NOT change the embedding model without re-embedding.
#
# gpt-4o-mini, gpt-4o and gpt-4.1 are switched off by OpenAI on 2027-01-14; gpt-6-luna is
# the replacement OpenAI recommends (https://developers.openai.com/api/docs/deprecations).
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL") or "gpt-6-luna"


def chat_model_options(model: str) -> dict:
    """Settings a chat model accepts.

    Newer OpenAI models think before answering by default and reject `temperature`
    unless that is turned off. The gpt-4 family doesn't know the setting at all.
    """
    if model.startswith("gpt-4"):
        return {"temperature": 0.3}
    effort = os.getenv("OPENAI_REASONING_EFFORT") or "none"
    if effort == "none":
        return {"temperature": 0.3, "reasoning_effort": "none"}
    # temperature=1 is the API default, so this is the same as not setting it.
    return {"temperature": 1, "reasoning_effort": effort}


llm = ChatOpenAI(model=CHAT_MODEL, request_timeout=30, **chat_model_options(CHAT_MODEL))

# In-memory caches. Safe to lose: visitor sessions live in MongoDB (session_store.py).
_vectorstore_cache = {}
_config_cache = {}
