from langgraph.graph import StateGraph
from typing import TypedDict
from app.rag.retriever import hybrid_retriever
from app.rag.model import get_llm

class State(TypedDict):
    question: str
    context: str
    answer: str
    
    
def retriver(state: State):
    context = hybrid_retriever(state["question"])
    return {"context": context}

def generate(state: State):
    llm = get_llm()
    
    prompt = f"""
    Answer only from resume.
    
    Context:
    {state['context']}
    
    Question:
    {state['question']}
    
    """
    
    res=llm.invoke(prompt)
    
    return {"answer":res.content}


def build_graph():
    
    graph=StateGraph(State)
    
    graph.add_node("retrieve",retriver)
    graph.add_node("generate",generate)
    
    graph.set_entry_point("retrieve")
    graph.add_edge("retrieve","generate")
    
    return graph.compile()
    