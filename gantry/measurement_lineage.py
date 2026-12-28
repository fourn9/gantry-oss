"""Bounded directed history. No all-pairs ancestor table or guessed merge winner."""
from collections import defaultdict, deque

from .model import Fault

MAX_VISITS = 100_000
MAX_LINKS = 16_384


class History:
    def __init__(self, target):
        self.target = target
        self.parents = {}
        self.children = defaultdict(list)
        self.remaining = MAX_VISITS
        self.partial = False

    def read(self, states, session, authorize, limit):
        todo = deque([self.target])
        links = 0
        while todo:
            sid = todo.popleft()
            if sid in self.parents:
                continue
            state = states.get(sid)
            if not state or len(self.parents) >= limit or state['session_id'] != session:
                self.partial = True
                return
            try:
                authorize(state)
            except (Fault, KeyError):
                self.partial = True
                return
            parents = state['parents']
            links += len(parents)
            if links > MAX_LINKS:
                self.partial = True
                return
            self.parents[sid] = parents
            for parent in parents:
                self.children[parent].append(sid)
                todo.append(parent)
        # A malformed graph cannot support any assertion about recency.
        remaining = {sid: len(self.children[sid]) for sid in self.parents}
        tips = [sid for sid, n in remaining.items() if n == 0]
        while tips:
            for parent in self.parents[tips.pop()]:
                remaining[parent] -= 1
                if not remaining[parent]:
                    tips.append(parent)
        self.partial = any(remaining.values())

    def _walk(self, starts, edges):
        # All roots start at distance 1. Only a *strict* ancestor is superseded.
        todo = [sid for root in starts for sid in edges.get(root, ())]
        seen = set()
        while todo:
            self.remaining -= 1
            if self.remaining < 0:
                self.partial = True
                return
            sid = todo.pop()
            if sid not in seen:
                seen.add(sid)
                yield sid
                todo.extend(edges.get(sid, ()))

    def frontier(self, versions):
        if len(versions) == 1:
            return list(versions)
        superseded = set(self._walk(versions, self.parents))
        return [sid for sid in versions if sid not in superseded]

    def intermediates(self, source):
        # Every visited child lies on a path from source to the selected target.
        return (sid for sid in self._walk([source], self.children) if sid != self.target)

    def records(self, con, limit):
        ids = list(self.parents)
        rows = []
        for i in range(0, len(ids), 128):
            batch = ids[i:i+128]
            marks = ','.join('?' for _ in batch)
            rows.extend(con.execute(
                "SELECT id FROM records WHERE collection='runner_measurements' "
                f"AND state_id IN ({marks}) ORDER BY state_id,created_seq DESC,id DESC LIMIT ?",
                (*batch, limit + 1 - len(rows))))
            if len(rows) > limit:
                self.partial = True
                return rows[:limit]
        return rows
