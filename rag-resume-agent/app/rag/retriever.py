from langchain_community.vectorstores import FAISS
from app.rag.embeddings import get_embeddings
from app.rag.bq_store import search_similar

def hybrid_retriever(query):
    embeddings = get_embeddings()
    
    # FAISS search in local
    
    db = FAISS.load_local(
        "data/faiss_index",
        embeddings,
        allow_dangerous_deserialization = True
    )
    
    faiss_docs = db.similarity_search(query,k=2)
    
    #BigQuery
    
    bq_docs = search_similar(query,embeddings,2)
    
    context =[]
    context.extend([doc.page_content for doc in faiss_docs])
    context.extend(bq_docs)
    
    return "\n".join(context)