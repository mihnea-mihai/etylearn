# Terminology

dump = `input/data.jsonl`

# Conventions

All scripts should write status and useful information to `logs/etylearn.log`.
You can place them anywhere in the repository.

# Encoding

This runs on Windows and uses rich characters. Be mindful of encoding issues.

# Vibe Sessions

On local sessions, `input/data.jsonl` is available.
On cloud sessions, it is not.
When called from a cloud session, use `data.lite.jsonl` if enough and if not just
perform the changes blindly to the best of your ability, without testing on the real data.
An evening local session will perform the testing.

# Large data

Never take a backup of the db before regenerating.

Always try to investigate or solve based on what is in the lite dump/data.

Only if that is not enough then move up to the real data.

Never try to parse the full real data in your context, always write a script/command to extract the relevant sections.