"""The quick look between two steps of a busy conversation: is there mail for it?

Meant for a hook that runs after every tool call (Claude Code: PostToolUse), so it has to be
cheap. When nothing is waiting it only starts Python, reads the hook's input and looks at a few
small files (in the Claude desktop app one more: the note of its app session, see below). Only when
something is waiting does it load ai_room.py, which then tells the conversation in the hook's own
words (never the text of a message) that mail has arrived.

Start it with `python -I -S -B`: the isolated start is what keeps it fast."""
import json
import os
import sys


def main():
    home = os.environ.get("AI_ROOM_HOME") or os.path.join(os.path.expanduser("~"), ".ai-room")
    import threading
    box = []
    reader = threading.Thread(target=lambda: box.append(sys.stdin.buffer.read()), daemon=True)
    reader.start()
    reader.join(3)  # a hook always gets its input at once; never hang a tool call on it
    try:
        event = json.loads(box[0] or b"{}") if box else {}
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    sid = str(event.get("session_id") or "")
    if not sid or len(sid) > 80 or not all(c.isalnum() or c in "-_" for c in sid):
        return 0
    if event.get("agent_id"):
        return 0  # a helper working inside the conversation: the mail is not for it
    state = os.path.join(home, "state")
    if os.path.exists(os.path.join(state, "waiters", sid + ".json")):
        try:  # "this conversation has just finished a step": a waiter left from the turn before reads this
            os.makedirs(os.path.join(state, "busy"), exist_ok=True)
            with open(os.path.join(state, "busy", sid), "w"):
                pass
        except OSError:
            pass
    waiting = False
    for folder in ("inbox", "notified"):
        path = os.path.join(state, folder, sid + (".jsonl" if folder == "inbox" else ".json"))
        try:
            waiting = waiting or os.path.getsize(path) > 0
        except OSError:
            pass
    # The desktop app can give this conversation a new id (ai_room.py, THE FOLLOW). Its app session
    # keeps a small note of the id its registration has: when that is another id (and not one this
    # note says to leave alone), or the conversation has not been told yet that its registration
    # followed it, ai_room.py looks. A conversation whose app session has no note costs one failed open.
    host = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") or ""
    if (not waiting and host and len(host) <= 120 and all(c.isascii() and (c.isalnum() or c in "-_") for c in host)
            and os.environ.get("CLAUDE_CODE_SESSION_ID") == sid):
        note = os.path.join(state, "claude-host", host)
        try:
            with open(note + ".json", encoding="utf-8-sig") as f:
                known = json.load(f)
            waiting = (os.path.exists(note + ".tell") or
                       (known.get("session") != sid and sid not in (known.get("not") or [])))
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    if not waiting:
        return 0
    sys.path.insert(0, home)
    import ai_room
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return ai_room.cmd_check(None, event)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)  # a broken mail check must never get in the way of the work itself
