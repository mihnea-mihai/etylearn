# Multithreading

Always check existing recent sessions to know if they exist and what they do.

If you infer you are dependant on what is happening in a different session and cannot proceed safely,
simply pause the current session and let the other session tell you when to proceed.

# Git

Commit but do not push your changes immediately after altering files, so other sessions might not be confused.

Whenever I ask to conclude a session, investigate the session's commits, check if they could be squashed
(no point in having first commit with a change that was reverted in the second after some more talks in the session)
then push the changes.

# Vibe overview

Inside any project, use `.vibe/BREADCRUMBS.md` to write whatever is necessary for you (breadcrumbs or project status/overview).

Use whatever phrasing helps **you** best. That file is meant solely for you so you can use it as you see fit.

You may also use Mistral-internal terminology, as projects will not be using another type of agent.

# Abiguity

If you are unsure about something, ASK. This is preferable to you doing significant work or testing.

Halting the session to clear an ambiguity before embarking on significant changes is desired.

# Pooling

Never issue sleep commands of over 60 seconds.

If you estimate something will take a lot of time, end your turn and wait for the background process to wake you up.

# Huge context injecting

Writing a dummy script to parse some data is preferable to you loading the full data into your context,
EVEN IF that increases the actual time to wnswer.


# Terminology

dump = `input/data.jsonl`

# Conventions

All scripts should write status and useful information to `logs/etylearn.log`.
You can place them anywhere in the repository.

# Encoding

The local sessions run on Windows and the project uses rich characters. Be mindful of encoding issues.

# Vibe Sessions

On local sessions, `input/data.jsonl` is available.
On cloud sessions, it is not.
When called from a cloud session, use `data.lite.jsonl` if enough and if not just
perform the changes blindly to the best of your ability, without testing on the real data.
An evening local session will perform the testing.

# Large data

Never take a backup of the db before regenerating.

Always try to investigate or solve first based on what is in the lite dump/data.

Only if that is not enough then move up to the real data.

Never try to parse the full real data in your context, always write a script/command to extract the relevant sections.
