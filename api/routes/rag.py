from functools import lru_cache

from fastapi import APIRouter
from pydantic import BaseModel
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from config.config import RAG_DB_DIR, RAG_MODEL_NAME

router = APIRouter()

@lru_cache(maxsize=1)
def get_vector_store():
    embeddings = HuggingFaceEmbeddings(model_name=RAG_MODEL_NAME)
    return Chroma(persist_directory=RAG_DB_DIR, embedding_function=embeddings)

class QueryRequest(BaseModel):
    question: str

@router.post("/search")
def search(data: QueryRequest):
    results = get_vector_store().similarity_search(data.question, k=3)
    context = "\n".join([r.page_content for r in results])
    sources = list(set([r.metadata.get("source", "unknown") for r in results]))
    return {
        "context": context,
        "sources": sources
    }
