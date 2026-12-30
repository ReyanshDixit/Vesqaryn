"""Operator-only provider selection. No secrets in config, arguments or output."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from planner import DEFAULT, nvidia, require


def register(commands):
    cli = commands.add_parser("provider",help="select a trusted inference profile")
    actions = cli.add_subparsers(dest="provider_action",required=True)
    actions.add_parser("list")
    actions.add_parser("test",help="send one inference request (provider fees may apply)")
    actions.add_parser("use").add_argument("alias")
    for name in ("local","nvidia"):
        sub = actions.add_parser(name,help="replace this profile and select it")
        sub.add_argument("model",help="model identifier only, never a key")
        sub.add_argument("--vision",action="store_true")


def describe(alias, models):
    profiles = {}
    for name,p in models.items():
        require(isinstance(p,dict) and isinstance(p.get("model"),str),"invalid model entry")
        key = p.get("key_env")
        require(key is None or isinstance(key,str),"invalid key environment name")
        profiles[name] = dict(model=p["model"],vision=p.get("vision") is True,
                              key_present=bool(os.getenv(key,"").strip()) if key else None)
    return dict(alias=alias,models=profiles)


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,
                                     delete_on_close=False) as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
        f.close()
        os.replace(f.name,path)


def handle(a,home,cfg):
    action = a.provider_action
    if action=="test":
        from planner import probe
        return probe(cfg)
    if action=="list":
        return describe(cfg["alias"],cfg["models"])
    home = Path(home)
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(not home.is_symlink(),"private directory required")
    if os.name=="posix":
        require(home.stat().st_uid==os.getuid() and not home.stat().st_mode & 0o077,
                "private directory required")
    path = home/"config.json"
    # Serialize profile writers with the same store lock as journal transactions.
    with closing(sqlite3.connect(home/"tasks.sqlite",timeout=5)) as db:
        db.execute("BEGIN IMMEDIATE")
        require(not path.is_symlink(),"refusing symlinked config")
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        models = data.setdefault("models",dict(DEFAULT["models"]))
        require(isinstance(models,dict),"invalid models config")
        if action=="use":
            require(a.alias in models,"unknown provider alias")
            alias = a.alias
        else:
            require(action in ("local","nvidia"),"unknown provider")
            require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._:/+-]{0,255}",a.model)
                    and not a.model.lower().startswith(("nvapi-","sk-")),"invalid model identifier")
            alias = action
            p = nvidia(a.model) if alias=="nvidia" else {
                "base":"http://127.0.0.1:11434/v1","model":a.model}
            models[alias] = dict(p,vision=a.vision)
        data["alias"] = alias
        status = describe(alias,models)
        save(path,data)
        db.commit()
        return status
