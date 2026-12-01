"""
seed_data.py — Fill the database with synthetic catalogue, customers, and payments.
Run:  python -m app.data.seed_data
"""

from sqlmodel import Session, select
from app.database import engine, create_db_and_tables
from app.models import Catalogue, Customer, Payment, PaymentStatus
from datetime import datetime, timezone, timedelta

CATALOGUE = [
    ("MAG-12PK", "Maggi Masala 12-pack", ['["Maggi 12", "Maggi 12 wala", "maggi masala box"]'], "box", 12, 144.0, 8, 3),
    ("MAG-6PK",  "Maggi Masala 6-pack",  ['["Maggi 6", "Maggi small"]'], "box", 6, 78.0, 15, 5),
    ("SURF-1KG", "Surf Excel 1kg",       ['["Surf 1kg", "Surf Excel 1 kg", "Surf bada wala"]'], "unit", 1, 99.0, 20, 6),
    ("SURF-EW-1KG", "Surf Excel Easy Wash 1kg", ['["Surf easy wash", "Surf Easy 1kg"]'], "unit", 1, 92.0, 18, 6),
    ("AATA-10KG", "Aashirvaad Atta 10kg", ['["Aata 10kg", "Aashirvaad 10", "atta bada"]'], "bag", 10, 420.0, 12, 4),
    ("AATA-5KG",  "Aashirvaad Atta 5kg",  ['["Aata 5kg", "Aashirvaad chhota"]'], "bag", 5, 225.0, 25, 8),
    ("RICE-25KG", "India Gate Basmati 25kg", ['["Basmati 25", "chawal 25", "rice bada"]'], "bag", 25, 1450.0, 6, 2),
    ("OIL-1L",    "Fortune Sunflower Oil 1L", ['["tel 1 litre", "oil 1l", "Fortune tel"]'], "unit", 1, 135.0, 30, 10),
    ("OIL-5L",    "Fortune Sunflower Oil 5L", ['["tel 5 litre", "oil 5l bada"]'], "unit", 5, 660.0, 10, 3),
    ("TEA-500G",  "Tata Tea Gold 500g",   ['["chai 500", "Tata chai", "tea gold"]'], "box", 1, 245.0, 14, 5),
    ("SUGAR-5KG", "Madhur Sugar 5kg",     ['["cheeni 5kg", "sugar 5"]'], "bag", 5, 210.0, 22, 8),
    ("SALT-1KG",  "Tata Salt 1kg",        ['["namak 1kg", "Tata namak"]'], "unit", 1, 28.0, 50, 15),
    ("BIS-6PK",   "Parle-G Biscuit 6-pack", ['["Parle G", "biscuit pack"]'], "box", 6, 60.0, 40, 12),
    ("KET-1L",    "Kissan Ketchup 1L",    ['["ketchup 1l", "sauce bada"]'], "unit", 1, 145.0, 16, 5),
    ("MDH-100G",  "MDH Garam Masala 100g", ['["garam masala", "MDH masala"]'], "unit", 1, 85.0, 20, 6),
    ("HUL-SOAP-8","Lifebuoy Soap 8-pack", ['["Lifebuoy 8", "sabun 8"]'], "pack", 8, 160.0, 24, 8),
    ("COL-PASTE-5", "Colgate Strong Teeth 5-pack", ['["Colgate 5", "paste 5"]'], "pack", 5, 190.0, 18, 6),
    ("NIR-1L",    "Nirma Detergent 1kg",  ['["Nirma 1kg", "Nirma powder"]'], "unit", 1, 65.0, 35, 10),
    ("GHEE-1L",   "Amul Ghee 1L",          ['["ghee 1 litre", "Amul ghee"]'], "unit", 1, 590.0, 8, 3),
    ("MILK-500G", "Amul Milk Powder 500g", ['["milk powder", "doodh powder"]'], "unit", 1, 285.0, 12, 4),
    ("HAI-OIL-200ML", "Coconut Hair Oil 200ml", ['["nariyal tel", "hair oil"]'], "unit", 1, 95.0, 20, 6),
    ("MAIDA-1KG", "Aashirvaad Maida 1kg",  ['["maida 1kg", "refined flour"]'], "unit", 1, 55.0, 28, 8),
    ("DAL-5KG",   "Toor Dal 5kg",          ['["arhar dal 5", "toor 5kg"]'], "bag", 5, 620.0, 10, 3),
    ("POHA-1KG",  "Poha 1kg",              ['["poha 1", "chura"]'], "unit", 1, 60.0, 15, 5),
    ("DHOOP-12",  "Mangaldeep Agarbatti 12", ['["agarbatti", "dhoop"]'], "box", 12, 120.0, 30, 10),
]

CUSTOMERS = [
    ("C-001", "Sharma ji kirana", "Sharma General Store", 20000, 8500, 0, 0, "hi-en"),
    ("C-002", "Gupta General Store", "Gupta Provision", 15000, 3000, 0, 0, "hi-en"),
    ("C-003", "Verma Stores", "Verma Kirana", 25000, 18000, 45, 8000, "hi"),
    ("C-004", "Patel Super Bazaar", "Patel Mart", 50000, 12000, 0, 0, "en"),
    ("C-005", "Yadav Corner Shop", "Yadav Kirana Corner", 8000, 7500, 5, 0, "hi-en"),
    ("C-006", "Bengali Bhandar", "Bengali Store", 30000, 5000, 0, 0, "bn"),
    ("C-007", "Kumar Confectionery", "Kumar Sweets & Stores", 12000, 2000, 0, 0, "hi-en"),
    ("C-008", "Singh Mart", "Singh Retail", 40000, 9500, 0, 0, "hi-en"),
    ("C-009", "Das Provision", "Das Store", 10000, 9800, 35, 6000, "bn"),
    ("C-010", "Ali Fresh Mart", "Ali Provision Store", 20000, 4000, 0, 0, "hi-en"),
]

PAYMENTS = [
    ("C-001", -20, 4500, "UPI", "verified", "UPI-882341"),
    ("C-003", -45, 8000, "bank", "overdue", "INV-2026-0982"),
    ("C-005", -5, 2000, "UPI", "verified", "UPI-772910"),
    ("C-009", -35, 6000, "bank", "overdue", "INV-2026-1021"),
    ("C-002", -10, 1200, "UPI", "verified", "UPI-901245"),
]


def seed():
    create_db_and_tables()
    with Session(engine) as session:
        # Skip if already seeded
        if session.exec(select(Catalogue)).first():
            print("Database already seeded. Delete orders.db to re-seed.")
            return

        for sku, name, aliases, unit, pack, price, stock, threshold in CATALOGUE:
            session.add(Catalogue(
                sku=sku, name=name,
                aliases=aliases[0] if isinstance(aliases, list) else "[]",
                unit=unit, pack_size=pack, price=price,
                stock=stock, low_stock_threshold=threshold,
            ))

        for cid, name, alias, limit, outstanding, overdue_d, overdue_amt, lang in CUSTOMERS:
            import json as _json
            session.add(Customer(
                id=cid, name=name,
                aliases=_json.dumps([alias]),
                credit_limit=limit, outstanding=outstanding,
                overdue_days=overdue_d, overdue_amount=overdue_amt,
                language=lang,
            ))

        for cust, days_ago, amount, mode, status, ref in PAYMENTS:
            session.add(Payment(
                customer_id=cust,
                date=datetime.now(timezone.utc) + timedelta(days=days_ago),
                due_date=datetime.now(timezone.utc) + timedelta(days=days_ago + 15),
                amount=amount, mode=mode,
                status=PaymentStatus(status), reference=ref,
            ))

        session.commit()
        print("Seeded:", len(CATALOGUE), "SKUs,", len(CUSTOMERS), "customers,", len(PAYMENTS), "payments")


if __name__ == "__main__":
    seed()

