"""Create the checkpointer that keeps LangGraph checkpoints in Postgres."""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.database.database import Database


# Create the checkpointer on an open database, creating or updating the tables LangGraph owns
async def open_checkpointer(database: Database) -> AsyncPostgresSaver:
	checkpointer = AsyncPostgresSaver(database.checkpoint_database_connection_pool)
	await checkpointer.setup()
	return checkpointer
