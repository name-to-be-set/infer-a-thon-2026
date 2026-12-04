"""Seed the local database with the OrderDesk demo catalogue and customers."""

import json
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select

from app.database import create_db_and_tables, engine
from app.models import Catalogue, Customer, Distributor, Incoming


CATALOGUE = [
    ("MAG-12PK", "Maggi Masala 12-pack", ["Maggi 12", "Maggi", "Maggi masala box", "Maggi 2 min", "Maggi 2 minute", "magi noodles", "Maggi noodles", "maggi 12 wala"], "box", 12, 12.0, 40, 3),
    ("MAG-6PK", "Maggi Masala 6-pack", ["Maggi 6", "Maggi small"], "box", 6, 78.0, 15, 5),
    ("SURF-1KG", "Surf Excel 1kg", ["Surf 1kg", "Surf Excel 1 kg", "Surf bada wala", "Surf exel", "Surf exel 1kg"], "unit", 1, 99.0, 20, 6),
    ("SURF-EW-1KG", "Surf Excel Easy Wash 1kg", ["Surf easy wash", "Surf Easy 1kg"], "unit", 1, 92.0, 18, 6),
    ("AATA-10KG", "Aashirvaad Atta 10kg", ["Aata 10kg", "Aashirvaad 10", "atta bada", "aata 10 kg", "Aashirvaad atta 10 kg"], "bag", 10, 420.0, 12, 4),
    ("AATA-5KG", "Aashirvaad Atta 5kg", ["Aata 5kg", "Aashirvaad chhota"], "bag", 5, 225.0, 25, 8),
    ("RICE-25KG", "India Gate Basmati 25kg", ["Basmati 25", "chawal 25", "rice bada"], "bag", 25, 1450.0, 6, 2),
    ("OIL-1L", "Fortune Sunflower Oil 1L", ["tel 1 litre", "oil 1l", "Fortune tel"], "unit", 1, 135.0, 30, 10),
    ("OIL-5L", "Fortune Sunflower Oil 5L", ["tel 5 litre", "oil 5l bada"], "unit", 5, 660.0, 10, 3),
    ("TEA-500G", "Tata Tea Gold 500g", ["chai 500", "Tata chai", "tea gold"], "box", 1, 245.0, 14, 5),
    ("SUGAR-5KG", "Madhur Sugar 5kg", ["cheeni 5kg", "sugar 5"], "bag", 5, 210.0, 22, 8),
    ("SALT-1KG", "Tata Salt 1kg", ["namak 1kg", "Tata namak"], "unit", 1, 28.0, 50, 15),
    ("BIS-6PK", "Parle-G Biscuit 6-pack", ["Parle G", "biscuit pack"], "box", 6, 60.0, 40, 12),
    ("KET-1L", "Kissan Ketchup 1L", ["ketchup 1l", "sauce bada"], "unit", 1, 145.0, 16, 5),
    ("MDH-100G", "MDH Garam Masala 100g", ["garam masala", "MDH masala"], "unit", 1, 85.0, 20, 6),
    ("HUL-SOAP-8", "Lifebuoy Soap 8-pack", ["Lifebuoy 8", "sabun 8"], "pack", 8, 160.0, 24, 8),
    ("COL-PASTE-5", "Colgate Strong Teeth 5-pack", ["Colgate 5", "paste 5"], "pack", 5, 190.0, 18, 6),
    ("NIR-1L", "Nirma Detergent 1kg", ["Nirma 1kg", "Nirma powder"], "unit", 1, 65.0, 35, 10),
    ("GHEE-1L", "Amul Ghee 1L", ["ghee 1 litre", "Amul ghee"], "unit", 1, 590.0, 8, 3),
    ("MILK-500G", "Amul Milk Powder 500g", ["milk powder", "doodh powder"], "unit", 1, 285.0, 12, 4),
    ("HAI-OIL-200ML", "Coconut Hair Oil 200ml", ["nariyal tel", "hair oil"], "unit", 1, 95.0, 20, 6),
    ("MAIDA-1KG", "Aashirvaad Maida 1kg", ["maida 1kg", "refined flour"], "unit", 1, 55.0, 28, 8),
    ("DAL-5KG", "Toor Dal 5kg", ["arhar dal 5", "toor 5kg"], "bag", 5, 620.0, 10, 3),
    ("POHA-1KG", "Poha 1kg", ["poha 1", "chura"], "unit", 1, 60.0, 15, 5),
    ("DHOOP-12", "Mangaldeep Agarbatti 12", ["agarbatti", "dhoop"], "box", 12, 120.0, 30, 10),
]

CUSTOMERS = [
    ("C-001", "Sharma ji kirana", ["Sharma General Store", "Sharma ji"], "9000000001", 20000, 8500, 0, 0, "hi-en"),
    ("C-002", "Gupta General Store", ["Gupta Provision"], "9000000002", 15000, 3000, 0, 0, "hi-en"),
    ("C-003", "Verma Stores", ["Verma Kirana"], "9000000003", 25000, 18000, 45, 8000, "hi"),
    ("C-004", "Patel Super Bazaar", ["Patel Mart"], "9000000004", 50000, 12000, 0, 0, "en"),
    ("C-005", "Yadav Corner Shop", ["Yadav Kirana Corner"], "9000000005", 8000, 7500, 5, 0, "hi-en"),
]

DISTRIBUTORS = [
    ("Metro Wholesale", "Rakesh Mehta", "9000000011", 2, 10, 9),
    ("Bharat FMCG Supply", "Anita Shah", "9000000012", 3, 20, 8),
]


def seed() -> None:
    create_db_and_tables()
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    tomorrow = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    day_after = (now + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)

    with Session(engine) as session:
        for index, row in enumerate(CATALOGUE, start=1):
            sku, name, aliases, unit, pack_size, price, stock, threshold = row
            product = session.get(Catalogue, sku)
            if product is None:
                product = Catalogue(sku=sku, name=name, price=price)
            product.id = index
            product.name = name
            product.aliases = json.dumps(aliases)
            product.unit = unit
            product.pack_size = pack_size
            product.price = price
            product.unit_price = price
            product.stock = stock
            product.stock_qty = stock
            product.low_stock_threshold = threshold
            product.is_active = True
            session.add(product)

        for row in CUSTOMERS:
            cid, name, aliases, phone, credit_limit, balance, overdue_days, overdue_amount, language = row
            customer = session.get(Customer, cid)
            if customer is None:
                customer = Customer(id=cid, name=name)
            customer.name = name
            customer.aliases = json.dumps(aliases)
            customer.phone = phone
            customer.credit_limit = credit_limit
            customer.outstanding = balance
            customer.khata_balance = balance
            customer.overdue_days = overdue_days
            customer.overdue_amount = overdue_amount
            customer.language = language
            session.add(customer)

        distributor_records = []
        for name, contact, phone, lead_time, min_qty, reliability in DISTRIBUTORS:
            distributor = session.exec(
                select(Distributor).where(Distributor.name == name)
            ).first()
            if distributor is None:
                distributor = Distributor(name=name, phone=phone)
            distributor.contact_person = contact
            distributor.phone = phone
            distributor.lead_time_days = lead_time
            distributor.min_order_qty = min_qty
            distributor.reliability_score = reliability
            session.add(distributor)
            distributor_records.append(distributor)

        session.flush()
        product_ids = {row[0]: index for index, row in enumerate(CATALOGUE, start=1)}
        incoming_rows = [
            (1, product_ids["MAG-12PK"], 30, tomorrow, DISTRIBUTORS[0][0]),
            (2, product_ids["MAG-12PK"], 30, day_after, DISTRIBUTORS[0][0]),
            (3, product_ids["SURF-1KG"], 20, tomorrow, DISTRIBUTORS[1][0]),
        ]
        for incoming_id, product_id, qty, expected_date, supplier in incoming_rows:
            incoming = session.get(Incoming, incoming_id)
            if incoming is None:
                incoming = Incoming(
                    id=incoming_id,
                    product_id=product_id,
                    qty=qty,
                    expected_date=expected_date,
                )
            incoming.product_id = product_id
            incoming.qty = qty
            incoming.expected_date = expected_date
            incoming.supplier = supplier
            session.add(incoming)

        session.commit()
        print(
            f"Seeded {len(CATALOGUE)} SKUs, {len(CUSTOMERS)} customers, "
            f"3 incoming deliveries, and {len(distributor_records)} distributors."
        )


if __name__ == "__main__":
    seed()
