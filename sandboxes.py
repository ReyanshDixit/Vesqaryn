"""Named private state stores. No VM, process, filesystem or network isolation."""
from pathlib import Path
import re
import time

from journal import Journal, private_home
from planner import require


def register(commands):
    sandbox = commands.add_parser("sandbox", help="manage private task stores")
    actions = sandbox.add_subparsers(dest="sandbox_action", required=True)
    actions.add_parser("list")
    for action in ("create", "status", "archive"):
        actions.add_parser(action).add_argument("name")


def _name(name):
    require(isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_-]{0,47}", name)
            and not re.fullmatch("default|con|prn|aux|nul|com[0-9]|lpt[0-9]", name),
            "invalid or reserved sandbox name")


def _plain(path):
    require(not path.is_symlink() and not path.is_junction(), "linked paths are forbidden")


def _root(home):
    home = Path(home)
    require(private_home(home), "private home required")
    root = home / "sandboxes"
    _plain(root)
    require(private_home(root), "private sandbox root required")
    return root


def _open(root, name, cfg):
    _name(name)
    path = root / name
    _plain(path)
    require(path.is_dir(), "unknown sandbox")
    for item in path.iterdir():
        _plain(item)
        require(item.is_file() and item.stat().st_nlink == 1, "invalid sandbox file")
    require((path / "tasks.sqlite").is_file(), "incomplete sandbox")
    return Journal(path, cfg, lock_root=root.parent)


def _status(c, name):
    row = c.execute("SELECT created, archived FROM sandbox WHERE name=?", (name,)).fetchone()
    require(row, "sandbox identity mismatch")
    counts = dict(c.execute("SELECT json_extract(body,'$.state'), count(*) FROM tasks GROUP BY 1"))
    return dict(name=name, isolation="journal-only", created=row[0], archived=row[1],
                state="active" if row[1] is None else "archived", tasks=counts)


def resolve(home, name, *, inspect_only=False):
    if name is None:
        return Path(home)
    j = _open(_root(home), name, {})
    with j.tx() as c:
        require(_status(c, name)["state"] == "active" or inspect_only, "sandbox archived")
    return j.db.parent


def _create(root, name, cfg):
    _name(name)
    path = root / name
    _plain(path)
    require(not path.exists(), "sandbox name already reserved")
    j = Journal(path, cfg)
    with j.tx() as c:
        c.execute("CREATE TABLE sandbox(name TEXT PRIMARY KEY, created REAL, archived REAL)")
        c.execute("INSERT INTO sandbox VALUES (?, ?, NULL)", (name, time.time()))
        return _status(c, name)


def _archive(j, name):
    with j.exclusive(), j.tx() as c:
        status = _status(c, name)
        if status["state"] == "archived":
            return status
        require(set(status["tasks"]) <= {"stopped", "completed", "failed"},
                "finish or stop pending work before archiving")
        for key, in c.execute("SELECT id FROM tasks"):
            require(not j.get(c, key)["active"], "reconcile outstanding operations")
        # Writes from processes that resolved the directory before archive must fail too.
        for table in ("tasks", "notes", "events"):
            for event in ("INSERT", "UPDATE", "DELETE"):
                c.execute(f"""CREATE TRIGGER freeze_{table}_{event} BEFORE {event} ON {table}
                           BEGIN SELECT RAISE(ABORT,'sandbox archived'); END""")
        c.execute("UPDATE sandbox SET archived=?", (time.time(),))
        return _status(c, name)


def handle(a, home, cfg):
    root = _root(home)
    action = a.sandbox_action
    if action == "create":
        return _create(root, a.name, cfg)
    if action == "list":
        stores = []
        for path in sorted(root.iterdir()):
            j = _open(root, path.name, cfg)
            with j.tx() as c:
                stores.append(_status(c, path.name))
        return {"sandboxes": stores}
    j = _open(root, a.name, cfg)
    if action == "archive":
        return _archive(j, a.name)
    require(action == "status", "unknown sandbox command")
    with j.tx() as c:
        return _status(c, a.name)
