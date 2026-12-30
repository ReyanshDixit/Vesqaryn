"""Execute one committed batch. Workers never decide task state."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

from target import dispatch


def execute_batch(store, key, steps, operations, deadline):
    cancel = threading.Event()

    def check():
        with store.tx() as db:
            current = store.get(db,key)
        if (current["state"] != "ready" or current["active"] != operations
                or time.monotonic() >= deadline):
            cancel.set()

    def worker(step):
        check()
        if cancel.is_set():
            raise InterruptedError
        return dispatch(step,store.cfg,cancel,store.db,operation_id=operations[step["id"]])

    with ThreadPoolExecutor(max_workers=len(steps),thread_name_prefix="vesq") as pool:
        futures = [pool.submit(worker,s) for s in steps]
        try:
            while wait(futures,timeout=.1).not_done:
                check()
        finally:
            if any(not f.done() for f in futures):
                cancel.set()
    return futures,cancel.is_set() or time.monotonic() >= deadline
