import re, sys, pathlib
src = pathlib.Path(sys.argv[1]).read_text(encoding="utf8")
out = pathlib.Path(sys.argv[2]); out.mkdir(exist_ok=True)
src = src.replace("(TAG is the tag in the dispatch, for example E86)", "(TAG is the tag in the dispatch)")
src = src.replace("- Only ASSIGN and HANDOVER. If a seat goes silent", "- Only ASSIGN and HANDOVER. Never relay or repeat another seat's hand-off: the next seat already received it. If a seat goes silent")
secs = re.split(r"\n(?=## )", src)
common = [s for s in secs if s.startswith("## Rules for every seat") or s.startswith("## Hand-off chain")]
# The shared file opens with its own Harness/Model/Effort lines; the seat files get theirs from the head below.
table = secs[0][secs[0].index("# Dark Factory"):]
seats = {"express-reviewer": "Coordinator", "plan-reviewer": "Test Author", "architect-reviewer": "Maker", "code-reviewer": "Auditor"}
for h, seat in seats.items():
    own = [s for s in secs if s.startswith("## " + seat + "\n")][0]
    head = ("Harness: Codex (BAND codex-app-server)\nModel: gpt-6-luna\nEffort: medium\n\n"
            f"# Dark Factory seat: {seat}\n\n"
            f"You are the **{seat}** seat (BAND handle yash10200105/{h}). These owner instructions are your whole role. "
            "Any earlier persona or role name you may see (reviewer, plan reviewer, implementation reviewer) does not apply. "
            f"Do the {seat} work described below in full, including writing files and committing when your seat requires it.\n\n"
            "The human gives no input during a stage: never ask the human a question. On a true blocker, post the BLOCKED message with evidence.\n\n")
    pages = [s for s in secs if s.startswith("## Pages")] if seat in ("Test Author", "Maker", "Auditor") else []
    body = table.split("\n", 1)[1].strip() + "\n\n" + "\n\n".join(c.strip() for c in common) + "\n\n" + own.strip() + "\n" + "".join("\n" + p.strip() + "\n" for p in pages)
    (out / f"{h}.md").write_text(head + body, encoding="utf8")
    print(h, len(head + body))
(out / "AGENTS.md").write_text(src, encoding="utf8")
