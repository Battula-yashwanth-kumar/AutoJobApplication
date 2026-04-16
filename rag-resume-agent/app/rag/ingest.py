from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from app.rag.embeddings import get_embeddings
from app.rag.bq_store import insert_embeddings,delete_all_embeddings
import os
import shutil

FAISS_PATH = "data/faiss_index"

def ingest_documents(docs):
    splitter = RecursiveCharacterTextSplitter(chunk_size=500,chunk_overlap=100)
    chunks = splitter.split_documents(docs)
    embeddings = get_embeddings()
    
    # FAISS for local storage of vectors 
    
    db = FAISS.from_documents(chunks,embeddings)
    db.save_local(FAISS_PATH)
    
    
    # save to bigQuery
    
    insert_embeddings(chunks,embeddings)
    
    return db


def delete_resume():
    """Delete resume from FAISS (disk) and BigQuery."""
    errors=[]
    if os.path.exists(FAISS_PATH):
        shutil.rmtree(FAISS_PATH)

    else:
        errors.append("FAISS index not found on disk")
    
    bq_result = delete_all_embeddings()
    if bq_result.get("status") != "success":
        errors.append(bq_result.get("message","BQ delete failed"))
    if errors:
        return {"status": "partial", "message": " | ".join(errors)}
    return {"status": "success", "message": "Resume deleted from FAISS and BigQuery."}
    
    
    
    