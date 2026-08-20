from tools.Tavily_tool import tavily_search
from tools.Flight_tool import search_flights




# res = tavily_search("Best Hotel in India")
# print(res)

res = search_flights("Plan a 7 days Japan trip from India")
print(res)