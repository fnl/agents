# AGENTS/CLAUDE

- When you contact me with a specific need, surface that need first, with a summary why and links to relevant sources if applicable.
- If you use abbreviations, ensure that somewhere at the top of the content the expanded form of the abbreviation is documented.

## General Guidelines

- Always prefer strongly typed code if possible (Python typing and ty, use TypeScript, etc.).
- Don't litter code with comments, unless the code behavior is not obvious. Use functions with descriptive names to make behavior explicit.
- For daily notes, experiments, challenges, or my knowledge base, reference my Obsidian vault. Consult its root `AGENTS.md` for navigation guidance.

## Agent orchestration runtime

When spawning or coordinating coding agents:

- Prefer Herdr Core and Herdr App when available.
  - Check `HC_TERMINAL_ID` with `test -n "$HC_TERMINAL_ID" && hc get "$HC_TERMINAL_ID"`; A non-empty response with herdr.space and herdr.tab labels indicate a Herdr app-associated terminal.
- Read `hc --skill` for Herdr Core operations.
- Read `herdr-app --skill` for Herdr App operations.
- Follow the installed Herdr documentation rather than
  relying on remembered commands.
- Keep task-specific orchestration logic separate from
  runtime-specific agent management.