from fastapi import FastAPI
from pydantic import BaseModel
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from config.config import RAG_DB_DIR, RAG_MODEL_NAME

app = FastAPI()

embeddings = HuggingFaceEmbeddings(model_name=RAG_MODEL_NAME)
db = Chroma(persist_directory=RAG_DB_DIR, embedding_function=embeddings)

class QueryRequest(BaseModel):
    question: str

@app.post("/search")
def search(data: QueryRequest):
    results = db.similarity_search(data.question, k=3)
    context = "\n".join([r.page_content for r in results])
    return {"context": context}