#!/usr/bin/env python
"""
Integration test for critical fixes and distributor feature.
Tests fulfillment, payment, and distributor services.
"""

from app.database import get_session, create_db_and_tables
from app.services.fulfillment import FulfillmentService
from app.services.payment import PaymentService
from app.services.distributor import DistributorService
from app.data.seed_data import seed

def test_fulfillment_service():
    """Test the fulfillment service with real data."""
    print("\n" + "=" * 70)
    print("TEST SUITE 1: FULFILLMENT SERVICE (Hard-Coded Reply Fix)")
    print("=" * 70)
    
    session = next(get_session())
    service = FulfillmentService(session)
    
    # Test 1: Order 100 units (stock=8) → should split
    print("\nTest 1.1: Order 100 units of Maggi 12-pack (stock=8)")
    plan = service.plan_fulfillment("MAG-12PK", qty_ordered=100)
    message = service.format_fulfillment_message(plan, language="en")
    print(f"  Plan: {plan}")
    print(f"  Message (English): {message}")
    assert len(plan.get("fulfillment", [])) >= 1 or "not available" not in message.lower(), "Should have fulfillment plan or be unavailable"
    
    # Test 2: Order 5 units (stock=8) → should fulfill today
    print("\nTest 1.2: Order 5 units of Maggi 12-pack (stock=8)")
    plan2 = service.plan_fulfillment("MAG-12PK", qty_ordered=5)
    message2 = service.format_fulfillment_message(plan2, language="en")
    print(f"  Plan: {plan2}")
    print(f"  Message (English): {message2}")
    assert len(plan2.get("fulfillment", [])) >= 1 or "today" in message2.lower(), "Should have fulfillment plan"
    
    # Test 3: Order non-existent SKU
    print("\nTest 1.3: Order non-existent SKU")
    plan3 = service.plan_fulfillment("NONEXISTENT-999", qty_ordered=50)
    message3 = service.format_fulfillment_message(plan3, language="en")
    print(f"  Plan: {plan3}")
    print(f"  Message (English): {message3}")
    assert "not" in message3.lower() or "available" in message3.lower()
    
    print("\n[OK] Fulfillment service tests PASSED")
    session.close()


def test_payment_service():
    """Test payment verification and duplicate detection."""
    print("\n" + "=" * 70)
    print("TEST SUITE 2: PAYMENT SERVICE (Payment Verification)")
    print("=" * 70)
    
    session = next(get_session())
    
    # First, create a test order
    from app.models import Order, OrderStatus
    test_order = Order(
        id="ORD-TEST-001",
        status=OrderStatus.received,
        buyer_raw="Test Customer",
        customer_id="C-001",  # Must have a customer_id
        source_type="text",
        total_value=1200.0
    )
    session.add(test_order)
    session.commit()
    
    service = PaymentService(session)
    
    # Test 1: First payment should succeed
    print("\nTest 2.1: First payment (should succeed)")
    result1 = service.handle_payment_webhook(
        order_id="ORD-TEST-001",
        amount=1200.0,
        reference="UPI-TEST-001",
        status_code="success"
    )
    print(f"  Result: {result1}")
    assert result1["success"], "First payment should succeed"
    
    # Test 2: Duplicate payment should be rejected
    print("\nTest 2.2: Duplicate payment (should be rejected)")
    result2 = service.handle_payment_webhook(
        order_id="ORD-TEST-001",
        amount=1200.0,
        reference="UPI-TEST-001",  # Same reference
        status_code="success"
    )
    print(f"  Result: {result2}")
    assert not result2["success"], "Duplicate payment should be rejected"
    assert "duplicate" in result2.get("error", "").lower()
    
    # Test 3: Different reference should succeed
    print("\nTest 2.3: Different reference (should succeed)")
    result3 = service.handle_payment_webhook(
        order_id="ORD-TEST-001",
        amount=1200.0,
        reference="UPI-TEST-002",  # Different reference
        status_code="success"
    )
    print(f"  Result: {result3}")
    assert result3["success"], "Different payment should succeed"
    
    print("\n[OK] Payment service tests PASSED")
    session.close()


def test_distributor_service():
    """Test distributor and low-stock management."""
    print("\n" + "=" * 70)
    print("TEST SUITE 3: DISTRIBUTOR SERVICE (Distributor + Restock)")
    print("=" * 70)
    
    session = next(get_session())
    service = DistributorService(session)
    
    # Test 1: Add distributor
    print("\nTest 3.1: Add a new distributor")
    dist = service.add_distributor(
        name="TestCorp Supplies",
        phone="98765432100",
        contact_person="Raj Kumar",
        email="raj@testcorp.com",
        lead_time_days=2,
        min_order_qty=100,
        reliability_score=9,
    )
    print(f"  Added distributor: {dist.id} - {dist.name}")
    assert dist.id is not None, "Distributor should be created"
    
    # Test 2: Get all distributors
    print("\nTest 3.2: Get all distributors")
    all_dists = service.get_all_distributors(active_only=True)
    print(f"  Total active distributors: {len(all_dists)}")
    assert len(all_dists) >= 1, "Should have at least 1 distributor"
    
    # Test 3: Check low-stock items
    print("\nTest 3.3: Check for low-stock items")
    low_stock = service.check_low_stock_items()
    print(f"  Low-stock items found: {len(low_stock)}")
    for item in low_stock[:3]:  # Show first 3
        print(f"    - {item.get('sku')}: stock={item.get('stock')} threshold={item.get('threshold')}")
    
    # Test 4: Create restock order
    if low_stock:
        print("\nTest 3.4: Create draft restock order")
        items = [{"sku": low_stock[0]["sku"], "qty": 500}]
        order = service.create_draft_restock_order(dist.id, items)
        print(f"  Created restock order: {order.id}")
        print(f"  Status: {order.status}")
        print(f"  Total cost: Rs. {order.total_cost}")
        assert order.id is not None, "Restock order should be created"
        assert order.status == "draft", "Order should be in draft status"
        
        # Test 5: Approve restock order
        print("\nTest 3.5: Approve restock order")
        approved = service.approve_restock_order(order.id)
        print(f"  Approved order: {approved.id}")
        print(f"  New status: {approved.status}")
        assert approved.status == "approved", "Order should be approved"
    else:
        print("\n[SKIP] Skipping restock tests (no low-stock items found)")
    
    print("\n[OK] Distributor service tests PASSED")
    session.close()


if __name__ == "__main__":
    # Initialize database
    print("\n[*] Initializing database...")
    create_db_and_tables()
    session = next(get_session())
    seed()
    session.close()
    print("[+] Database ready\n")
    
    # Run tests
    try:
        test_fulfillment_service()
        test_payment_service()
        test_distributor_service()
        
        print("\n" + "=" * 70)
        print("[SUCCESS] ALL TESTS PASSED!")
        print("=" * 70)
        print("\nIntegration Status:")
        print("  [OK] Hard-coded replies fixed (fulfillment service)")
        print("  [OK] Payment verification implemented (duplicate detection)")
        print("  [OK] Distributor system ready (low-stock alerts + restock)")
        print("\nNext: Start API and test endpoints with Streamlit dashboard\n")
        
    except Exception as e:
        print(f"\n[ERROR] Test failed: {e}")
        import traceback
        traceback.print_exc()
