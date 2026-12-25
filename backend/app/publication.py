"""Durable MQTT delivery for accepted readings."""

import threading
import time

from . import mqtt
from .store import Store, now


class Publications:
    def __init__(self, store: Store, broker=mqtt):
        self.store = store
        self.broker = broker
        self.lock = threading.Lock()

    def latest(self, ident):
        return self.store.one(
            "SELECT b.id,p.state,p.attempts,p.updated_at FROM baseline_events b "
            "LEFT JOIN publications p ON b.id=p.event_id AND p.state<>'superseded' "
            "WHERE b.meter_id=? "
            "ORDER BY b.rowid DESC LIMIT 1",
            (ident,),
        )

    def last_delivery(self, ident):
        return self.store.one(
            "SELECT p.event_id,p.state,p.attempts,p.updated_at FROM publications p "
            "JOIN baseline_events b ON b.id=p.event_id WHERE b.meter_id=? "
            "AND p.state IN ('pending','sent','failed') ORDER BY b.rowid DESC LIMIT 1",
            (ident,),
        )

    def request(self, ident, expected):
        with self.store.lock:
            current = self.latest(ident)
            if not current or expected and expected != current["id"]:
                raise ValueError("Confirm the latest reading before publishing.")
            event = current["id"]
            self.store.execute(
                "INSERT INTO publications VALUES(?, 'pending',0,0,?) "
                "ON CONFLICT(event_id) DO UPDATE SET state='pending',attempts=0,"
                "retry_at=0,updated_at=excluded.updated_at",
                (event, now()),
            )
        self.deliver(event)

    def refresh(self):
        """Queue the latest accepted readings for the new broker configuration."""
        with self.lock:
            self.store.execute(
                "UPDATE publications SET state='pending',attempts=0,retry_at=0,updated_at=? "
                "WHERE event_id IN (SELECT b.id FROM meters m JOIN baseline_events b "
                "ON b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=m.id))",
                (now(),),
            )

    def retry(self):
        if not self.broker.configured():
            return
        self.store.execute(
            "INSERT INTO publications "
            "SELECT b.id,'pending',0,0,? FROM meters m JOIN baseline_events b "
            "ON b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=m.id) "
            "LEFT JOIN publications p ON p.event_id=b.id "
            "WHERE p.event_id IS NULL OR p.state='superseded' "
            "ON CONFLICT(event_id) DO UPDATE SET state='pending',attempts=0,"
            "retry_at=0,updated_at=excluded.updated_at",
            (now(),),
        )
        for row in self.store.rows(
            "SELECT p.event_id FROM publications p JOIN baseline_events b ON b.id=p.event_id "
            "WHERE p.state IN ('pending','failed') AND p.retry_at<=? "
            "AND b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=b.meter_id) "
            "ORDER BY p.retry_at,b.rowid LIMIT 8",
            (time.time(),),
        ):
            self.deliver(row["event_id"])

    def deliver(self, event):
        with self.lock:
            row = self.store.one(
                "SELECT m.id,m.name,m.quantity,m.unit,b.value AS baseline_value,"
                "b.created_at AS baseline_at,p.attempts FROM publications p "
                "JOIN baseline_events b ON b.id=p.event_id JOIN meters m ON m.id=b.meter_id "
                "WHERE p.event_id=? AND p.state IN ('pending','failed') AND p.retry_at<=? "
                "AND b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=m.id)",
                (event, time.time()),
            )
            if not row:
                return
            attempts = row.pop("attempts") + 1
            try:
                if self.broker.publish(row) is False:
                    raise RuntimeError("MQTT delivery was skipped")
                state = "sent"
            except Exception:
                state = "failed" if attempts >= 6 else "pending"
            retry_at = time.time() + min(300, 10 * 2 ** min(5, attempts - 1))
            self.store.execute(
                "UPDATE publications SET attempts=?,state=?,retry_at=?,updated_at=? "
                "WHERE event_id=? AND state IN ('pending','failed')",
                (attempts, state, retry_at, now(), event),
            )
