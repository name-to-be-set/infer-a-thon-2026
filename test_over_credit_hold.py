"""Over-credit HOLD case from the simulator test card.

Yadav Corner Shop starts at Rs 7,500 outstanding against an Rs 8,000 limit.
Ten Aashirvaad Atta 10kg bags at Rs 420 each add Rs 4,200, bringing the
balance to Rs 11,700: Rs 3,700 over the limit, so the decision must be HOLD.
"""

import json
import unittest

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from app.models import Catalogue, Customer
from app.pipeline import decide


class OverCreditHoldTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add(Catalogue(
                id=4,
                sku="AATA-10KG",
                name="Aashirvaad Atta 10kg",
                aliases=json.dumps(["Aata 10kg"]),
                unit="bag",
                pack_size=10,
                price=420.0,
                unit_price=420.0,
                stock=12,
                stock_qty=12,
            ))
            session.add(Customer(
                id="C-005",
                name="Yadav Corner Shop",
                aliases=json.dumps(["Yadav Kirana Corner"]),
                credit_limit=8000.0,
                outstanding=7500.0,
                khata_balance=7500.0,
                overdue_days=5,
                overdue_amount=0.0,
                language="hi-en",
            ))
            session.commit()

    def _decide(self, qty):
        with Session(self.engine) as session:
            return decide.decide(
                session=session,
                customer_id="C-005",
                matched_items=[{
                    "sku": "AATA-10KG",
                    "name": "Aashirvaad Atta 10kg",
                    "qty": qty,
                    "unit": "bag",
                }],
                unmatched_items=[],
                ask_items=[],
                buyer_raw="Yadav Corner Shop",
            )

    def test_ten_bags_put_balance_3700_over_limit_and_hold(self):
        result = self._decide(10)
        self.assertEqual(result.status, "HOLD")
        self.assertAlmostEqual(result.total_value, 4200.0)
        self.assertTrue(result.needs_approval)
        joined = " ".join(result.reasons)
        self.assertIn("Total Rs. 11700", joined)
        self.assertIn("exceeds limit by Rs. 3700", joined)

    def test_one_bag_stays_within_limit(self):
        # 7,500 + 420 = 7,920, which is under the 8,000 limit.
        result = self._decide(1)
        self.assertNotIn("credit limit", " ".join(result.reasons).lower())
        self.assertNotEqual(result.status, "HOLD")


if __name__ == "__main__":
    unittest.main()
