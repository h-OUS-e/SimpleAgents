/* Create the schema in which LangGraph keeps its checkpoint tables, apart from the tables of the
	backend. LangGraph creates and updates those tables itself when the backend starts. */

create schema langgraph;
