# Git

For each new session, start a new branch. Commit and push your changes immediately after altering files.
Whenever I ask to conclude a sesssion, merge the branch into main and archive the session.

For local sessions remember you can use the gitignored db file.

# Vibe overview

Inside any project, use `.vibe/README.md` keep an updated quick orientation guide for you.

# Setup

## Local sessions

In local sessions, `data.jsonl` (gitignored) is available.

Local sessions run on Windows and the project uses rich characters. Be mindful of encoding issues.

## Cloud sessions

In cloud sessions, `data.jsonl` is not available.

When called from a cloud session, use `data.lite.jsonl` if enough and if not just
perform the changes blindly to the best of your ability, without testing on the real data.

A cloud session must add any tasks for a local session to `.vibe/README.md`.
A local session handling the tasks should delete them afterwards.

# Misc

Never issue sleep commands longer than 60 seconds. Start background processes.
