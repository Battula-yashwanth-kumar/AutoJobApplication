from langchain_google_vertexai import VertexAIEmbeddings

def get_embeddings():
    return VertexAIEmbeddings(
        model_name="text-embedding-004",
        project="rag-resume-agent",
        location="us-central1"
    )