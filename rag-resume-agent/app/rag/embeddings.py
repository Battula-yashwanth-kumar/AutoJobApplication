import os
from dotenv import load_dotenv
load_dotenv()

from langchain_google_vertexai import VertexAIEmbeddings

def get_embeddings():
    return VertexAIEmbeddings(
        model_name="text-embedding-004",
        project=os.getenv("GOOGLE_CLOUD_PROJECT", "rag-resume-agent"),
        location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
    )
