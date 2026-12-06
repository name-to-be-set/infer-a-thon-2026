"""
database.py — SQLite connection and table setup.
"""

from sqlmodel import SQLModel, create_engine, Session
from fastapi import Request
from app.config import settings
import app.models

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    connect_args={"check_same_thread": False},
)


def create_db_and_tables():
    """Create all tables defined in models.py."""
    SQLModel.metadata.create_all(engine)
    migrations = {
        "catalogue": {
            "id": "INTEGER",
            "unit_price": "FLOAT NOT NULL DEFAULT 0",
            "stock_qty": "INTEGER NOT NULL DEFAULT 0",
        },
        "customers": {"khata_balance": "FLOAT NOT NULL DEFAULT 0"},
        "orders": {
            "total": "FLOAT",
            "khata_approved_by": "VARCHAR",
            "session_id": "VARCHAR NOT NULL DEFAULT ''",
        },
        "order_items": {
            "product_id": "TEXT",
            "qty": "FLOAT",
            "line_total": "FLOAT",
        },
        "payments": {
            "method": "TEXT NOT NULL DEFAULT 'unknown'",
            "proof_image": "TEXT",
            "payer_upi_id": "TEXT",
            "session_id": "VARCHAR NOT NULL DEFAULT ''",
        },
        "audit": {
            "time": "DATETIME",
            "actor": "TEXT NOT NULL DEFAULT 'agent'",
            "action": "TEXT NOT NULL DEFAULT 'pipeline_step'",
            "details": "TEXT",
            "session_id": "VARCHAR NOT NULL DEFAULT ''",
        },
    }

    with engine.begin() as connection:
        for table, columns in migrations.items():
            existing = {
                row[1]
                for row in connection.exec_driver_sql(
                    f'PRAGMA table_info("{table}")'
                )
            }
            for name, definition in columns.items():
                if name not in existing:
                    connection.exec_driver_sql(
                        f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}'
                    )

        connection.exec_driver_sql(
            "UPDATE catalogue SET unit_price = price WHERE unit_price = 0"
        )
        connection.exec_driver_sql(
            "UPDATE catalogue SET stock_qty = stock WHERE stock_qty = 0"
        )
        connection.exec_driver_sql(
            "UPDATE customers SET khata_balance = outstanding WHERE khata_balance = 0"
        )
        connection.exec_driver_sql(
            "UPDATE orders SET total = total_value WHERE total IS NULL"
        )
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_catalogue_id ON catalogue (id)"
        )
        incoming_foreign_keys = connection.exec_driver_sql(
            'PRAGMA foreign_key_list("incoming")'
        ).fetchall()
        if any(
            row[2] == "catalogue" and row[3] == "product_id" and row[4] == "sku"
            for row in incoming_foreign_keys
        ):
            connection.exec_driver_sql(
                "ALTER TABLE incoming RENAME TO incoming_legacy"
            )
            connection.exec_driver_sql(
                "CREATE TABLE incoming ("
                "id INTEGER NOT NULL PRIMARY KEY, "
                "product_id INTEGER NOT NULL, "
                "qty INTEGER NOT NULL, "
                "expected_date DATETIME NOT NULL, "
                "supplier VARCHAR, "
                "FOREIGN KEY(product_id) REFERENCES catalogue (id))"
            )
            connection.exec_driver_sql(
                "INSERT INTO incoming (id, product_id, qty, expected_date, supplier) "
                "SELECT old.id, catalogue.id, old.qty, old.expected_date, old.supplier "
                "FROM incoming_legacy AS old "
                "JOIN catalogue ON catalogue.sku = old.product_id"
            )
            connection.exec_driver_sql("DROP TABLE incoming_legacy")
        connection.exec_driver_sql(
            "UPDATE order_items SET product_id = "
            "(SELECT catalogue.id FROM catalogue WHERE catalogue.sku = order_items.sku) "
            "WHERE sku IS NOT NULL AND (product_id IS NULL OR product_id = sku)"
        )
        connection.exec_driver_sql(
            "UPDATE order_items SET qty = qty_requested WHERE qty IS NULL"
        )
        connection.exec_driver_sql(
            "UPDATE order_items SET line_total = "
            "COALESCE(unit_price, 0) * COALESCE(qty_filled, 0) "
            "WHERE line_total IS NULL"
        )
        connection.exec_driver_sql(
            "UPDATE payments SET method = mode WHERE method = 'unknown'"
        )
        connection.exec_driver_sql(
            "UPDATE audit SET time = created_at WHERE time IS NULL"
        )
        connection.exec_driver_sql(
            "UPDATE audit SET action = step WHERE action = 'pipeline_step'"
        )
        connection.exec_driver_sql(
            "UPDATE audit SET details = output_summary WHERE details IS NULL"
        )


def get_session_id(session: Session) -> str:
    """Return the browser session ID attached to this request's DB session."""
    return session.info.get("session_id", "")


def get_session(request: Request):
    """FastAPI dependency — yields a DB session per request."""
    with Session(engine) as session:
        session.info["session_id"] = request.headers.get("X-Session-ID", "").strip()
        yield session
