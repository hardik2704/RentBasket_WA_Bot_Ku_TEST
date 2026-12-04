"""Memory store for tests and a Firestore store with the same methods.

Documents are flat rows. pay_events and pay_messages are insert-only.
Nothing in this module deletes a document.
"""

from __future__ import annotations

import copy
import logging
import re
import threading
import uuid
from typing import Any

from payment_agent.schema import APPEND_ONLY, PRIMARY_KEY, TABLES, SchemaError, clip

log = logging.getLogger(__name__)


class StoreError(RuntimeError):
    pass


def _event_doc_id(row: dict) -> str:
    key = row.get("dedupe_key") or row["event_id"]
    return re.sub(r"[/]", "_", str(key))[:700]


class MemoryStore:
    def __init__(self) -> None:
        self.tables: dict[str, dict[str, dict]] = {name: {} for name in TABLES}
        self._dedupe: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, table: str, key: str) -> dict | None:
        with self._lock:
            row = self.tables[table].get(key)
            return copy.deepcopy(row) if row else None

    def insert(self, table: str, row: dict) -> dict:
        saved = clip(table, row)
        pk = PRIMARY_KEY[table]
        if pk not in saved:
            raise SchemaError(f"{table} missing {pk}")
        with self._lock:
            if saved[pk] in self.tables[table]:
                raise StoreError(f"{table} {saved[pk]} already exists")
            if table == "pay_events" and saved.get("dedupe_key"):
                if saved["dedupe_key"] in self._dedupe:
                    raise StoreError("duplicate event")
                self._dedupe[saved["dedupe_key"]] = saved[pk]
            self.tables[table][saved[pk]] = saved
            return copy.deepcopy(saved)

    def update(self, table: str, key: str, fields: dict) -> dict:
        if table in APPEND_ONLY:
            raise StoreError(f"{table} is append-only")
        with self._lock:
            current = self.tables[table].get(key)
            if current is None:
                raise StoreError(f"{table} {key} not found")
            merged = clip(table, {**current, **fields})
            merged[PRIMARY_KEY[table]] = key
            self.tables[table][key] = merged
            return copy.deepcopy(merged)

    def find(self, table: str, **eq: Any) -> list[dict]:
        with self._lock:
            rows = []
            for row in self.tables[table].values():
                if all(row.get(k) == v for k, v in eq.items()):
                    rows.append(copy.deepcopy(row))
            return rows

    def due_schedules(self, now_iso: str, limit: int) -> list[dict]:
        with self._lock:
            rows = [
                copy.deepcopy(row)
                for row in self.tables["pay_schedules"].values()
                if row.get("status") == "pending" and str(row.get("scheduled_for") or "") <= now_iso
            ]
        rows.sort(key=lambda row: row["scheduled_for"])
        return rows[:limit]

    def stale_sending(self, older_than_iso: str, limit: int) -> list[dict]:
        with self._lock:
            rows = [
                copy.deepcopy(row)
                for row in self.tables["pay_schedules"].values()
                if row.get("status") == "sending" and str(row.get("claimed_at") or "") <= older_than_iso
            ]
        return rows[:limit]

    def claim_schedule(self, schedule_id: str, claimed_at: str) -> bool:
        with self._lock:
            row = self.tables["pay_schedules"].get(schedule_id)
            if not row or row.get("status") != "pending":
                return False
            row["status"] = "sending"
            row["claimed_at"] = claimed_at
            return True

    def append_event(self, row: dict) -> bool:
        try:
            self.insert("pay_events", row)
            return True
        except StoreError:
            return False

    def transition(self, table: str, key: str, field: str, allowed: set, fields: dict) -> dict | None:
        """Write fields only when the current value of field is one of allowed."""
        if table in APPEND_ONLY:
            raise StoreError(f"{table} is append-only")
        with self._lock:
            current = self.tables[table].get(key)
            if current is None or current.get(field) not in allowed:
                return None
            merged = clip(table, {**current, **fields})
            merged[PRIMARY_KEY[table]] = key
            self.tables[table][key] = merged
            return copy.deepcopy(merged)

    def ensure_customer(self, phone: str, name: str, now_iso: str) -> dict:
        """One customer per phone. The phone row is the lock."""
        with self._lock:
            lock = self.tables["pay_customer_phones"].get(phone)
            if lock:
                current = self.tables["pay_customers"].get(lock["customer_id"])
                if current:
                    if name and name != current.get("display_name"):
                        current["display_name"] = name
                        current["updated_at"] = now_iso
                    return copy.deepcopy(current)
            customer_id = str(uuid.uuid4())
            row = clip("pay_customers", {
                "customer_id": customer_id,
                "phone_e164": phone,
                "display_name": name,
                "opted_out": 0,
                "created_at": now_iso,
                "updated_at": now_iso,
            })
            self.tables["pay_customers"][customer_id] = row
            self.tables["pay_customer_phones"][phone] = clip("pay_customer_phones", {
                "phone_e164": phone,
                "customer_id": customer_id,
            })
            return copy.deepcopy(row)

    def create_bundle(self, customer: dict, invoice: dict, lines: list[dict],
                      schedules: list[dict], event: dict, order_ref: dict) -> str:
        """Insert a new invoice and its children.

        Returns created, duplicate_external, or duplicate_reference.
        """
        with self._lock:
            ref = invoice["external_ref"]
            if ref in self.tables["pay_invoice_refs"]:
                return "duplicate_external"
            # Validate outside the mutation by clipping first.
            saved_customer = clip("pay_customers", customer)
            saved_invoice = clip("pay_invoices", invoice)
            saved_lines = [clip("pay_invoice_lines", line) for line in lines]
            saved_schedules = [clip("pay_schedules", item) for item in schedules]
            saved_event = clip("pay_events", event)
            saved_ref = clip("pay_invoice_refs", {
                "external_ref": ref,
                "invoice_id": invoice["invoice_id"],
            })
            saved_order = clip("pay_order_refs", order_ref)
            taken_order = self.tables["pay_order_refs"].get(saved_order["reference_id"])
            if taken_order and taken_order.get("invoice_id") != invoice["invoice_id"]:
                return "duplicate_reference"
            existing = self.tables["pay_customers"].get(saved_customer["customer_id"])
            if existing:
                saved_customer["created_at"] = existing["created_at"]
                saved_customer["opted_out"] = existing["opted_out"]
            self.tables["pay_customers"][saved_customer["customer_id"]] = saved_customer
            self.tables["pay_invoices"][saved_invoice["invoice_id"]] = saved_invoice
            for line in saved_lines:
                self.tables["pay_invoice_lines"][line["line_id"]] = line
            for item in saved_schedules:
                self.tables["pay_schedules"][item["schedule_id"]] = item
            if saved_event.get("dedupe_key"):
                self._dedupe[saved_event["dedupe_key"]] = saved_event["event_id"]
            self.tables["pay_events"][saved_event["event_id"]] = saved_event
            self.tables["pay_invoice_refs"][ref] = saved_ref
            self.tables["pay_order_refs"][saved_order["reference_id"]] = saved_order
            return "created"

    def dump(self) -> dict[str, list[dict]]:
        with self._lock:
            return {
                table: [copy.deepcopy(row) for row in rows.values()]
                for table, rows in self.tables.items()
            }


def _ready(row: dict) -> dict:
    """Firestore rejects None. Absent keys are NULL in the MySQL dump."""
    return {key: value for key, value in row.items() if value is not None}


class FirestoreStore:
    """Same methods as MemoryStore, backed by one collection per table."""

    def __init__(self, db) -> None:
        self.db = db

    def get(self, table: str, key: str) -> dict | None:
        snap = self.db.collection(table).document(key).get()
        if not snap.exists:
            return None
        return snap.to_dict()

    def insert(self, table: str, row: dict) -> dict:
        saved = clip(table, row)
        pk = saved[PRIMARY_KEY[table]]
        ref = self.db.collection(table).document(str(pk))
        if table == "pay_events":
            if not self.append_event(saved):
                raise StoreError("duplicate event")
            return saved
        try:
            ref.create(_ready(saved))
        except Exception as exc:
            if type(exc).__name__ in {"AlreadyExists", "Conflict"}:
                raise StoreError(f"{table} {pk} already exists") from exc
            raise
        return saved

    def update(self, table: str, key: str, fields: dict) -> dict:
        if table in APPEND_ONLY:
            raise StoreError(f"{table} is append-only")
        current = self.get(table, key)
        if current is None:
            raise StoreError(f"{table} {key} not found")
        merged = clip(table, {**current, **fields})
        patch = {name: merged[name] for name in fields if name in merged}
        if patch:
            self.db.collection(table).document(key).update(_ready(patch))
        current.update(patch)
        return current

    def find(self, table: str, **eq: Any) -> list[dict]:
        items = list(eq.items())
        if not items:
            raise StoreError("find needs a field")
        key, value = items[0]
        query = self.db.collection(table).where(key, "==", value)
        rows = []
        for snap in query.stream():
            row = snap.to_dict() or {}
            if all(row.get(k) == v for k, v in items):
                rows.append(row)
        return rows

    def due_schedules(self, now_iso: str, limit: int) -> list[dict]:
        query = (
            self.db.collection("pay_schedules")
            .where("status", "==", "pending")
            .where("scheduled_for", "<=", now_iso)
            .order_by("scheduled_for")
            .limit(limit)
        )
        return [snap.to_dict() for snap in query.stream()]

    def stale_sending(self, older_than_iso: str, limit: int) -> list[dict]:
        query = self.db.collection("pay_schedules").where("status", "==", "sending").limit(limit)
        rows = []
        for snap in query.stream():
            row = snap.to_dict() or {}
            if str(row.get("claimed_at") or "") <= older_than_iso:
                rows.append(row)
        return rows

    def claim_schedule(self, schedule_id: str, claimed_at: str) -> bool:
        from firebase_admin import firestore

        ref = self.db.collection("pay_schedules").document(schedule_id)
        transaction = self.db.transaction()

        @firestore.transactional
        def _claim(txn):
            snap = ref.get(transaction=txn)
            data = snap.to_dict() or {}
            if data.get("status") != "pending":
                return False
            txn.update(ref, {"status": "sending", "claimed_at": claimed_at})
            return True

        try:
            return bool(_claim(transaction))
        except Exception as exc:
            log.warning("claim_schedule failed: %s", type(exc).__name__)
            return False

    def append_event(self, row: dict) -> bool:
        from firebase_admin import firestore

        saved = clip("pay_events", row)
        doc_id = _event_doc_id(saved)
        ref = self.db.collection("pay_events").document(doc_id)
        transaction = self.db.transaction()

        @firestore.transactional
        def _add(txn):
            snap = ref.get(transaction=txn)
            if snap.exists:
                return False
            txn.set(ref, _ready(saved))
            return True

        try:
            return bool(_add(transaction))
        except Exception as exc:
            log.warning("append_event failed: %s", type(exc).__name__)
            return False

    def transition(self, table: str, key: str, field: str, allowed: set, fields: dict) -> dict | None:
        from firebase_admin import firestore

        if table in APPEND_ONLY:
            raise StoreError(f"{table} is append-only")
        ref = self.db.collection(table).document(key)
        transaction = self.db.transaction()
        holder: dict = {}

        @firestore.transactional
        def _go(txn):
            snap = ref.get(transaction=txn)
            if not snap.exists:
                return False
            data = snap.to_dict() or {}
            if data.get(field) not in allowed:
                return False
            merged = clip(table, {**data, **fields})
            patch = {name: merged[name] for name in fields if name in merged}
            if patch:
                txn.update(ref, _ready(patch))
            data.update(patch)
            holder["row"] = data
            return True

        if not _go(transaction):
            return None
        return holder.get("row")

    def ensure_customer(self, phone: str, name: str, now_iso: str) -> dict:
        from firebase_admin import firestore

        lock_ref = self.db.collection("pay_customer_phones").document(phone)
        transaction = self.db.transaction()
        holder: dict = {}

        @firestore.transactional
        def _go(txn):
            snap = lock_ref.get(transaction=txn)
            if snap.exists:
                customer_id = (snap.to_dict() or {}).get("customer_id") or ""
                cust_ref = self.db.collection("pay_customers").document(customer_id)
                current = (cust_ref.get(transaction=txn).to_dict() or {})
                if name and name != current.get("display_name"):
                    txn.update(cust_ref, {"display_name": name, "updated_at": now_iso})
                    current["display_name"] = name
                    current["updated_at"] = now_iso
                holder["row"] = current
                return
            customer_id = str(uuid.uuid4())
            row = clip("pay_customers", {
                "customer_id": customer_id,
                "phone_e164": phone,
                "display_name": name,
                "opted_out": 0,
                "created_at": now_iso,
                "updated_at": now_iso,
            })
            txn.set(self.db.collection("pay_customers").document(customer_id), _ready(row))
            txn.set(lock_ref, {"phone_e164": phone, "customer_id": customer_id})
            holder["row"] = row

        _go(transaction)
        return holder["row"]

    def create_bundle(self, customer: dict, invoice: dict, lines: list[dict],
                      schedules: list[dict], event: dict, order_ref: dict) -> str:
        from firebase_admin import firestore

        saved_customer = clip("pay_customers", customer)
        saved_invoice = clip("pay_invoices", invoice)
        saved_lines = [clip("pay_invoice_lines", line) for line in lines]
        saved_schedules = [clip("pay_schedules", item) for item in schedules]
        saved_event = clip("pay_events", event)
        ref_doc = self.db.collection("pay_invoice_refs").document(invoice["external_ref"])
        saved_order = clip("pay_order_refs", order_ref)
        order_doc = self.db.collection("pay_order_refs").document(saved_order["reference_id"])
        transaction = self.db.transaction()

        @firestore.transactional
        def _create(txn):
            taken = ref_doc.get(transaction=txn)
            if taken.exists:
                return "duplicate_external"
            taken_order = order_doc.get(transaction=txn)
            if taken_order.exists:
                prior = taken_order.to_dict() or {}
                if prior.get("invoice_id") != invoice["invoice_id"]:
                    return "duplicate_reference"
            cust_ref = self.db.collection("pay_customers").document(saved_customer["customer_id"])
            existing = cust_ref.get(transaction=txn)
            if existing.exists:
                prior = existing.to_dict() or {}
                saved_customer["created_at"] = prior.get("created_at") or saved_customer["created_at"]
                saved_customer["opted_out"] = prior.get("opted_out", 0)
            txn.set(ref_doc, {"external_ref": invoice["external_ref"], "invoice_id": invoice["invoice_id"]})
            txn.set(cust_ref, _ready(saved_customer))
            txn.set(self.db.collection("pay_invoices").document(saved_invoice["invoice_id"]), _ready(saved_invoice))
            for line in saved_lines:
                txn.set(self.db.collection("pay_invoice_lines").document(line["line_id"]), _ready(line))
            for item in saved_schedules:
                txn.set(self.db.collection("pay_schedules").document(item["schedule_id"]), _ready(item))
            txn.set(self.db.collection("pay_events").document(_event_doc_id(saved_event)), _ready(saved_event))
            txn.set(order_doc, _ready(saved_order))
            return "created"

        return str(_create(transaction))

    def dump(self) -> dict[str, list[dict]]:
        out = {}
        for table in TABLES:
            out[table] = [snap.to_dict() for snap in self.db.collection(table).stream()]
        return out


_db = None
_tried = False


def firestore_db():
    """Named Firebase app so importing Ku in the same process cannot clash.

    ADC is not attempted. A missing credential file must not block boot while
    the process waits on the metadata server.
    """
    global _db, _tried
    if _tried:
        return _db
    _tried = True
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore

        from payment_agent import config

        cred = _credential(credentials, config)
        if cred is None:
            log.warning("payments firestore credentials missing")
            _db = None
            return None
        name = "payment_agent"
        try:
            app = firebase_admin.get_app(name)
        except ValueError:
            app = firebase_admin.initialize_app(cred, name=name)
        _db = firestore.client(app=app)
    except Exception as exc:
        log.warning("payments firestore unavailable: %s", type(exc).__name__)
        _db = None
    return _db


def _credential(credentials, config):
    import base64
    import json

    raw = config.PAY_FIREBASE_CREDENTIALS_JSON.strip()
    if raw:
        try:
            decoded = base64.b64decode(raw)
            info = json.loads(decoded.decode("utf-8"))
        except (ValueError, json.JSONDecodeError):
            info = json.loads(raw)
        return credentials.Certificate(info)
    path = config.PAY_FIREBASE_CREDENTIALS_PATH
    import os
    if path and os.path.exists(path):
        return credentials.Certificate(path)
    return None


def open_store():
    from payment_agent import config

    if config.PAY_STORE == "memory":
        return MemoryStore()
    db = firestore_db()
    if db is None:
        return None
    return FirestoreStore(db)
