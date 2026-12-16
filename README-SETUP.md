# How to use this kit

1. Create an empty folder for the project and run `git init` in it.
2. Copy everything from this kit into it, keeping the structure:
   ```
   CLAUDE.md
   KICKOFF.md
   docs/project-brief.md
   docs/workflow.md
   docs/progress.md
   .claude/agents/planner.md
   .claude/agents/evaluator.md
   .claude/agents/security-reviewer.md
   ```
   (`.claude` starts with a dot, so it's hidden in Finder. Press Cmd+Shift+. to show it.)
3. Commit it: `git add -A && git commit -m "agent kit"`.
4. Open a terminal in the folder and run `claude`. It loads CLAUDE.md and the three subagents automatically. Run `/agents` to check that planner, evaluator and security-reviewer are listed.
5. Paste the first prompt from KICKOFF.md. For every later session, paste the second prompt from it.

Tips
- Start sessions in Plan mode (Shift+Tab) for the initializer, so you see the plan before files are written.
- Review spec.md and plan.md carefully. Everything downstream follows them.
- Don't loosen the evaluator. If it's too harsh on something, change the quality bar in docs/workflow.md on purpose, not mid-sprint.
