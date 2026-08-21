import os
import certifi
from dotenv import load_dotenv

load_dotenv()
from typing import TypedDict, Annotated
import operator
import uuid

import psycopg
from psycopg.rows import dict_row

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.postgres import PostgresSaver
from langchain_core.messages import AnyMessage, AIMessage, HumanMessage, SystemMessage

from langchain_groq import ChatGroq
from tools.Tavily_tool import tavily_search
from tools.Flight_tool import search_flights

from langchain_ollama import ChatOllama


os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

def get_database_url():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise ValueError(
        "Database URL is missing please add the postgres database url from render cloud"
        )
    if "sslmode=" not in database_url:
        separator = "&" if "?" in database_url else "?"
        database_url = f"{database_url}{separator}sslmode=require"
    return database_url


# GROQ_API_KEY = os.getenv("GROQ_API_KEY")
# # if not GROQ_API_KEY:
# #     raise ValueError ("GROQ_API_KEY is missing. Please add it.")



# =========================
# LLM
# =========================

# llm = ChatGroq(
#     model="meta-llama/llama-prompt-guard-2-22m",
#     api_key=GROQ_API_KEY
# )

OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY")
llm = ChatOllama(
    model="gpt-oss:120b",
    base_url="https://ollama.com",
    api_key= OLLAMA_API_KEY
)


# ==========================
# State
# ==========================

class TravelState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query : str
    flight_result : str
    hotel_result : str
    itenery_results : str
    llm_calls : int


# ==========================
# Flight Agent
# ==========================

def flight_agent(state: TravelState):
    query = state["user_query"]
    flight_data = search_flights(query)

    return {
        "flight_result" : flight_data,
        "messages": [
            AIMessage(content= "flights data fetched")
        ],
        "llm_calls" : state.get("llm_calls",0) +1
    }


# ==========================
# Hotel Agent
# ==========================

def hotel_agent(state: TravelState):
    query = state["user_query"]
    hotel_data = tavily_search(query)

    return {
        "hotel_result" : hotel_data,
        "messages" : [
            AIMessage(content= "Hotel details fetched")
        ],
        "llm_calls" : state.get("llm_calls", 0)+1 
    }

def itenery_agent(state: TravelState):
    prompt = f"""
create a complete travel itenery.

User Query : {state["user_query"]}
FLight Details : {state["flight_result"]}
Hotel Details : {state["hotel_result"]}

Make the itenery practical budget friendly  and easy to follow
"""
    response = llm.invoke([
        SystemMessage(content=" You are an expert AI travel Planner"),
        HumanMessage(content= prompt)
    ])

    return {
        "itenery_results" : response.content,
        "messages" : [response],
        "llm_calls" : state.get("llm_calls", 0) +1
    }

# ==================================
# Final Agent
# ==================================

def final_agent(state: TravelState):
    prompt = f"""
You are a professional travel assistant. 
Generate a **comprehensive, well-structured travel plan** based on the following inputs. 
The response should be clear, detailed, and organized into sections (e.g., Overview, Flights, Hotels, Itinerary, Recommendations).

### User Query
{state['user_query']}

### Flight Details
{state['flight_result']}

### Hotel Details
{state['hotel_result']}

### Itinerary Details
{state['itenery_results']}

Format the final answer beautifully using these sections:

1. Trip Summary
2. Flight Information
3. Hotel Suggestions
4. Day-by-Day Itinerary
5. Estimated Budget
6. Final Recommendations

### Instructions
- Always tailor the response strictly to the **user’s request**.
- If the user asks for **specific information only** (e.g., all flight details for a particular day, hotel options, or weather), provide **only that information** without generating an itinerary or recommendations.
- Generate a **full travel plan** (Overview, Flights, Hotels, Itinerary, Recommendations) **only when the user explicitly requests a trip plan**.
- Keep formatting **consistent and premium**:
-Use clear section headings (same font size/style).
-Present details in bullet points or numbered lists.
-Avoid random bold/italic highlights or oversized fonts.
-Maintain a clean, minimal aesthetic.
-Ensure summaries are cohesive, polished, and professional in tone.
-Do not add extra suggestions or recommendations unless the user’s query indicates they want a complete plan.

"""
    response = llm.invoke([
        SystemMessage(content="You are a professional travel assistant. "),
        HumanMessage(content= prompt)
    ])
    return {
        "messages": [response],
        "llm_calls" : state.get("llm_calls", 0) + 1
    }


# ===================================
# Graph Build
# ===================================


graph = StateGraph(TravelState)

graph.add_node("flight_agent", flight_agent)
graph.add_node("hotel_agent", hotel_agent)
graph.add_node("itenery_agent", itenery_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START,"flight_agent")
graph.add_edge("flight_agent", "hotel_agent")
graph.add_edge("hotel_agent", "itenery_agent")
graph.add_edge("itenery_agent", "final_agent")
graph.add_edge("final_agent", END)


result = graph.compile()


# ===================================
# Postgres connection 
# ===================================

DATABASE_URL = get_database_url()


conn = psycopg.connect(
    DATABASE_URL,
    autocommit= True,
    row_factory= dict_row
)
checkpointer = PostgresSaver(conn = conn)
checkpointer.setup()

travel_graph = graph.compile(checkpointer=checkpointer)


# =========================
# Function for FastAPI
# =========================

def run_travel_agent(user_input: str,  thread_id: str | None = None):
    if not thread_id:
        thread_id = f"user_{uuid.uuid4().hex}"
    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }

    result = travel_graph.invoke(
        {
            "messages": [
                HumanMessage(content=user_input)
            ],
            "user_query": user_input,
            "flight_result": "",
            "hotel_result": "",
            "itenery_results": "",
            "llm_calls": 0
        },
        config=config
    )

    final_answer = result["messages"][-1].content

    return {
        "thread_id": thread_id,
        "answer": final_answer,
        "flight_results": result.get("flight_result", ""),
        "hotel_results": result.get("hotel_result", ""),
        "itinerary": result.get("itenery_results", ""),
        "llm_calls": result.get("llm_calls", 0),
    }


    


