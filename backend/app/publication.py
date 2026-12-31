"""Durable MQTT delivery for accepted readings."""

import threading
import time
from datetime import UTC, datetime
from decimal import ROUND_UP, Decimal

from . import mqtt
from .flow import current_flow, supported
from .mqtt import outdated
from .store import Store, now

# Home Assistant only gets the readings of a virtual camera after somebody allowed it.
AUDIBLE = "m.device_id NOT IN (SELECT device_id FROM virtual_cameras WHERE publish=0)"


class Publications:
    def __init__(self, store: Store, broker=mqtt):
        self.store = store
        self.broker = broker
        self.lock = threading.Lock()
        self.sent_flows = {}
        self.withdrawn = {}
        self.flow_retry_at = 0.0
        self.withdraw_retry_at = 0.0
        self.remove_retry_at = 0.0

    def test_state(self, ident):
        """Tell whether this is the meter of a virtual camera and whether it is published."""
        row = self.store.one(
            "SELECT v.publish FROM meters m JOIN virtual_cameras v ON v.device_id=m.device_id "
            "WHERE m.id=?",
            (ident,),
        )
        return row and ("published" if row["publish"] else "silent")

    def announce(self, meter):
        """Decide under the lock, right before each message, whether it may be sent."""
        with self.store.lock:
            test = self.test_state(meter["id"])
            if test == "silent" or not self.store.one(
                "SELECT 1 FROM meters WHERE id=?", (meter["id"],)
            ):
                return False
            if test:
                meter["test"] = True
                # Remember the sensors before they exist, so that they can always be removed.
                self.store.execute("INSERT OR IGNORE INTO test_sensors VALUES(?)", (meter["id"],))
        return True

    def remove_test_sensors(self):
        """Remove the sensors of virtual cameras that are gone or not published anymore."""
        if time.time() < self.remove_retry_at:
            return
        unwanted = self.store.rows(
            "SELECT t.meter_id FROM test_sensors t LEFT JOIN meters m ON m.id=t.meter_id "
            "LEFT JOIN virtual_cameras v ON v.device_id=m.device_id "
            "WHERE coalesce(v.publish,0)=0"
        )
        if not unwanted or not self.broker.configured():
            return
        for row in unwanted:
            ident = row["meter_id"]
            with self.lock:
                if self.test_state(ident) == "published":
                    continue
                # If it is published again later, everything is new for the broker. Forget it
                # first, because the connection may break after some of the messages.
                self.sent_flows.pop(ident, None)
                self.withdrawn.pop(ident, None)
                self.store.execute(
                    "DELETE FROM publications WHERE event_id IN "
                    "(SELECT id FROM baseline_events WHERE meter_id=?)",
                    (ident,),
                )
                try:
                    if self.broker.remove(ident) is False:
                        return
                except Exception:
                    self.remove_retry_at = time.time() + 60
                    raise
                self.store.execute("DELETE FROM test_sensors WHERE meter_id=?", (ident,))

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
            self.sent_flows.clear()
            self.withdrawn.clear()
            self.flow_retry_at = 0.0
            self.withdraw_retry_at = 0.0
            self.remove_retry_at = 0.0
            self.store.execute(
                "UPDATE publications SET state='pending',attempts=0,retry_at=0,updated_at=? "
                "WHERE event_id IN (SELECT b.id FROM meters m JOIN baseline_events b "
                "ON b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=m.id) "
                f"WHERE {AUDIBLE})",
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
            f"WHERE (p.event_id IS NULL OR p.state='superseded') AND {AUDIBLE} "
            "ON CONFLICT(event_id) DO UPDATE SET state='pending',attempts=0,"
            "retry_at=0,updated_at=excluded.updated_at",
            (now(),),
        )
        for row in self.store.rows(
            "SELECT p.event_id FROM publications p JOIN baseline_events b ON b.id=p.event_id "
            f"JOIN meters m ON m.id=b.meter_id AND {AUDIBLE} "
            "WHERE p.state IN ('pending','failed') AND p.retry_at<=? "
            "AND b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=b.meter_id) "
            "ORDER BY p.retry_at,b.rowid LIMIT 8",
            (time.time(),),
        ):
            self.deliver(row["event_id"])

    def send_flows(self):
        """Send each new flow once. A missed one is outdated and never repeated."""
        if not self.broker.configured() or time.time() < self.flow_retry_at:
            return
        for meter in self.store.rows(
            "SELECT id,name,quantity,unit,interval_seconds FROM meters m "
            f"WHERE baseline_value IS NOT NULL AND {AUDIBLE}"
        ):
            if not supported(meter["quantity"]):
                continue
            flow = current_flow(self.store, meter["id"], datetime.now(UTC))
            state = (meter["name"], meter["interval_seconds"], flow)
            if self.sent_flows.get(meter["id"]) == state:
                continue
            with self.lock:
                if not self.announce(meter):
                    continue
                try:
                    if self.broker.publish_flow(meter, flow) is False:
                        return
                except Exception:
                    # Leave the broker alone for a while, as after a failed reading.
                    self.flow_retry_at = time.time() + 60
                    raise
                self.sent_flows[meter["id"]] = state

    def withdraw_outdated(self):
        """Replace the kept message of a gauge once its value is too old.

        A longer interval can make the value valid again, which then returns.
        """
        if time.time() < self.withdraw_retry_at:
            return
        due = [
            meter
            for meter in self.store.rows(
                "SELECT id,name,quantity,unit,interval_seconds,baseline_value,baseline_at "
                "FROM meters m WHERE quantity='gauge' AND baseline_value IS NOT NULL "
                f"AND {AUDIBLE}"
            )
            if outdated(meter) != (self.withdrawn.get(meter["id"]) == meter["baseline_at"])
        ]
        if not due or not self.broker.configured():
            return
        for meter in due:
            with self.lock:
                if not self.announce(meter):
                    continue
                try:
                    if self.broker.publish(meter) is False:
                        return
                except Exception:
                    # Leave the broker alone for a while, as after a failed reading.
                    self.withdraw_retry_at = time.time() + 60
                    raise
                if outdated(meter):
                    self.withdrawn[meter["id"]] = meter["baseline_at"]
                else:
                    self.withdrawn.pop(meter["id"], None)

    def next_step(self, ident, target):
        """Home Assistant takes a drop of more than 10% for a new meter and counts its whole value.

        A corrected reading that is much lower is therefore reached in smaller steps.
        """
        descent = self.store.one("SELECT value FROM descents WHERE meter_id=?", (ident,))
        if not descent:
            return target
        last = Decimal(descent["value"])
        step = (last * Decimal("0.92")).quantize(Decimal(target), ROUND_UP)
        # A very small value cannot become lower by less than 10%.
        return format(step, "f") if Decimal(target) < step < last else target

    def stepped(self, ident, sent, target):
        """Remember the step that was sent. Return whether there are more to come."""
        if sent != target:
            self.store.execute("UPDATE descents SET value=? WHERE meter_id=?", (sent, ident))
            return True
        self.store.execute("DELETE FROM descents WHERE meter_id=?", (ident,))
        return False

    def deliver(self, event):
        with self.lock:
            row = self.store.one(
                "SELECT m.id,m.name,m.quantity,m.unit,m.interval_seconds,"
                "b.value AS baseline_value,"
                "COALESCE(x.last_at,b.created_at) AS baseline_at,p.attempts FROM publications p "
                "JOIN baseline_events b ON b.id=p.event_id JOIN meters m ON m.id=b.meter_id "
                "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
                "WHERE p.event_id=? AND p.state IN ('pending','failed') AND p.retry_at<=? "
                "AND b.rowid=(SELECT max(rowid) FROM baseline_events WHERE meter_id=m.id)",
                (event, time.time()),
            )
            if not row or not self.announce(row):
                return
            attempts = row.pop("attempts") + 1
            target = row["baseline_value"]
            try:
                row["baseline_value"] = self.next_step(row["id"], target)
                if self.broker.publish(row) is False:
                    raise RuntimeError("MQTT delivery was skipped")
                if self.stepped(row["id"], row["baseline_value"], target):
                    return
                state = "sent"
            except Exception:
                state = "failed" if attempts >= 6 else "pending"
            retry_at = time.time() + min(300, 10 * 2 ** min(5, attempts - 1))
            self.store.execute(
                "UPDATE publications SET attempts=?,state=?,retry_at=?,updated_at=? "
                "WHERE event_id=? AND state IN ('pending','failed') AND NOT EXISTS("
                "SELECT 1 FROM reading_confirmations WHERE event_id=? AND last_at>?)",
                (attempts, state, retry_at, now(), event, event, row["baseline_at"]),
            )
            if state == "sent":
                self.store.execute(
                    "DELETE FROM publications WHERE event_id<>? AND event_id IN "
                    "(SELECT p.event_id FROM publications p CROSS JOIN baseline_events b "
                    "ON b.id=p.event_id WHERE b.meter_id=?)",
                    (event, row["id"]),
                )
