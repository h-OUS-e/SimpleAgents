# Tests

`backend/tests/` holds two kinds of test. Pick the kind before creating a file.

| | Automated test | Test record |
|---|---|---|
| Question it answers | Does this behavior still hold? | What happens when we try this? |
| Who judges the outcome | Its own assertions | The user, reading the outputs |
| When it is conducted | On every `uv run pytest` | Once, on a known date |
| Model | `FakeChatModel` only | May call a real model |
| Where it lives | `automated/` | `records/YYMMDD_<test_name>/` |

A test that calls a real model needs the user's approval first, as the root `AGENTS.md` says.

## Automated tests

- Name a test file after the module or package it covers: `test_field_parser.py` covers `app/streaming/field_parser.py`.
- Name each test function after the behavior it proves, written out as a phrase: `test_emits_no_delta_for_an_empty_string`. That name is where an automated test says what it is for.
- Give a node `FakeChatModel` wherever it needs a model, so the tests spend no tokens.
- Give a tool a fake of whatever it reaches outside the server, as `fake_tavily_client.py` does for `search_web`, so the tests never use the network. `FakeAuthenticator` does the same for sign-in, and knows the users a test scripts by their access tokens. `FakeFileEmbedder` does the same for the embedding model, and returns the embedding a test scripts for the bytes of each file. `FakeDecisionModel` does the same for a decision model, and `conftest.py` removes `JEV_API_KEY`, so a graph built without a fake decision model fails to build instead of asking Jev.
- Use the fake of a port from `backend/app/ports/fakes/`, such as `FakeFileStorage`, when a test runs a node alone. Those fakes live in `app/` because `scripts.run_node` uses them too, and `scripts/` never imports from `tests/`.
- Put a helper that several test files share in its own file in `automated/`, named without the `test_` prefix.
- Create the server for a test of the routes or the connection with `create_client` from `article_client.py`. It keeps checkpoints in `InMemorySaver`, threads and runs in `FakeRunHistory`, and files in `FakeFileLibrary`, and deletes users with `FakeUserDeleter`, so the test needs no Postgres and no bucket. `create_server_client` in `server_client.py` does the same for any other graph, and `create_server_application` returns the server without a client, for an async test that enters its lifespan itself, as `test_run_triggers.py` does.
- Put a test that needs Postgres in `automated/database/`. Its `database` fixture opens the local Postgres of `supabase start` and skips the test when Postgres is not running. Every other automated test runs without a database. The `file_bucket` fixture does the same for the local file bucket, and gives the tests a bucket of their own that is emptied when the test session ends.
- Give a database test users of its own through the `owner_id` and `other_owner_id` fixtures. They delete those users, and every row the users own, when the test ends.
- Give a database test that needs a table no migration creates a schema of its own, and drop the schema when the test ends, as the `table_kind_tables` fixture in `test_table_kinds.py` does. A table left in `public` fails `test_table_row.py`, which expects a row model for each.
- Check the tables of a schema against the rules of their table kind with `list_table_rule_violations` in `table_rules.py`. `test_table_row.py` runs it on the tables of the backend, and `test_table_kinds.py` on tables that break one rule each.

## Test records

A test record is one folder holding everything kept from a test conducted once.

```
records/
	261126_article_real_model/
		README.md
		outputs/
			run_events.txt
			article_page.png
		graph_input.json
```

### Name the folder

`YYMMDD_<test_name>`: the date the test was conducted, then what was tested, in snake case. 26 November 2026 is `261126`. Write every other date in the record the same way.

Conducting a test again creates a new record under the new date. The earlier record stays as it was, and the new README names it.

### Keep the files that conducted the test

Put any script or input written for the test in the record folder, so the test can be conducted again. A test conducted with a script the repo already has, such as `scripts/run_node.py`, needs only its command in the README.

### Record the outputs

Save every output the results rely on as a file in `outputs/`, named after what it holds.

- Save what was seen as an image: a screenshot of the page for anything the frontend showed, or the plot itself.
- Save what was printed as text: run events, the final graph state, error messages.
- Keep the outputs of a test that failed. They are its results.

### Write the README

Copy this template and fill every section.

````markdown
# <What was tested>

Conducted: <YYMMDD>

## Purpose

The question the test answers, and what prompted it.

## Setup

- Commit: `<short hash>`
- Command: `<the exact command>`
- Model: `<model name>`, if the test called one
- Inputs: <the input files in this folder, or where the input came from>

## Outputs

One line per file in `outputs/` saying what it shows. Embed every image.

## Results

What the outputs show, stated as observations.

## Discussion

What the user and the agent concluded from the results, and any decision or work that follows.
````

Write the Discussion section after going over the results with the user. Until then it says `Not discussed yet`.

A test record is complete when the README lists every file in `outputs/`, embeds every image, and its Discussion section holds what the user agreed to.
