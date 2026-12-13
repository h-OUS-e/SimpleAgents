# GENERAL RULES

- Your training data may be older than the libraries this repo uses. Before using a library or API in a way the repo does not already use it, check its current docs or the installed version.
- Before writing a new component, look for an existing one and reuse it.
- Prefer established library terms over invented or complicated names unless they conflict with existing repo terminology.
- If a component is getting complicated, offer to break it down.
- If multiple components start sharing same strucutre, offer to extract general structure as a parent component.
- Keep instructions minimal in AGENTS.md and vocabulary in CONTEXT.md
- Add docs only for decisions or findings that would be costly to reconstruct.
- Remove any testing files after you are done testing to avoid cluterring the repo. Files kept in a test record stay.
- Read CONTEXT.md. Push against me if a naming doesn't make sense or a code structure might cause trouble down the line.
- Never take shortcuts to write code. This is professional portfolio and repo that needs to be maintained.
- SimpleAgents is the base template for multi-agent apps. In an app made from it, tell me when a feature needed a change to the base structure, so I can port the change back to SimpleAgents. This rule does not apply inside SimpleAgents itself.

# STYLING RULES

## Banned Styling

- Never use em dashes 
- Never use emojis in comments

## Comments Styling Rules

- Every complex function gets a one-line comment starting with a verb: "Return chat history with expired messages removed." No "A method to..." filler. 
- Long or hard-to-understand functions upgrade to a Google style docstring with args and returns; its summary line still starts with a verb.
- Inside a function, separate logical steps with a blank line and open each step with a one-line comment saying what it does in plain words.
- Add a one-line, verb-first comment before substantial template blocks, such as loops rendering images with captions, to describe what the block displays.
- Comments say what first; add why in the same line only when the code could mislead.
- Keep ordinary comments one line, never multi-sentence; section dividers may use multiline block comments with short labels.
- Comments use only code words, never coined shorthand or invented words. Check CONTEXT.md for words used in the codebase.
- Never copy the surrounding code's comment style; these rules win over local style.
- A comment that breaks these rules is a defect: fix it in any file you edit, the same way a space-indented file gets converted to tabs.
- Check compliance while writing code. 
- Use `//` in JavaScript, TypeScript, and React scripts; use `<!-- ... -->` in Svelte markup. Allow `/* ... */` for file headers and section dividers. Allow `/** */` to describe a functio ncontract docstring in js/ts scripts.


## Code styling

- use snake case for variables, functions, methods of a class, dircetors
- use Pascal casing for svelte component names and class objects
- Use tabs for indentation, not spaces. When editing a space-indented file,  convert the whole file to tabs.
- don't use camel case names for variables or constants or functions
- ask me when unsure about how to style something.
- Keep an empty line between major code sections, don't make it look cramped. Add a one-line comment or block divider for a section.
- Use the same vocabulary across names. CONTEXT.md lists the vocabulary, but not all of it. For instance, if a class is named EventEnded, the end of dragging is DraggingEnded, not DraggingFinished. Pick the word for its meaning too: released is different from ended, so ContactReleased may be right where ContactEnded is not. 

##  Naming

- One word per concept, everywhere: variables, functions, comments, prompts,
  and logs use the same term. If the code says "generate images", nothing says
  "render images" (image not photo, generate not create/render).
- Do NOT use different names for things serving the same purpose (create_user
  vs make_user, "section 1" vs "section-top"). Pick one and stick to it.
- Before naming something new, grep for an existing name and reuse it.
- Name a variable after what it holds, not the container holding it.
  `attach_ref` only says "a ref"; `customer_attach_request` says what is in it.
  Suffixes like _ref/_data/_obj/_temp/_info are only allowed when they disambiguate
  two names in the same scope (e.g. `input_ref` next to `input`).
- Be explicit: a field holding the description of a scene is
  "scene_description", not "scene".

# Repo

- Frontend is inside frontend/ dir
- Local server is inside backend/ dir
- When adding or changing a graph, follow backend/app/graphs/AGENTS.md.
- When adding or changing a tool, follow backend/app/tools/AGENTS.md.
- Before adding, conducting, or recording a test, read backend/tests/AGENTS.md.
- Before adding or changing a table, a migration, or a query, read backend/app/database/AGENTS.md.
- When a graph needs stored data or files, follow backend/app/ports/AGENTS.md.
- When a graph must start by itself, follow backend/app/server/run_triggers/AGENTS.md.
- Keep README.md to installing and running the repo. Put the steps for changing a folder in the AGENTS.md of that folder, and a limit in docs/known-limits.md.

# Contract files

These files state the names developers use to talk about the repo:
- `backend/app/server/events.py`: client events and server events
- `backend/app/server/routes/routes.py` and `backend/app/server/routes/file_routes.py`: routes, with the models they return wherever those are defined
- `backend/app/graphs/graph_definition.py`, `backend/app/graphs/run_context.py`, `backend/app/graphs/<graph_name>/state.py` and `backend/app/ports/<port_name>.py`: what a graph and the server exchange
- `backend/app/server/run_triggers/run_trigger.py`: what a run trigger names and answers for the server
- `supabase/migrations/`: tables and columns

After changing one, end the reply with a "Contract changes" list: one bullet for every name added, renamed, moved, removed or given another type, with its file. A name is a class, a function, a field, a route, an event type, a table or a column.


# Grilling sessions

- Each question is one line: name the decision and the options, nothing else.
- The above rule can be broken if the question NEEDS context to properly explain it. Even then, strive for concise yet clear.
- Give the recommendation in one line, with no reasoning unless I ask or the concept is complex.
- Do not restate context I already know or decisions already settled.
- Findings that reshape questions get one line each, before the questions.
- Do NOT use shorthand or invent words. Be explicit.
- Do NOT introduce shortcuts unless I ask for them.

# Git 
- Don't git commit, I should be committing
- Give me a git add and commit -m commands. add should include files you changed. commit message should be a short message. ensure they are in separate boxes i can quickly copy and paste.


## Creating validation tests for LLM

- Do NOT create tests to validate results that use LLM inference without my approval. This wastes a
  lot of tokens if done in a bad way.