-- MySQL shape of the payments bot. One Firestore collection maps to one table.
-- Timestamps are UTC strings CHAR(20): YYYY-MM-DDTHH:MM:SSZ
-- Money is integer paise. Do not use FLOAT or DOUBLE for amount columns.
-- pay_events and pay_messages are insert-only.

CREATE TABLE pay_customers (
  customer_id CHAR(36) NOT NULL PRIMARY KEY,
  phone_e164 VARCHAR(15) NOT NULL,
  display_name VARCHAR(80) NOT NULL DEFAULT '',
  opted_out TINYINT NOT NULL DEFAULT 0,
  external_customer_id VARCHAR(64) NOT NULL DEFAULT '',
  created_at CHAR(20) NOT NULL,
  updated_at CHAR(20) NOT NULL,
  UNIQUE KEY uq_pay_customers_phone (phone_e164)
);

CREATE TABLE pay_invoices (
  invoice_id CHAR(36) NOT NULL PRIMARY KEY,
  customer_id CHAR(36) NOT NULL,
  external_ref VARCHAR(64) NOT NULL,
  reference_id VARCHAR(35) NOT NULL,
  wa_reference_id VARCHAR(35) NOT NULL DEFAULT '',
  order_details_sends INT NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL,
  amount_paise INT NOT NULL,
  subtotal_paise INT NOT NULL,
  tax_paise INT NOT NULL,
  description VARCHAR(200) NOT NULL,
  due_at CHAR(20) NOT NULL,
  status VARCHAR(24) NOT NULL,
  mode VARCHAR(24) NOT NULL,
  pg VARCHAR(16) NOT NULL DEFAULT '',
  payment_link VARCHAR(500) NOT NULL DEFAULT '',
  link_prefix VARCHAR(80) NOT NULL DEFAULT '',
  link_suffix VARCHAR(200) NOT NULL DEFAULT '',
  pg_link_id VARCHAR(64) NOT NULL DEFAULT '',
  pg_payment_id VARCHAR(64) NOT NULL DEFAULT '',
  configuration_name VARCHAR(80) NOT NULL DEFAULT '',
  goods_type VARCHAR(20) NOT NULL,
  created_at CHAR(20) NOT NULL,
  updated_at CHAR(20) NOT NULL,
  paid_at CHAR(20) NOT NULL DEFAULT '',
  UNIQUE KEY uq_pay_invoices_external_ref (external_ref),
  UNIQUE KEY uq_pay_invoices_reference (reference_id),
  KEY ix_pay_invoices_customer (customer_id),
  KEY ix_pay_invoices_pg_link (pg_link_id)
);

CREATE TABLE pay_invoice_lines (
  line_id CHAR(36) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL,
  line_no INT NOT NULL,
  name VARCHAR(60) NOT NULL,
  retailer_id VARCHAR(40) NOT NULL DEFAULT '',
  qty INT NOT NULL,
  unit_amount_paise INT NOT NULL,
  KEY ix_pay_invoice_lines_invoice (invoice_id)
);

CREATE TABLE pay_schedules (
  schedule_id VARCHAR(80) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL,
  template_key VARCHAR(40) NOT NULL,
  scheduled_for CHAR(20) NOT NULL,
  status VARCHAR(24) NOT NULL,
  attempt_count INT NOT NULL DEFAULT 0,
  claimed_at CHAR(20) NOT NULL DEFAULT '',
  sent_at CHAR(20) NOT NULL DEFAULT '',
  wa_message_id VARCHAR(128) NOT NULL DEFAULT '',
  last_error VARCHAR(300) NOT NULL DEFAULT '',
  components_json TEXT,
  notice_amount_paise INT NOT NULL DEFAULT 0,
  created_at CHAR(20) NOT NULL,
  KEY ix_pay_schedules_invoice (invoice_id),
  KEY ix_pay_schedules_due (status, scheduled_for)
);

CREATE TABLE pay_events (
  event_id CHAR(36) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL DEFAULT '',
  source VARCHAR(24) NOT NULL,
  event_type VARCHAR(40) NOT NULL,
  amount_paise INT NULL,
  dedupe_key VARCHAR(96) NULL,
  payload_json TEXT,
  created_at CHAR(20) NOT NULL,
  UNIQUE KEY uq_pay_events_dedupe (dedupe_key)
);

CREATE TABLE pay_refunds (
  refund_id CHAR(36) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL,
  amount_paise INT NOT NULL,
  status VARCHAR(16) NOT NULL,
  pg_refund_id VARCHAR(64) NOT NULL DEFAULT '',
  reason VARCHAR(200) NOT NULL DEFAULT '',
  created_at CHAR(20) NOT NULL,
  processed_at CHAR(20) NOT NULL DEFAULT '',
  KEY ix_pay_refunds_invoice (invoice_id)
);

CREATE TABLE pay_order_refs (
  reference_id VARCHAR(35) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL,
  KEY ix_pay_order_refs_invoice (invoice_id)
);

CREATE TABLE pay_customer_phones (
  phone_e164 VARCHAR(15) NOT NULL PRIMARY KEY,
  customer_id CHAR(36) NOT NULL
);

CREATE TABLE pay_invoice_refs (
  external_ref VARCHAR(64) NOT NULL PRIMARY KEY,
  invoice_id CHAR(36) NOT NULL
);

CREATE TABLE pay_sessions (
  session_id CHAR(36) NOT NULL PRIMARY KEY,
  customer_id CHAR(36) NOT NULL,
  stage VARCHAR(32) NOT NULL,
  opened_at CHAR(20) NOT NULL,
  updated_at CHAR(20) NOT NULL,
  KEY ix_pay_sessions_customer (customer_id)
);

CREATE TABLE pay_complaints (
  complaint_id CHAR(36) NOT NULL PRIMARY KEY,
  customer_id CHAR(36) NOT NULL,
  external_customer_id VARCHAR(64) NOT NULL DEFAULT '',
  summary VARCHAR(500) NOT NULL,
  status VARCHAR(16) NOT NULL,
  created_at CHAR(20) NOT NULL,
  KEY ix_pay_complaints_customer (customer_id)
);

CREATE TABLE pay_messages (
  message_id CHAR(36) NOT NULL PRIMARY KEY,
  session_id CHAR(36) NOT NULL,
  customer_id CHAR(36) NOT NULL,
  direction VARCHAR(8) NOT NULL,
  kind VARCHAR(16) NOT NULL,
  template_key VARCHAR(40) NOT NULL DEFAULT '',
  body VARCHAR(2000) NOT NULL DEFAULT '',
  wa_message_id VARCHAR(128) NOT NULL DEFAULT '',
  delivery VARCHAR(16) NOT NULL,
  created_at CHAR(20) NOT NULL,
  KEY ix_pay_messages_session (session_id)
);
