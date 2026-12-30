"""Operator inspection. Rendering never interpolates tool output or terminal escapes."""
import json
import os
import shutil
import sys
import time
from contextlib import contextmanager

from assessment import inspect_task
from planner import require


def snapshot(j,name,selected=0,limit=12):
    with j.tx() as c:
        count = c.execute("SELECT count(*) FROM tasks").fetchone()[0]
        selected = min(max(0,selected), max(0,count-1))
        offset = max(0,selected-limit+1)
        rows = list(c.execute("""SELECT id,json_extract(body,'$.state'),
            json_array_length(body,'$.done'),json_array_length(body,'$.plan')
            FROM tasks ORDER BY rowid DESC LIMIT ? OFFSET ?""",(limit,offset)))
        lines = [f"VESQARYN    /    {name}    /    {count} tasks",
                 "  TASK                              STATE          STEPS"]
        for i,(key,state,n,total) in enumerate(rows,offset):
            lines.append(f"{'>' if i==selected else ' '} {key}  {state:14} {n}/{total}")
        if rows:
            report = inspect_task(j.get(c,rows[selected-offset][0]))
            lines.append("  STEP                 CONTROLLER                EVIDENCE")
            for s in report["steps"][-8:]:
                action = s["kind"]+"."+s["op"]
                lines.append(f"  {s['step'][:18]:20} {action:25} {s['state']}")
        else:
            lines.append("  No tasks yet. Try execute info in another terminal.")
    lines.append("j/k select    p pause    r resume to ready    x then y stop    q quit")
    return selected, [json.dumps(line,ensure_ascii=True)[1:-1] for line in lines], (
        rows[selected-offset][0] if rows else None)


@contextmanager
def keys():
    if os.name=="nt":
        import msvcrt
        def read():
            for _ in range(10):
                if msvcrt.kbhit():
                    return msvcrt.getwch()
                time.sleep(.08)
            return ""
        yield read
    else:
        import select
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            yield lambda: os.read(fd,1).decode("ascii","ignore") if select.select([fd],[],[],.8)[0] else ""
        finally:
            termios.tcsetattr(fd,termios.TCSADRAIN,old)


def watch(j,name,once=False):
    if once:
        print("\n".join(snapshot(j,name)[1]))
        return
    require(sys.stdin.isatty() and sys.stdout.isatty(),"terminal required or use tui --once")
    selected,notice,pending = 0,"",None
    with keys() as read:
        while True:
            width,height = shutil.get_terminal_size()
            selected,lines,key = snapshot(j,name,selected,max(1,min(14,height-14)))
            if pending!=key:
                pending=None
            lines.append("Stop selected task? y confirms" if pending else notice)
            print("\033[H\033[2J"+"\n".join(line[:width-1] for line in lines),flush=True)
            ch = read()
            if not ch:
                continue
            if ch=="q":
                break
            act = {"p":"pause","r":"resume","y":"stop" if pending else None}.get(ch)
            pending = key if ch=="x" else None
            selected += (ch=="j")-(ch=="k")
            notice = ""
            if key and act:
                try:
                    j.control(key,act)
                    notice = "State updated"
                except ValueError:
                    notice = "Transition refused. Inspect task status."
