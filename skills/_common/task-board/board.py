#!/usr/bin/env python3
"""board.py — the task board, people's instructions and the commit check, written by a command. Any domain, any team.

WHY THIS EXISTS
    A lead that hands work to sub-agents keeps the study's arc in `tasks.md`. Written by hand, it failed exactly
    where it mattered (issue #265): return-by times computed in the head came out hours wrong or longer than the
    box the brief stated; a person's "no bound-widening" sat in two task rows and was gone from the next brief; a
    go-ahead lived only in the conversation, which the engine condenses every few minutes. This tool writes the
    board, prints the return-by from the clock, and prints every standing instruction each time a task is opened,
    so the brief can quote them. The same file is what a person reads to see where things stand without asking.
    `commit-check` stops bulk outputs (meshes, fields, checkpoints, full logs) before they reach a pull request.

THE FILE (`STUDY_ROOT/tasks.md` for a lead; any agent may keep one in its own study directory)
    ## Instructions from people   - I<n> <UTC> <who> (<link>): "<verbatim>" — supersedes: "<clause>"
    ## Open questions             - Q<n> <UTC> to <who> (<link>): "<question>" — OPEN | answered ...
    the task table                | id | phase | lane | goal | depends on | status | outputs / job ids | done-check |
    An existing board keeps its title, its rows and its columns; the two sections are added above the table.

COMMANDS
    open         <tasks.md> <id> --member M --box MIN [--phase P] [--goal G] [--depends D] [--done-check C]
                 [--continues OLD_ID] [--time-left SECONDS | --turn-start UTC [--turn-minutes 150]]
                 marks the row `running (return by <UTC>)` and prints the brief's TASK and time-box lines and the
                 standing instructions. A box over 60 minutes is refused: split the task. The box is cut to the
                 turn's end minus 20 minutes: --time-left is what the <runtime_status> note shows as "Estimated
                 host wait timeout remaining" (seconds, or unlimited); without it, --turn-start + --turn-minutes.
    close        <tasks.md> <id> <status> [--outputs O]
    instruction  <tasks.md> --from WHO --link URL --text TEXT [--supersedes CLAUSE]
    ask          <tasks.md> --to WHO --link URL --text TEXT
    answer       <tasks.md> Q<n> --link URL --text TEXT [--from WHO]   (the reply becomes an instruction carrying its
                 question)
    instruction, ask and answer take --text-file FILE (or - for standard input) in place of --text: a quoted
    here-document (<<'EOF') keeps quotes and $ as written.
    show         <tasks.md>                                     (before any board exists it says so)
    commit-check <repo> [--base REV] [--max-file-mb 5] [--max-added-lines 100000] [--allow PATH ...]
    selftest

    Exit codes: 0 done, 1 commit-check FAIL, 2 refused (bad input, box over 60 minutes, no room in the turn).
    Python 3.6+, standard library only; it never talks to the cluster.
"""
import argparse
import io
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

MAX_BOX_MIN = 60
CEILING_MARGIN_MIN = 20
MIN_BOX_MIN = 10
INSTR_HEAD = "## Instructions from people"
QUEST_HEAD = "## Open questions"
TABLE_COLS = ["id", "phase", "lane", "goal", "depends on", "status", "outputs / job ids", "done-check"]
ITEM_RE = re.compile(r"^- ([IQ])(\d+) ")
OPEN_MARK = " — OPEN"


class Refused(Exception):
    """Bad input or a rule the command enforces; printed and exit 2."""


# ---------------------------------------------------------------- time

def utc_now():
    fixed = os.environ.get("BOARD_NOW")  # tests only
    return parse_utc(fixed) if fixed else datetime.now(timezone.utc).replace(second=0, microsecond=0)


def parse_utc(text):
    """ISO (2026-11-09T01:28Z, with seconds or +00:00) or `date -u` output (Mon Nov  9 01:28:33 UTC 2026)."""
    t = " ".join(text.strip().split()).replace(" UTC", "").replace(" GMT", "")
    t = re.sub(r"(\+00:?00|Z)$", "", t).split(".")[0]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%a %b %d %H:%M:%S %Y", "%a %b %d %I:%M:%S %p %Y", "%a %d %b %Y %H:%M:%S", "%a %d %b %Y %I:%M:%S %p"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise Refused(f"cannot read the time {text!r}: give UTC as 2026-11-09T01:28Z (`date -u +%FT%TZ`)")


def fmt_utc(dt):
    return dt.strftime("%Y-%m-%dT%H:%MZ")


def parse_time_left(text):
    """Seconds left in the turn as the `<runtime_status>` note prints them ("Estimated host wait timeout remaining:
    5234.0 seconds"): the number, with or without "seconds", or "unlimited" (no ceiling)."""
    t = " ".join(str(text).strip().lower().split())
    if t == "unlimited":
        return float("inf")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(?: ?(?:s|seconds?))?", t)
    if not m:
        raise Refused(f"--time-left takes the seconds the <runtime_status> note shows (e.g. 5234.0) or unlimited, "
                      f"got {text!r}; when the note says unavailable, give --turn-start instead")
    return float(m.group(1))


def return_by(now, box_min, turn_start=None, turn_minutes=150, time_left_s=None):
    """(return-by time, minutes actually given, note). Refuses a box over 60 min or no room left in the turn. The turn
    ends `time_left_s` from now when the runtime status gives it (it wins), else `turn_minutes` after `turn_start`."""
    if box_min < 1:
        raise Refused("the time box must be at least 1 minute")
    if box_min > MAX_BOX_MIN:
        raise Refused(f"a time box is at most {MAX_BOX_MIN} minutes, waits included: split the task, or hand a long "
                      f"job off with its job id and collect it in a later task (skill work-breakdown)")
    due = now + timedelta(minutes=box_min)
    note = ""
    end = None
    if time_left_s is not None:
        end = None if time_left_s == float("inf") else now + timedelta(seconds=time_left_s)
    elif turn_start is not None:
        end = turn_start + timedelta(minutes=turn_minutes)
    if end is not None:
        latest = end - timedelta(minutes=CEILING_MARGIN_MIN)
        if latest < due:
            left = int((latest - now).total_seconds() // 60)
            if left < MIN_BOX_MIN:
                raise Refused(f"no room for a task in this turn: {max(left, 0)} min left before your ceiling minus "
                              f"{CEILING_MARGIN_MIN} min; end the turn and record `next` in STATE.json")
            due, note = latest, f"box cut from {box_min} to {left} min by your turn's ceiling"
    return due, int((due - now).total_seconds() // 60), note


# ---------------------------------------------------------------- file and table

def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def write_lines(path, lines):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip("\n") + "\n")
    os.replace(tmp, path)


def split_cells(line):
    """Cells of a markdown table row; `\\|` inside a cell is a literal bar."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", body)]


def join_cells(cells):
    return "| " + " | ".join(str(c).replace("\n", " ").replace("|", "\\|") for c in cells) + " |"


def is_separator(line):
    s = line.strip()
    return s.startswith("|") and "-" in s and set(s) <= set("|-: ")


def find_table(lines):
    """(header index, lower-case column names, row indices) of the task table, or (None, None, [])."""
    for i, line in enumerate(lines):
        if line.startswith("|") and split_cells(line)[0].lower() == "id":
            rows, j = [], i + 1
            while j < len(lines):
                s = lines[j]
                if s.startswith("|"):
                    if not is_separator(s):
                        rows.append(j)
                elif s.strip():
                    break
                elif j + 2 < len(lines) and lines[j + 1].startswith("|") and is_separator(lines[j + 2]):
                    break  # a blank line, then another table (header and separator): not part of the board
                j += 1
            return i, [c.lower() for c in split_cells(line)], rows
    return None, None, []


def column(cols, key):
    for k, name in enumerate(cols):
        if name.startswith(key):
            return k
    return None


def ensure_table(lines):
    if find_table(lines)[0] is None:
        lines = list(lines) or ["# Task board"]
        lines += ["", join_cells(TABLE_COLS), "|" + "---|" * len(TABLE_COLS)]
    return lines


def compact_table(lines):
    """Drop blank lines between table rows: a blank line ends a markdown table, so rows after it stop rendering."""
    hdr, _, rows = find_table(lines)
    if hdr is None or not rows:
        return lines
    last = rows[-1]
    return lines[:hdr] + [l for l in lines[hdr:last + 1] if l.strip()] + lines[last + 1:]


def ensure_sections(lines):
    """Add the two sections above the task table (or at the end when there is no table)."""
    have = {l.strip() for l in lines}
    block = []
    for h in (INSTR_HEAD, QUEST_HEAD):
        if h not in have:
            block += [h, ""]
    if not block:
        return lines
    hdr = find_table(lines)[0]
    if hdr is None:
        return lines + ([""] if lines and lines[-1].strip() else []) + block
    if hdr > 0 and lines[hdr - 1].strip():
        block = [""] + block
    return lines[:hdr] + block + lines[hdr:]


def section_bounds(lines, head):
    """(index of the heading, index just after the section's last item)."""
    i = [l.strip() for l in lines].index(head)
    end, j = i + 1, i + 1
    while j < len(lines):
        s = lines[j]
        if s.startswith("#") or s.startswith("|"):
            break
        if s.startswith("- ") or (s.startswith("  ") and end == j):
            end = j + 1
        j += 1
    return i, end


def next_number(lines, letter):
    nums = [int(m.group(2)) for m in (ITEM_RE.match(l) for l in lines) if m and m.group(1) == letter]
    return max(nums) + 1 if nums else 1


def quote(text):
    """Verbatim text as one list item: continuation lines are indented so the item stays one item."""
    parts = text.strip().splitlines() or [""]
    return '"' + "\n  ".join(parts) + '"'


def add_item(lines, head, item):
    lines = ensure_sections(lines)
    _, at = section_bounds(lines, head)
    new = item.split("\n")
    if at < len(lines) and lines[at].strip():
        new.append("")
    return lines[:at] + new + lines[at:]


def items(lines, head):
    """[(id, [lines], index of its last line)] of one section."""
    if head not in (l.strip() for l in lines):
        return []
    i = [l.strip() for l in lines].index(head)
    out, cur = [], None
    for j in range(i + 1, len(lines)):
        l = lines[j]
        if l.startswith("#") or l.startswith("|"):
            break
        m = ITEM_RE.match(l)
        if m:
            cur = [m.group(1) + m.group(2), [l], j]
            out.append(cur)
        elif cur and l.startswith("  "):
            cur[1].append(l)
            cur[2] = j
        elif not l.strip():
            cur = None
    return out


def standing(lines, title):
    instr = items(lines, INSTR_HEAD)
    if not instr:
        return [title, "  (none recorded)"]
    return [title] + ["  " + "\n  ".join(it[1]) for it in instr]


# ---------------------------------------------------------------- commands

def cmd_open(path, tid, member, box, phase=None, goal=None, depends=None, done_check=None, continues=None,
             turn_start=None, turn_minutes=150, now=None, time_left=None):
    now = now or utc_now()
    due, given, note = return_by(now, box, parse_utc(turn_start) if turn_start else None, turn_minutes,
                                 parse_time_left(time_left) if time_left is not None else None)
    lines = compact_table(ensure_sections(ensure_table(read_lines(path))))
    hdr, cols, rows = find_table(lines)
    warns = []
    if continues:
        old = [r for r in rows if split_cells(lines[r])[0] == continues]
        k = column(cols, "lane")
        if not old:
            warns.append(f"WARN: no row {continues} on the board to continue")
        elif k is not None:
            cells = split_cells(lines[old[0]])
            was = cells[k] if k < len(cells) else ""
            if was and was.split()[0] != member:
                warns.append(f"WARN: {continues} ran on {was}; a continuation goes to the same member, whose memory "
                             f"of the work helps. Use another member only when that one is broken, and say why in "
                             f"the brief")
    values = {"phase": phase, "lane": member, "goal": goal, "depend": depends or continues,
              "status": f"running (return by {fmt_utc(due)})", "done": done_check}
    mine = [r for r in rows if split_cells(lines[r])[0] == tid]
    if mine:
        cells = split_cells(lines[mine[0]])
        cells += [""] * (len(cols) - len(cells))
    else:
        cells = [tid] + [""] * (len(cols) - 1)
    for key, val in values.items():
        k = column(cols, key)
        if k is not None and val is not None:
            cells[k] = val
    if mine:
        lines[mine[0]] = join_cells(cells)
    else:
        lines.insert((rows[-1] if rows else hdr + 1) + 1, join_cells(cells))
    write_lines(path, lines)
    out = [f"TASK {tid} (lane {member}" + (f", phase {phase}" if phase else "") + ")",
           f"Time box:    return by {fmt_utc(due)} ({given} min from {fmt_utc(now)})"]
    out += ([f"NOTE: {note}"] if note else []) + warns
    out.append(f"{path}: {tid} running (return by {fmt_utc(due)}); "
               "commit it (and push it where you can) before `delegate`")
    out += standing(lines, "Instructions from people (quote, verbatim, each one this task touches in the brief):")
    return "\n".join(out)


def cmd_close(path, tid, status, outputs=None):
    lines = read_lines(path)
    hdr, cols, rows = find_table(lines)
    mine = [r for r in rows if split_cells(lines[r])[0] == tid]
    if not mine:
        raise Refused(f"no row {tid} in {path}")
    k = column(cols, "status")
    if k is None:
        raise Refused(f"{path} has no status column")
    cells = split_cells(lines[mine[0]])
    cells += [""] * (len(cols) - len(cells))
    cells[k] = status
    ko = column(cols, "output")
    if outputs is not None and ko is not None:
        cells[ko] = outputs
    lines[mine[0]] = join_cells(cells)
    write_lines(path, compact_table(lines))
    return f"{path}: {tid} {status}"


def cmd_instruction(path, who, link, text, supersedes=None, now=None, answer_to=None):
    now = now or utc_now()
    lines = ensure_sections(read_lines(path))
    n = next_number(lines, "I")
    src = f"{who} ({link})" + (f", answer to {answer_to}" if answer_to else "")
    item = f"- I{n} {fmt_utc(now)} {src}: {quote(text)}" + (f" — supersedes: {quote(supersedes)}" if supersedes else "")
    write_lines(path, add_item(lines, INSTR_HEAD, item))
    return f"{path}: I{n} recorded; it overrides the issue text and earlier instructions where they differ"


def cmd_ask(path, who, link, text, now=None):
    now = now or utc_now()
    lines = ensure_sections(read_lines(path))
    n = next_number(lines, "Q")
    write_lines(path, add_item(lines, QUEST_HEAD, f"- Q{n} {fmt_utc(now)} to {who} ({link}): {quote(text)}{OPEN_MARK}"))
    return f"{path}: Q{n} open; hold only the work that depends on it"


def cmd_answer(path, qid, link, text, now=None, who=None):
    now = now or utc_now()
    lines = read_lines(path)
    found = [it for it in items(lines, QUEST_HEAD) if it[0] == qid]
    if not found:
        raise Refused(f"no question {qid} in {path}")
    last, at = found[0][1][-1], found[0][2]
    if not last.endswith(OPEN_MARK):
        raise Refused(f"{qid} is already answered")
    lines[at] = last[: -len(OPEN_MARK)] + f" — answered {fmt_utc(now)} ({link})"
    write_lines(path, lines)
    asked = re.search(r" to (.+?) \(", found[0][1][0])
    question = re.search(r'\): (".*")$', "\n".join(found[0][1])[: -len(OPEN_MARK)], re.S)
    return cmd_instruction(path, who or (asked.group(1) if asked else "person"), link, text, now=now,
                           answer_to=f"{qid} {question.group(1)}" if question else qid)


def cmd_show(path):
    lines = read_lines(path)
    if not lines:
        return f"(no board yet at {path}: `board.py open` or `board.py instruction` starts it)"
    out = standing(lines, "Instructions from people (a later one overrides the issue text and earlier ones where "
                          "they differ):")
    openq = [it for it in items(lines, QUEST_HEAD) if it[1][-1].endswith(OPEN_MARK)]
    out += ["Open questions:"] + (["  " + "\n  ".join(it[1]) for it in openq] or ["  (none)"])
    hdr, cols, rows = find_table(lines)
    live = []
    if hdr is not None:
        ks, kl, kg = column(cols, "status"), column(cols, "lane"), column(cols, "goal")
        for r in rows:
            c = split_cells(lines[r])
            get = lambda k: c[k] if k is not None and k < len(c) else ""
            if not get(ks).lower().startswith(("done", "superseded")):
                goal = get(kg)
                live.append(f"  {c[0]} [{get(ks) or 'no status'}] lane {get(kl) or '-'}: "
                            f"{goal[:110] + ('…' if len(goal) > 110 else '')}")
    out += ["Tasks not done:"] + (live or ["  (none)"])
    return "\n".join(out)


# ---------------------------------------------------------------- commit check

def git(repo, *args):
    p = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    return p.returncode, p.stdout


def numstat(repo, *rev):
    """{path: added lines (None for a binary file)}; -z keeps paths with spaces or non-ASCII characters unquoted."""
    rc, out = git(repo, "diff", "--numstat", "--no-renames", "-z", *rev)
    stats = {}
    for rec in out.split("\0") if rc == 0 else []:
        parts = rec.split("\t", 2)
        if len(parts) == 3:
            stats[parts[2]] = None if parts[0] == "-" else int(parts[0])
    return stats


def cmd_commit_check(repo, base=None, max_file_mb=5.0, max_added_lines=100000, allow=()):
    """What the pull request would contain once pushed: the branch against --base (default: origin's default branch,
    else the branch's upstream), plus the staged changes. Measured against the pull request's base, not the last push,
    so bulk files pushed earlier still count until they are removed. Fails on a file over max_file_mb or more than
    max_added_lines added lines in all."""
    if git(repo, "rev-parse", "--is-inside-work-tree")[0] != 0:
        raise Refused(f"{repo} is not a git checkout")
    if base is None:
        rc, head = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
        if rc == 0 and head.strip():
            base = head.strip()
        else:
            rc, up = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
            base = up.strip() if rc == 0 and up.strip() else None
    pending = {}
    if base is not None:
        rc, mb = git(repo, "merge-base", base, "HEAD")
        if rc == 0 and mb.strip():
            pending.update(numstat(repo, mb.strip(), "HEAD"))
    for p, n in numstat(repo, "--cached").items():
        pending[p] = n if pending.get(p) is None else pending[p] + (n or 0)
    allowed = {os.path.normpath(a) for a in allow}
    counted = {p: n for p, n in pending.items() if os.path.normpath(p) not in allowed}
    big = []
    for p in sorted(counted):  # the size git will push (the index), not the working tree's copy
        rc, size = git(repo, "cat-file", "-s", ":" + p)
        if rc == 0 and size.strip().isdigit() and int(size) / 1e6 > max_file_mb:
            big.append(f"{p} ({int(size) / 1e6:.1f} MB)")
    total = sum(n for n in counted.values() if n)
    top = sorted(((n or 0, p) for p, n in counted.items()), reverse=True)[:8]
    hint = ("commit what reproduces the result instead: inputs, recipes (e.g. the dictionary that generates a mesh), "
            "scripts, small result files, summaries and a log's tail; leave bulk outputs where they are and give "
            "their path and `sha256sum`; unstage with `git rm --cached <path>`, or pass `--allow <path>` when a "
            "person asked for that file and say so in the pull request")
    rows = []
    if big:
        rows.append(f"COMMITSIZE FAIL {len(big)} file(s) over {max_file_mb:g} MB: {', '.join(big[:8])} — {hint}")
    if total > max_added_lines:
        rows.append(f"COMMITLINES FAIL {total} added lines (> {max_added_lines}); largest: "
                    f"{', '.join(f'{p} (+{n})' for n, p in top)} — {hint}")
    fail = bool(rows)
    if not fail:
        rows += [f"COMMITLINES WARN {p} adds {n} lines: a full log or a dataset? Commit its tail and a hash"
                 for n, p in top if n > 20000]
        rows.append(f"COMMITSIZE PASS {len(counted)} file(s), {total} added lines, none over {max_file_mb:g} MB"
                    + (f" (against {base})" if base else " (staged changes only: no base branch found; pass --base)"))
    rows.append(f">>> COMMITCHECK {'FAIL' if fail else 'PASS'}" + (f" (against {base})" if base else ""))
    return "\n".join(rows), (1 if fail else 0)


# ---------------------------------------------------------------- selftest

def selftest():
    import shutil
    import tempfile
    n = [0]

    def check(name, cond, detail=""):
        n[0] += 1
        if not cond:
            print(f"FAIL selftest case {n[0]} ({name}): {detail}")
            sys.exit(1)

    def refused(fn, *a, **k):
        try:
            fn(*a, **k)
        except Refused as e:
            return str(e)
        return None

    def rd(p):
        with open(p, encoding="utf-8") as fh:
            return fh.read()

    t0 = parse_utc("2026-11-09T01:28Z")
    td = tempfile.mkdtemp()
    try:
        # time
        check("iso", parse_utc("2026-11-09T01:28:33Z") == t0.replace(second=33))
        check("iso offset", parse_utc("2026-11-09T01:28:00+00:00") == t0)
        check("date -u", parse_utc("Mon Nov  9 01:28:33 UTC 2026") == t0.replace(second=33))
        check("date -u, 12-hour locale", parse_utc("Mon 09 Nov 2026 01:28:33 AM UTC") == t0.replace(second=33))
        check("date -u, day-first locale", parse_utc("Mon  9 Nov 2026 01:28:33 UTC") == t0.replace(second=33))
        check("space-separated with UTC", parse_utc("2026-11-09 01:28:33 UTC") == t0.replace(second=33))
        check("bad time refused", refused(parse_utc, "soon") is not None)
        due, given, note = return_by(t0, 45)
        check("box from the clock", fmt_utc(due) == "2026-11-09T02:13Z" and given == 45 and not note)
        check("box over 60 refused", "split the task" in (refused(return_by, t0, 61) or ""))
        check("box 60 allowed", return_by(t0, 60)[1] == 60)
        due, given, note = return_by(t0, 60, parse_utc("2026-11-09T00:00Z"), 150)
        check("ceiling cuts the box", fmt_utc(due) == "2026-11-09T02:10Z" and given == 42 and "cut" in note, note)
        check("no room refused", "no room" in (refused(return_by, t0, 30, parse_utc("2026-11-08T23:05Z"), 150) or ""))
        # the time left as the <runtime_status> note gives it (it wins over a turn start)
        due, given, note = return_by(t0, 60, time_left_s=50 * 60)
        check("time left cuts the box", fmt_utc(due) == "2026-11-09T01:58Z" and given == 30 and "cut" in note, note)
        check("time left wins over the turn start",
              return_by(t0, 60, parse_utc("2026-11-08T23:05Z"), 150, 7200)[1] == 60)
        check("unlimited: no cut", return_by(t0, 60, time_left_s=parse_time_left("unlimited")) == (t0 + timedelta(minutes=60), 60, ""))
        check("no room by time left refused", "no room" in (refused(return_by, t0, 30, None, 150, 25 * 60) or ""))
        check("time left as the note prints it", parse_time_left("5234.0 seconds") == 5234.0 and parse_time_left(" 90 ") == 90.0)
        check("unavailable refused", "--turn-start" in (refused(parse_time_left, "unavailable (no host wait deadline)") or ""))

        # a fresh board
        b = os.path.join(td, "s", "tasks.md")
        out = cmd_open(b, "T01", "architect", 40, phase="PLAN", goal="plan", now=t0)
        text = rd(b)
        check("fresh board created", INSTR_HEAD in text and QUEST_HEAD in text and "| id | phase |" in text, text)
        check("row running", "| T01 | PLAN | architect | plan |  | running (return by 2026-11-09T02:08Z) |" in text, text)
        check("brief lines", out.startswith("TASK T01 (lane architect, phase PLAN)\nTime box:    return by "
                                            "2026-11-09T02:08Z (40 min"), out)
        check("no instructions yet", "(none recorded)" in out, out)
        cmd_open(b, "T01", "architect", 30, now=t0)
        rows = [l for l in rd(b).splitlines() if l.startswith("| T01 ")]
        check("reopen updates, no duplicate", len(rows) == 1 and "01:58Z" in rows[0] and "| plan |" in rows[0], rows)
        check("close", "T01 done" in cmd_close(b, "T01", "done", outputs="run_manifest.json plan.*"))
        check("closed row", "| done | run_manifest.json plan.* |" in rd(b), rd(b))
        check("close unknown refused", refused(cmd_close, b, "T99", "done") is not None)

        # instructions, questions, answers
        cmd_instruction(b, "PI", "https://x/1", "one optimizer stretch only\ndo NOT run any bound-widening episode",
                        supersedes="you may widen that bound once more", now=t0)
        cmd_instruction(b, "PI", "https://x/2", "go ahead", now=t0)
        text = rd(b)
        check("I1 verbatim, multi-line kept in one item",
              '- I1 2026-11-09T01:28Z PI (https://x/1): "one optimizer stretch only\n  do NOT run any '
              'bound-widening episode" — supersedes: "you may widen that bound once more"' in text, text)
        check("I2 after I1, both above the questions",
              text.index("- I1 ") < text.index("- I2 ") < text.index(QUEST_HEAD), text)
        cmd_ask(b, "PI", "https://x/3", "widen sigmaNut?", now=t0)
        check("Q1 open", '- Q1 2026-11-09T01:28Z to PI (https://x/3): "widen sigmaNut?" — OPEN' in rd(b))
        out = cmd_show(b)
        check("show lists the open question", "widen sigmaNut?" in out, out)
        check("show hides a done task", "T01" not in out.split("Tasks not done:")[1], out)
        cmd_answer(b, "Q1", "https://x/4", "no, keep the bounds", now=t0)
        text = rd(b)
        check("Q1 answered", "— answered 2026-11-09T01:28Z (https://x/4)" in text and OPEN_MARK not in text, text)
        check("the answer becomes I3 and carries its question",
              '- I3 2026-11-09T01:28Z PI (https://x/4), answer to Q1 "widen sigmaNut?": "no, keep the bounds"' in text,
              text)
        check("answer twice refused", refused(cmd_answer, b, "Q1", "l", "t") is not None)
        check("show: no open question", "Open questions:\n  (none)" in cmd_show(b))
        out = cmd_open(b, "T14", "cfd_worker", 60, phase="OPTIMIZE", goal="bounds decision", now=t0)
        check("open prints every instruction", "I1 " in out and "bound-widening" in out and "I3 " in out, out)
        check("show lists the running task",
              "T14 [running (return by 2026-11-09T02:28Z)] lane cfd_worker" in cmd_show(b), cmd_show(b))
        sections = rd(b).split(QUEST_HEAD)
        check("instructions stay in their section", "- I3 " in sections[0] and "- I" not in sections[1], sections)

        # a continuation goes to the same member
        cmd_open(b, "T13b", "cfd_worker", 30, now=t0)
        out = cmd_open(b, "T15", "pehill_case", 30, continues="T13b", now=t0)
        check("continuation on another member warned", "WARN: T13b ran on cfd_worker" in out, out)
        out = cmd_open(b, "T16", "cfd_worker", 30, continues="T13b", now=t0)
        check("continuation on the same member quiet", "WARN" not in out, out)
        check("continuation depends on the old id", "| T16 |  | cfd_worker |  | T13b |" in rd(b))

        # a hand-written board (#265 shape: a title, a blank line inside the table, an escaped bar in a cell)
        h = os.path.join(td, "h", "tasks.md")
        os.makedirs(os.path.dirname(h))
        with open(h, "w", encoding="utf-8") as f:
            f.write("# Study tasks.md — x (Issue #265)\n\n"
                    "| id | phase | lane | goal | depends on | status | outputs / job ids | done-check |\n"
                    "|----|-------|------|------|------------|--------|--------------------|------------|\n"
                    "| T13b | OPTIMIZE | cfd_worker | NO bound-widening | T12 | partial | job 22081466 | a \\| b |\n"
                    "\n"
                    "| T14 | OPTIMIZE | cfd_worker | wrap | T13b | done | notes/T14.md | campaigncheck |\n")
        cmd_open(h, "T15", "cfd_analyst", 40, phase="ANALYZE", goal="compare", now=t0)
        hl = rd(h).splitlines()
        check("title kept", hl[0] == "# Study tasks.md — x (Issue #265)", hl)
        check("sections above the table", hl.index(INSTR_HEAD) < hl.index(QUEST_HEAD) <
              [i for i, l in enumerate(hl) if l.startswith("| id ")][0], hl)
        tbl = [l for l in hl if l.startswith("|")]
        check("blank line inside the table removed", len(tbl) == 5 and tbl[-1].startswith("| T15 "), tbl)
        check("escaped bar survives", "| a \\| b |" in "\n".join(hl), hl)
        check("cell bar round trip", split_cells(join_cells(["a|b", "c"])) == ["a|b", "c"])

        # an agent without a task table keeps instructions only
        o = os.path.join(td, "o", "tasks.md")
        cmd_instruction(o, "owner", "https://x/9", "use the official split only", now=t0)
        check("instruction on a missing board", "- I1 " in rd(o) and INSTR_HEAD in rd(o))
        check("show without a table", "Tasks not done:\n  (none)" in cmd_show(o))
        check("show before a board exists says so", "no board yet" in cmd_show(os.path.join(td, "none.md")))

        # a person's text holding a markdown table stays inside its item; a second table is not the board
        p = os.path.join(td, "p", "tasks.md")
        cmd_open(p, "T01", "w1", 30, now=t0)
        cmd_instruction(p, "PI", "https://x/5", "Use these bounds:\n| id | lo | hi |\n|---|---|---|\n| Cb1 | 0.1 | 0.2 |\n"
                        "and do NOT widen any bound.", now=t0)
        cmd_instruction(p, "PI", "https://x/6", "second", now=t0)
        cmd_ask(p, "PI", "https://x/7", "who answers?", now=t0)
        cmd_answer(p, "Q1", "https://x/8", "I do", now=t0, who="co-owner")
        out = cmd_open(p, "T02", "w1", 30, now=t0)
        check("a pasted table stays inside its instruction", "do NOT widen any bound" in out and "I2 " in out, out)
        text = rd(p)
        check("items keep their order", text.index("- I1 ") < text.index("- I2 ") < text.index("- I3 "), text)
        check("the task rows stay in the task table",
              [l.split("|")[1].strip() for l in text.splitlines() if l.startswith("| T0")] == ["T01", "T02"], text)
        check("close still finds T01", "T01 done" in cmd_close(p, "T01", "done"))
        check("an answer from someone else", "- I3 2026-11-09T01:28Z co-owner (https://x/8), answer to Q1" in rd(p),
              rd(p))
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("\n| job id | task | state |\n|---|---|---|\n| 22081466 | T02 | running |\n")
        cmd_open(p, "T03", "w2", 20, now=t0)
        text, live = rd(p), cmd_show(p).split("Tasks not done:")[1]
        check("a second table is not merged into the board", "| job id | task | state |" in text
              and "22081466" not in live and "T03" in live and "\n\n| job id |" in text, text)

        # commit check
        if shutil.which("git"):
            r, remote = os.path.join(td, "repo"), os.path.join(td, "remote.git")

            def g(*a):
                subprocess.run(["git", "-C", r] + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            os.makedirs(r)
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            g("init", "-q")
            g("config", "user.email", "t@t")
            g("config", "user.name", "t")
            open(os.path.join(r, "a.txt"), "w").write("x\n")
            g("add", "a.txt")
            g("commit", "-qm", "a")
            g("branch", "-M", "main")
            g("remote", "add", "origin", remote)
            g("push", "-qu", "origin", "main")
            out, rc = cmd_commit_check(r)
            check("nothing pending passes", rc == 0 and "COMMITSIZE PASS 0 file(s)" in out, out)
            open(os.path.join(r, "log.big"), "w").write("line\n" * 1200)
            g("add", "log.big")
            g("commit", "-qm", "log")
            out, rc = cmd_commit_check(r, max_added_lines=1000)
            check("an unpushed commit counts", rc == 1 and "COMMITLINES FAIL 1200 added lines" in out
                  and "log.big (+1200)" in out, out)
            out, rc = cmd_commit_check(r, max_added_lines=1000, allow=["log.big"])
            check("allow", rc == 0, out)
            g("push", "-q")
            with open(os.path.join(r, "mesh.bin"), "wb") as f:
                f.write(b"\0" * 2100000)
            g("add", "mesh.bin")
            out, rc = cmd_commit_check(r, max_file_mb=2)
            check("a staged big file fails",
                  rc == 1 and "COMMITSIZE FAIL 1 file(s) over 2 MB: mesh.bin (2.1 MB)" in out, out)
            check("a pushed commit does not count against its own upstream", "log.big" not in out, out)
            os.makedirs(os.path.join(r, "studies", "x"))
            out, rc = cmd_commit_check(os.path.join(r, "studies", "x"), max_file_mb=2)
            check("run from a subfolder, the whole repository counts", rc == 1 and "mesh.bin (2.1 MB)" in out, out)
            os.remove(os.path.join(r, "mesh.bin"))
            out, rc = cmd_commit_check(r, max_file_mb=2)
            check("a staged file deleted from the working tree still counts", rc == 1 and "mesh.bin" in out, out)
            g("reset", "-q", "--", "mesh.bin")
            g("remote", "set-head", "origin", "main")
            g("checkout", "-qb", "study")
            open(os.path.join(r, "big log.txt"), "w").write("line\n" * 700)
            g("add", "big log.txt")
            g("commit", "-qm", "study log")
            g("push", "-qu", "origin", "study")
            out, rc = cmd_commit_check(r, max_added_lines=500)
            check("a study branch is judged against the pull request's base, pushed or not",
                  rc == 1 and "big log.txt (+700)" in out and "origin/main" in out, out)
            g("rm", "-q", "big log.txt")
            g("commit", "-qm", "drop the log")
            out, rc = cmd_commit_check(r, max_added_lines=500)
            check("a removed bulk file no longer counts", rc == 0, out)
            open(os.path.join(r, "tail.log"), "w").write("tail\n")
            g("add", "tail.log")
            g("commit", "-qm", "a log tail")
            with open(os.path.join(r, "tail.log"), "wb") as fh:
                fh.write(b"\0" * 2100000)
            out, rc = cmd_commit_check(r, max_file_mb=2)
            check("a file grown after its commit, not staged, does not count", rc == 0, out)
            g("checkout", "-q", "--", "tail.log")
            check("not a checkout refused", refused(cmd_commit_check, td) is not None)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print(f"PASS selftest: board agrees with all {n[0]} known-answer cases")


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="board.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("open")
    p.add_argument("board")
    p.add_argument("id")
    p.add_argument("--member", required=True)
    p.add_argument("--box", type=int, required=True)
    for opt in ("--phase", "--goal", "--depends", "--done-check", "--continues", "--turn-start"):
        p.add_argument(opt)
    p.add_argument("--turn-minutes", type=int, default=150)
    p.add_argument("--time-left")
    p = sub.add_parser("close")
    for arg in ("board", "id", "status"):
        p.add_argument(arg)
    p.add_argument("--outputs")
    def text_args(p):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--text")
        g.add_argument("--text-file", help="a file holding the text verbatim, or - for standard input (use a quoted "
                                            "here-document, <<'EOF', so quotes and $ stay as written)")
    p = sub.add_parser("instruction")
    p.add_argument("board")
    p.add_argument("--from", dest="who", required=True)
    p.add_argument("--link", required=True)
    text_args(p)
    p.add_argument("--supersedes")
    p = sub.add_parser("ask")
    p.add_argument("board")
    p.add_argument("--to", dest="who", required=True)
    p.add_argument("--link", required=True)
    text_args(p)
    p = sub.add_parser("answer")
    p.add_argument("board")
    p.add_argument("qid")
    p.add_argument("--link", required=True)
    p.add_argument("--from", dest="who", help="who replied, when it is not the person asked")
    text_args(p)
    p = sub.add_parser("show")
    p.add_argument("board")
    p = sub.add_parser("commit-check")
    p.add_argument("repo")
    p.add_argument("--base")
    p.add_argument("--max-file-mb", type=float, default=5.0)
    p.add_argument("--max-added-lines", type=int, default=100000)
    p.add_argument("--allow", action="append", default=[])
    sub.add_parser("selftest")
    a = ap.parse_args(argv)
    if (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") != "utf8" and hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
    try:
        if getattr(a, "text_file", None):
            if a.text_file == "-":
                a.text = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8").read()
            else:
                with open(a.text_file, encoding="utf-8") as fh:
                    a.text = fh.read()
        if a.cmd == "open":
            print(cmd_open(a.board, a.id, a.member, a.box, a.phase, a.goal, a.depends, a.done_check, a.continues,
                           a.turn_start, a.turn_minutes, time_left=a.time_left))
        elif a.cmd == "close":
            print(cmd_close(a.board, a.id, a.status, a.outputs))
        elif a.cmd == "instruction":
            print(cmd_instruction(a.board, a.who, a.link, a.text, a.supersedes))
        elif a.cmd == "ask":
            print(cmd_ask(a.board, a.who, a.link, a.text))
        elif a.cmd == "answer":
            print(cmd_answer(a.board, a.qid, a.link, a.text, who=a.who))
        elif a.cmd == "show":
            print(cmd_show(a.board))
        elif a.cmd == "commit-check":
            out, rc = cmd_commit_check(a.repo, a.base, a.max_file_mb, a.max_added_lines, a.allow)
            print(out)
            return rc
        elif a.cmd == "selftest":
            selftest()
        else:
            ap.print_help()
            return 2
    except Refused as e:
        print(f"REFUSED: {e}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
