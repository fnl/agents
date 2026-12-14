---
name: code-review
description: "Review the changes since a fixed point along three axes: Standards, Spec, and Rules. Use when asked to review a branch, pull request, work in progress, or changes since a named reference."
---

Three-axis review of the diff between `HEAD` and a fixed point the user supplies:

- **Standards**: does the code conform to this repo's documented coding standards?
- **Spec**: does the code faithfully implement the originating issue / spec?
- **Rules**: does the code implement the rules that apply?

Run axes as **parallel sub-agents** so they don't pollute each other's context, then this skill aggregates their findings.
Start every sub-agent with a fresh context window.
Always assess Standards and Rules. Assess Spec when a spec is available.

The issue tracker should have been provided to you. If not, tell the user to run `/setup-matt-pocock-skills`.

## Process

### 1. Pin the fixed point

Whatever the user said is the fixed point (a commit SHA, branch name, tag, `main`, `HEAD~5`, etc.). If they didn't specify one, ask for it.

Capture the diff command once: `git diff <fixed-point>...HEAD` (three-dot, so the comparison is against the merge-base). Also note the list of commits via `git log <fixed-point>..HEAD --oneline`.

Before going further, confirm the fixed point resolves (`git rev-parse <fixed-point>`) and the diff is non-empty. Stop on a bad ref or empty diff.

### 2. Identify the spec source

Look for the originating spec, in this order:

1. Issue references in the commit messages (`#123`, `Closes #45`, GitLab `!67`, etc.), fetched via the workflow in the tracker doc.
2. A path the user passed as an argument.
3. A spec file under `docs/`, `specs/`, or `.scratch/` matching the branch name or feature.
4. If nothing is found, ask the user where the spec is. If they say there isn't one, the **Spec** sub-agent will skip and report "no spec available".

### 3. Identify standards and rules

Search the repo for every file that documents how code should be written. When `CODING_STANDARDS.md` or `CONTRIBUTING.md` exists, it must be on the list. Then collect the sources in precedence order (earlier wins on conflict):

1. **Standards**: repository guidance on how to write code, such as `CODING_STANDARDS.md` or `CONTRIBUTING.md`.
2. **Rules**: `coding-standard.md`, each matching language rule, and any applicable documented rules governing the changed behavior.

On top of these, the Standards axis always carries the **smell baseline** below: a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **Documented standards override.** A repo standard or user rule always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation. Like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name**: a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code**: the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy**: a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps**: the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession**: a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches**: the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery**: one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change**: one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality**: abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains**: long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man**: a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest**: a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. Review the change

Review directly when the evidence fits a single pass. For broad or high-impact changes, trace affected callers and contracts and use relevant test or check results as evidence. Delegate only a substantial concern that benefits from specialist or independent review, not one task per axis. Give any reviewer the pinned diff, commit list, and sources for their assignment.

- **Standards**: cite the documented standard for a violation; label a baseline smell as a judgment call.
- **Spec**: cite the requirement for missing, partial, incorrect, or out-of-scope behavior. If no spec is available after step 2, report "no spec available" and continue with the other axes.
- **Rules**: cite the applicable rule and show how the change fails to follow or implement it.

Anchor each finding in the diff and explain the concrete impact and a focused fix. If the change is too broad to verify reliably, state what remains unreviewed and recommend splitting it. On a re-review, verify prior findings against the new diff and inspect newly changed behavior.

### 5. Aggregate

Present findings under `## Standards`, `## Spec`, and `## Rules`. Keep findings and severity rankings separate by axis. State when an axis has no findings or could not be assessed.

End with the finding count and worst issue, if any, within each axis. Note material verification gaps.

## Why three axes

A change can pass one axis and fail another:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**
- Code that follows conventions and meets the feature spec but violates an applicable data retention rule → **Standards pass, Spec pass, Rules fail.**

Reporting them separately stops one axis from masking the other.