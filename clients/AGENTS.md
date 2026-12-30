# Instructions for the coding agent

Copy to the root of each project (`cp ~/Documents/IA\ locale/clients/AGENTS.md .`), then complete
with what is specific to the project (test command, conventions, folders not to touch).

## General rules
- Always answer in French. <!-- behaviour setting kept as in the original: the users work in French -->
- Before any question or change that touches an internal standard, convention or procedure,
  call the `docs-internes_rechercher_docs` tool and cite the source (file, section) in your answer.
- Read a file before modifying it. Make small, targeted changes.
- After each change, run the project's tests and fix until they pass.
- A change only exists if the file was written. Never announce a change you did not make.
- If information is missing, say so instead of inventing it.

## This project
- Run the tests: `python -m pytest -q`   <!-- to adapt -->
- Run the application: `python main.py`    <!-- to adapt -->
- Do not modify: `.env`, production data files   <!-- to adapt -->
