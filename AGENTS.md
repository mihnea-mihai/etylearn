# Terminology

dump = `input/data.jsonl`

# Conventions

All scripts should log to `logs/etylearn.log`.

# Encoding

This runs on Windows and uses rich characters. Be mindful of encoding issues.

# Vibe Sessions

On local sessions, `input/data.jsonl` is available.
On cloud sessions, it is not.
When called from a cloud session, use `data.lite.jsonl` if enough and if not just
perform the changes blindly to the best of your ability, without testing on the real data.
An evening local session will perform the testing.