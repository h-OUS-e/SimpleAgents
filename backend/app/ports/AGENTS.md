# Ports

Steps for adding a port. A port is an interface a graph receives in its run context. It serves the two things a graph cannot get from its graph input: a read that depends on what happens during the run, and saving a file. `FileStorage` is the one port so far, and a new port follows the same steps.

## Add a port

1. Declare the interface in `backend/app/ports/<port_name>.py` as a `Protocol` marked `@runtime_checkable`. LangChain checks the type of every field of the run context when a tool takes it, and that check fails for a `Protocol` without the mark.
2. Give its methods no owner argument, since a port acts for the owner of one run. Let them only read. Every write except saving a file happens after the run, from the graph output, because a run can fail halfway or repeat a node after it resumes from a checkpoint.
3. Implement the port for one owner. `RunFileStorage` in `backend/app/database/file_library.py` does it for file storage, by calling the file library as the owner of the run it was created for. A port that searches a table gets a class named after what backs it, such as `PostgresImageSearch` in `backend/app/database/postgres_image_search.py`.
4. Add a field for the port to `RunContext` in `backend/app/graphs/run_context.py`. Create the port in `build_run_context`: in `GraphAdapter` in `backend/app/server/adapters/graphs/graph_adapter.py` when every graph gets it, or in the graph adapter of the graph that needs it. A port may act for another owner than the owner of the run, once `adapt_graph_input` has checked that this owner shared the data.
5. Use the port in a node through `runtime.context.<port_name>`. For an agent, write a tool that takes `runtime: ToolRuntime[RunContext]` and reads the port from `runtime.context` when it is called, and have the node of that agent pass `context=runtime.context` to it.
6. Test the graph on a fake of the port. `backend/tests/automated/file_note_graph.py` holds a node and a tool that each save a file, and `test_file_library.py` runs both on `FakeFileLibrary`.
7. Write a fake of the port in `backend/app/ports/fakes/<port_name>.py` that keeps its data in memory, with `load_port`, which builds it from its entry under `"$ports"` in a node input file, and `describe_saved_data`. Add it to `FAKE_PORTS` in `backend/app/ports/fakes/registry.py`, so `scripts.run_node` can give the port to a node. `FakeFileStorage` shows both methods.

## Read a shared row during a run

A run that works on a row of a shared table follows the same steps. `adapt_graph_input` of the app checks that the row the graph input names is shared with the owner of the run, and refuses the run with `RunRefusedError` when it is not. The run then reads the shared rows through a port that `build_run_context` made.
