# Kickoff prompt — paste this into Claude Code for the first session

You're starting a new project. CLAUDE.md, docs/project-brief.md and docs/workflow.md describe what we're building and how we work. The subagents are in .claude/agents/.

Do Stage 0 (Initializer) from docs/workflow.md:

1. Read docs/project-brief.md and docs/workflow.md fully. The product decisions in the brief are settled; don't re-open them.
2. Run the background-mode spike (brief section 8) if docs/spikes/background.md doesn't exist yet. Read-only probes first; live actions only on throwaway documents with me present and after I confirm.
3. If needed, read Freefall in a scratch directory OUTSIDE this repo to understand solutions. Don't run its code and copy none of it.
4. Use the planner subagent to write docs/spec.md, docs/plan.md and docs/features.json, using the brief and the spike results.
5. Stop and show me a short summary of the spec, the plan, the phases, open questions and the first 10 features. Wait for my approval.
6. After I approve: create the skeleton (layout, Makefile, init.sh, pinned deps, lint/type/test setup, a tiny fixture app plan), commit "initializer: spec, plan, features, skeleton", and log it in docs/progress.md.

Don't implement any features in this session.

---

# Prompt for every later session

Continue the project. Follow CLAUDE.md and the sprint loop in docs/workflow.md: orient, pick ONE failing feature, write the sprint contract and get the evaluator to agree, build test-first, get an evaluator PASS (and security-reviewer CLEAR if needed), then update features.json and progress.md and commit. Stop and ask me if anything in the escalation list comes up.
