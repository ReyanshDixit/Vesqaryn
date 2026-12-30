# Named task stores

```sh
python3 v.py sandbox create research
python3 v.py --sandbox research execute info
python3 v.py --sandbox research list
python3 v.py sandbox status research
python3 v.py sandbox list
python3 v.py sandbox archive research
```

Omit --sandbox for the existing default journal. Use a lowercase ASCII name beginning with a letter and containing only letters, digits, hyphens or underscores, up to 48 characters. Reserved Windows device names and default are unavailable.

Each named store has a separate SQLite journal of notes, tasks, approvals and evidence under the private operator home. Configured providers, machine identity and target capabilities are shared. This separates task state only. It creates no VM, OS account, isolated network, private browser profile or filesystem security boundary. Use a trusted, single-user home. Do not allow concurrent external edits or untrusted local processes to modify its files.

Archive retains the store permanently in place. Finish or stop pending tasks and inspect any uncertain effects first. An archive transaction rejects unfinished tasks and active operations, then installs write guards for every task, event and note. Older journal handles cannot commit new tasks after archival. Status and list still show aggregate counts. The archived name stays reserved. Archived stores allow list, status, inspect, events, logs and result. Use recover on an active store after a crash to quarantine outstanding operations. Resolve any uncertain actions before archiving. No automatic deletion, restoration, encryption or recovery of external side effects is provided.

Run python3 -m unittest discover -s tests -p test_sandboxes.py -v to check traversal, symlinks, duplicate names, journal independence, pending work and stale handles.
