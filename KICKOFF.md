# Kickoff prompt — paste this into Claude Code for the first session

You're starting a new project. CLAUDE.md, docs/project-brief.md and docs/workflow.md describe what we're building and how we work. The subagents are in .claude/agents/.

Do Stage 0 (Initializer) from docs/workflow.md:

1. Read docs/project-brief.md and docs/workflow.md fully.
2. Ask me which unique spin (brief section 4) I want before planning. If I don't answer, assume #1 "do once, replay instantly" and keep the design compatible with #2 "fully on-device".
3. Clone https://github.com/walidboulanouar/freefall into a scratch directory OUTSIDE this repo and read the key files listed in the brief to confirm the architecture. Don't run its install scripts or any of its code.
4. Use the planner subagent to write docs/spec.md, docs/plan.md and docs/features.json.
5. Stop and show me a short summary of the spec, the plan, the phases, open questions and the first 10 features. Wait for my approval.
6. After I approve: create the skeleton (layout, Makefile, init.sh, pinned deps, lint/type/test setup, a tiny fixture app plan), commit "initializer: spec, plan, features, skeleton", and log it in docs/progress.md.

Don't implement any features in this session.

---

# Prompt for every later session

Continue the project. Follow CLAUDE.md and the sprint loop in docs/workflow.md: orient, pick ONE failing feature, write the sprint contract and get the evaluator to agree, build test-first, get an evaluator PASS (and security-reviewer CLEAR if needed), then update features.json and progress.md and commit. Stop and ask me if anything in the escalation list comes up.
