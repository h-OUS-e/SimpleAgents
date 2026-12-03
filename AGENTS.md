# GENERAL RULES
- You were trained on an older data. Always assume that there may be an update you need to lookup
- Reuse components where possible
- Prefer established library terms over invented or complicated names unless they conflict with existing repo terminology.
- If a component is getting complicated, offer to break it down.
- If multiple components start sharing same strucutre, offer to extract general structure as a parent component.
- Keep instructions minimal in AGENTS.md and vocabulary in CONTEXT.md
- Add docs only for decisions or findings that would be costly to reconstruct.
- Remove any testing files after you are done testing to avoid cluterring the repo. Files kept in a test record stay.
- Read CONTEXT.md. Push against me if a naming doesn't make sense or a code structure might cause trouble down the line.
- Never take shortcuts to write code. This is professional portfolio and repo that needs to be maintained.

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
- Be consistent about used vocabular when writing variables. CONTEXT.md has a list of vocab list, but doesn't include everything. For instance, if writing EventEnded and whant to describe the end of some other attribute like Dragging, don't write DraggingFinished. Instead, write DraggingEnded. But also use the right vocab thoughtfully (e.g. released is different from ended, ContactReleased will have a different meaning from ContactEnded, so it may be appropriate to use ContactReleased instead of ended in this case). 

##  Naming

- One word per concept, everywhere: variables, functions, comments, prompts,
  and logs use the same term. If the code says "generate images", nothing says
  "render images" (image not photo, generate not create/render).
- Do NOT use different names for things serving the same purpose (create_user
  vs make_user, "section 1" vs "section-top"). Pick one and stick to it.
- Before naming something new, grep for an existing name and reuse it.
- Name a variable after what it holds, not the container holding it.
  `attachRef` only says "a ref"; `customerAttachRequest` says what is in it.
  Suffixes like Ref/Data/Obj/Temp/Info are only allowed when they disambiguate
  two names in the same scope (e.g. `inputRef` next to `input`).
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


# Grilling sessions

- Each question is one line: name the decision and the options, nothing else.
- The above rule can be broken if the question NEEDS context to properly explain it. Even then, strive for concise yet clear.
- Try to fit recommendation ns one line, no reasoning unless I ask or unless the concept is complex.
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