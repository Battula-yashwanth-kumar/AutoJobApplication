from dotenv import load_dotenv
load_dotenv()

from langchain_google_vertexai import ChatVertexAI

def get_llm():
    return ChatVertexAI(model="gemini-2.5-flash-lite", temperature=0)
