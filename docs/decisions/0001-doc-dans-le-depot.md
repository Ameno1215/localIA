# 0001: working documentation lives in the repository

> **Date**: 2026-11-16 · **Status**: accepted

## Context

We need a place on GitHub for the platform's notes, reflections, explanations and architecture diagrams, with diagrams that are easy to edit.

## Options

1. **`docs/` folder in the repository, Markdown + Mermaid.** Versioned with the code, reviewed in PRs, tied to branches. GitHub renders Mermaid with nothing to install.
2. **GitHub Wiki + Mermaid.** Nothing to set up, very fast to write from the browser. But it is a separate git repository: the docs do not evolve with the code or the branches (`spark`, `spark-duo`, `laptop`).
3. **GitHub Pages.** A real site, but it needs a build and a deployment, and a private repository needs a paid plan. Overkill for internal notes.

## Decision

Option 1: `docs/` in the repository, on the `spark-duo` branch.

## Consequences

- An architecture diagram can be updated in the same PR as the stack change it describes.
- Writing a note takes a commit. From GitHub, "Add file" in the folder is enough.
- The wiki remains possible for very free-form notes: enable it in the repository settings (Settings, General, Features, Wikis).
