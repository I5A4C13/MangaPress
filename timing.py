"""Fixed work weights keep the bar monotonic. Elapsed samples refine ETA by job type."""
from collections import Counter
from pathlib import Path
from time import monotonic


def predict(row, smooth):
    if row.get("rename_from"):
        return "rename", .02
    if row["kind"] == "book":
        if row["output"].lower().endswith(".cbz"):
            return "archive", .04 + row["bytes"] / 160e6 + .003 * row["count"]
        return "pdf", .06 + .005 * row["count"] + row["pixels"] * (4 if smooth else 1) / 14e6
    info = row["info"]
    size = row["stamp"][0]
    if row["action"] == "copy":
        return "copy", .02 + size / 230e6
    seconds = max(0, info.get("seconds", 0))
    if row["action"] == "remux":
        return "remux", .15 + size / 140e6 + seconds * .02
    frames = info.get("frames") or (seconds * 30 if seconds else max(30, size / 30000))
    pixels = min(3840 * 2160, info["width"] * info["height"])
    return ("animation" if info.get("animation") else "video"), .16 + frames * pixels / 105e6


class Batch:
    def __init__(self, rows, emit, clock=monotonic):
        self.emit, self.clock = emit, clock
        self.future = Counter()
        self.cost = Counter()
        self.actual = Counter()
        for row in rows:
            if row:
                self.future[row["category"]] += row["estimate"]
        self.total = sum(self.future.values()) or 1
        self.count = len(rows)
        self.completed = self.last = 0

    def start(self, index, row):
        self.index = index
        self.name = Path(row["output"]).name
        self.kind = row["category"]
        self.weight = row["estimate"]
        self.future[self.kind] -= self.weight
        self.start_time = self.clock()
        self.last = self.start_time - 1
        self.fraction = 0
        self.update(0, "Starting")

    def update(self, fraction, stage):
        now = self.clock()
        if now - self.last < .12:
            return
        self.last = now
        self.fraction = max(self.fraction, min(.995, fraction))
        part = self.fraction * self.weight
        # A short prior damps startup overhead. Ignore early encoder buffering.
        cost, actual = self.cost[self.kind], self.actual[self.kind]
        if self.fraction >= .05 and now - self.start_time >= .3:
            cost += part
            actual += now - self.start_time
        rate = (.35 + actual) / (.35 + cost)
        remaining = (self.weight - part) * rate
        for kind, amount in self.future.items():
            pace = rate if kind == self.kind else (.35 + self.actual[kind]) / (.35 + self.cost[kind])
            remaining += max(0, amount) * pace
        self.emit(dict(text=f"{self.index} of {self.count}   ·   {stage}   ·   {self.name}",
                       percent=min(99.9, 100 * (self.completed + part) / self.total),
                       remaining=remaining))

    def finish(self, success):
        self.completed += self.weight
        if success:
            self.cost[self.kind] += self.weight
            self.actual[self.kind] += self.clock() - self.start_time
