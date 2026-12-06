"""AC-08 / NFR-FIN: posted money records cannot be changed or deleted, whatever the client or database role.

The database refuses, through triggers:
- any UPDATE or DELETE of loan_transactions (append-only loan ledger);
- any UPDATE of journal_lines, and DELETE of lines of a posted or reversed journal;
- DELETE of a posted or reversed journal, and any change to it other than POSTED -> REVERSED with the reversal link;
- DELETE of repayments and repayment_allocations, and any change to an allocation other than marking it reversed;
- any change of a repayment's amount, currency, value date, loan or receipt number.
Corrections are made only by reversing entries, which keeps the original rows.
"""
from sqlalchemy import text

_MSG = "posted financial records are append-only; use a reversal"

_SQLITE = [
    # loan ledger
    f"CREATE TRIGGER IF NOT EXISTS loan_txn_no_update BEFORE UPDATE ON loan_transactions BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    f"CREATE TRIGGER IF NOT EXISTS loan_txn_no_delete BEFORE DELETE ON loan_transactions BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    # journals
    f"CREATE TRIGGER IF NOT EXISTS journal_line_no_update BEFORE UPDATE ON journal_lines BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    "CREATE TRIGGER IF NOT EXISTS journal_line_no_delete BEFORE DELETE ON journal_lines "
    "WHEN (SELECT status FROM journal_entries WHERE id = OLD.journal_id) IN ('POSTED', 'REVERSED') "
    f"BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    "CREATE TRIGGER IF NOT EXISTS journal_no_delete BEFORE DELETE ON journal_entries WHEN OLD.status IN ('POSTED', 'REVERSED') "
    f"BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    "CREATE TRIGGER IF NOT EXISTS journal_posted_no_change BEFORE UPDATE ON journal_entries "
    "WHEN OLD.status IN ('POSTED', 'REVERSED') AND ("
    " NEW.status NOT IN ('POSTED', 'REVERSED') OR (OLD.status = 'REVERSED' AND NEW.status <> 'REVERSED')"
    " OR NEW.total <> OLD.total OR NEW.entry_date <> OLD.entry_date OR NEW.value_date <> OLD.value_date"
    " OR NEW.number <> OLD.number OR NEW.currency <> OLD.currency OR NEW.period_code <> OLD.period_code"
    " OR NEW.source_type <> OLD.source_type OR NEW.manual <> OLD.manual) "
    f"BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    # repayments
    f"CREATE TRIGGER IF NOT EXISTS repayment_no_delete BEFORE DELETE ON repayments BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    "CREATE TRIGGER IF NOT EXISTS repayment_money_no_change BEFORE UPDATE ON repayments WHEN "
    "NEW.amount <> OLD.amount OR NEW.currency <> OLD.currency OR NEW.value_date <> OLD.value_date "
    "OR NEW.loan_id <> OLD.loan_id OR NEW.receipt_no <> OLD.receipt_no "
    f"BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    f"CREATE TRIGGER IF NOT EXISTS allocation_no_delete BEFORE DELETE ON repayment_allocations BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
    "CREATE TRIGGER IF NOT EXISTS allocation_no_change BEFORE UPDATE ON repayment_allocations WHEN "
    "NEW.amount <> OLD.amount OR NEW.component <> OLD.component OR NEW.repayment_id <> OLD.repayment_id "
    "OR COALESCE(NEW.installment_no, -1) <> COALESCE(OLD.installment_no, -1) OR (OLD.reversed AND NOT NEW.reversed) "
    f"BEGIN SELECT RAISE(ABORT, '{_MSG}'); END;",
]

_PG_FN = (
    "CREATE OR REPLACE FUNCTION lms_append_only() RETURNS trigger AS $$ "
    f"BEGIN RAISE EXCEPTION '{_MSG}'; END; $$ LANGUAGE plpgsql;"
)


def _pg(name: str, table: str, when: str, events: str = "UPDATE OR DELETE") -> list[str]:
    cond = f" WHEN ({when})" if when else ""
    return [f"DROP TRIGGER IF EXISTS {name} ON {table};",
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW{cond} EXECUTE FUNCTION lms_append_only();"]


_POSTGRES = [_PG_FN,
             *_pg("loan_txn_append_only", "loan_transactions", ""),
             *_pg("journal_line_no_update", "journal_lines", "", "UPDATE"),
             "CREATE OR REPLACE FUNCTION lms_journal_line_delete() RETURNS trigger AS $$ BEGIN "
             "IF (SELECT status FROM journal_entries WHERE id = OLD.journal_id) IN ('POSTED','REVERSED') THEN "
             f"RAISE EXCEPTION '{_MSG}'; END IF; RETURN OLD; END; $$ LANGUAGE plpgsql;",
             "DROP TRIGGER IF EXISTS journal_line_no_delete ON journal_lines;",
             "CREATE TRIGGER journal_line_no_delete BEFORE DELETE ON journal_lines FOR EACH ROW EXECUTE FUNCTION lms_journal_line_delete();",
             *_pg("journal_no_delete", "journal_entries", "OLD.status IN ('POSTED','REVERSED')", "DELETE"),
             *_pg("journal_posted_no_change", "journal_entries",
                  "OLD.status IN ('POSTED','REVERSED') AND (NEW.status NOT IN ('POSTED','REVERSED') "
                  "OR (OLD.status = 'REVERSED' AND NEW.status <> 'REVERSED') OR NEW.total <> OLD.total "
                  "OR NEW.entry_date <> OLD.entry_date OR NEW.value_date <> OLD.value_date OR NEW.number <> OLD.number "
                  "OR NEW.currency <> OLD.currency OR NEW.period_code <> OLD.period_code OR NEW.source_type <> OLD.source_type "
                  "OR NEW.manual <> OLD.manual)", "UPDATE"),
             *_pg("repayment_no_delete", "repayments", "", "DELETE"),
             *_pg("repayment_money_no_change", "repayments",
                  "NEW.amount <> OLD.amount OR NEW.currency <> OLD.currency OR NEW.value_date <> OLD.value_date "
                  "OR NEW.loan_id <> OLD.loan_id OR NEW.receipt_no <> OLD.receipt_no", "UPDATE"),
             *_pg("allocation_no_delete", "repayment_allocations", "", "DELETE"),
             *_pg("allocation_no_change", "repayment_allocations",
                  "NEW.amount <> OLD.amount OR NEW.component <> OLD.component OR NEW.repayment_id <> OLD.repayment_id "
                  "OR NEW.installment_no IS DISTINCT FROM OLD.installment_no OR (OLD.reversed AND NOT NEW.reversed)", "UPDATE"),
             ]

TRIGGER_NAMES = ["loan_txn_no_update", "loan_txn_no_delete", "journal_line_no_update", "journal_line_no_delete", "journal_no_delete",
                 "journal_posted_no_change", "repayment_no_delete", "repayment_money_no_change", "allocation_no_delete", "allocation_no_change"]


def install_integrity_triggers(conn) -> None:
    """Idempotent; called at start-up and by the test fixture (sync connection, via run_sync)."""
    stmts = _POSTGRES if conn.dialect.name == "postgresql" else _SQLITE if conn.dialect.name == "sqlite" else []
    for sql in stmts:
        conn.execute(text(sql))


def installed_triggers(conn) -> list[str]:
    if conn.dialect.name == "sqlite":
        return [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'"))]
    if conn.dialect.name == "postgresql":
        return [r[0] for r in conn.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal"))]
    return []
