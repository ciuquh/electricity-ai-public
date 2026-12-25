import os
from langchain_community.document_loaders import PyPDFLoader, Docx2txtLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from config.config import RAG_DOC_DIR, RAG_DB_DIR, RAG_MODEL_NAME

def load_documents():
    docs = []
    for filename in os.listdir(RAG_DOC_DIR):
        path = os.path.join(RAG_DOC_DIR, filename)
        if filename.endswith(".pdf"):
            loader = PyPDFLoader(path)
        elif filename.endswith(".docx"):
            loader = Docx2txtLoader(path)
        else:
            continue
        docs.extend(loader.load())
        print(f"loaded: {filename}")
    return docs

def build_knowledge_base():
    docs = load_documents()
    if not docs:
        print(f"No documents found in {RAG_DOC_DIR}")
        return

    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
    chunks = splitter.split_documents(docs)

    embeddings = HuggingFaceEmbeddings(model_name=RAG_MODEL_NAME)

    db = Chroma.from_documents(chunks, embeddings, persist_directory=RAG_DB_DIR)
    db.persist()
    print(f"Knowledge base built. Total chunks: {len(chunks)}")

if __name__ == "__main__":
    build_knowledge_base()
