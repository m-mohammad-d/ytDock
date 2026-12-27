"""In-memory ordered queue of pending download identifiers.

The database stores the queue positions for persistence; this small pure class
owns ordering operations (enqueue, reorder, selection) and is independently
unit-tested. It contains no Qt or SQLAlchemy code.
"""

from __future__ import annotations

from collections.abc import Iterable


class QueueManager:
    def __init__(self, ids: Iterable[str] = ()) -> None:
        self._order: list[str] = []
        self.load(ids)

    def load(self, ids: Iterable[str]) -> None:
        seen: set[str] = set()
        order: list[str] = []
        for item in ids:
            if item not in seen:
                seen.add(item)
                order.append(item)
        self._order = order

    def __len__(self) -> int:
        return len(self._order)

    def __contains__(self, item_id: str) -> bool:
        return item_id in self._order

    def __iter__(self):
        return iter(tuple(self._order))

    def ids(self) -> list[str]:
        return list(self._order)

    def contains(self, item_id: str) -> bool:
        return item_id in self._order

    def position(self, item_id: str) -> int | None:
        """1-based position, or None when not queued."""

        try:
            return self._order.index(item_id) + 1
        except ValueError:
            return None

    def enqueue(self, item_id: str, *, front: bool = False) -> None:
        if item_id in self._order:
            return
        if front:
            self._order.insert(0, item_id)
        else:
            self._order.append(item_id)

    def enqueue_many(self, item_ids: Iterable[str], *, front: bool = False) -> None:
        new_ids: list[str] = []
        existing = set(self._order)
        for item_id in item_ids:
            if item_id not in existing:
                existing.add(item_id)
                new_ids.append(item_id)
        if front:
            self._order = new_ids + self._order
        else:
            self._order.extend(new_ids)

    def remove(self, item_id: str) -> bool:
        try:
            self._order.remove(item_id)
            return True
        except ValueError:
            return False

    def move_up(self, item_id: str) -> bool:
        index = self.position(item_id)
        if index is None or index <= 1:
            return False
        self._order[index - 2], self._order[index - 1] = self._order[index - 1], self._order[index - 2]
        return True

    def move_down(self, item_id: str) -> bool:
        index = self.position(item_id)
        if index is None or index >= len(self._order):
            return False
        self._order[index - 1], self._order[index] = self._order[index], self._order[index - 1]
        return True

    def move_to(self, item_ids: Iterable[str]) -> None:
        """Reorder queued items to match ``item_ids``; unknown ids are ignored."""

        known = set(self._order)
        new_order: list[str] = []
        for item_id in item_ids:
            if item_id in known and item_id not in new_order:
                new_order.append(item_id)
        for item_id in self._order:
            if item_id not in new_order:
                new_order.append(item_id)
        self._order = new_order

    def next_ready(self, blocked: set[str] | None = None) -> str | None:
        blocked = blocked or set()
        for item_id in self._order:
            if item_id not in blocked:
                return item_id
        return None

    def ready_ids(self, blocked: set[str] | None = None) -> list[str]:
        blocked = blocked or set()
        return [item_id for item_id in self._order if item_id not in blocked]
