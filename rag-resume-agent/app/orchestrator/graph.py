from langgraph.graph import StateGraph, END
from app.orchestrator.nodes.planner import planner_node
from app.orchestrator.nodes.agent_executor import agent_executor_node
from app.orchestrator.state import OrchestratorState

def _should_continue(state:OrchestratorState)-> str:
   if state["current_step"] <len(state["plan"]):
       return "execute"
   return "done"

def build_graph()-> StateGraph:
    g = StateGraph(OrchestratorState)
    g.add_node("planner",planner_node)
    g.add_node("execute",agent_executor_node)
    g.set_entry_point("planner")
    g.add_edge("planner","execute")
    g.add_conditional_edges("execute",_should_continue,{
        "execute":"execute",
        "done": END
    })
    
    return g.compile()

GRAPH = build_graph()