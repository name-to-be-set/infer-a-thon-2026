import sys
sys.path.insert(0, r'.')

from app.main import run_pipeline
from app.database import engine, create_db_and_tables
from sqlmodel import Session, select
from app.models import Order

# Setup
create_db_and_tables()

# First, seed the database
from app.data.seed_data import seed
with Session(engine) as session:
    seed()
    session.commit()

# Create the order first
order_id = 'ORD-202612031553402157'
with Session(engine) as session:
    # Check if order already exists
    existing = session.get(Order, order_id)
    if existing:
        print(f"Order {order_id} already exists, status: {existing.status}")
    else:
        order = Order(
            id=order_id,
            source_type='text',
            buyer_raw='Sharma ji',
            raw_text='bhaiya Maggi 12 wala box 5, Surf 1kg 2 bhej dena kal',
            status='received',
        )
        session.add(order)
        session.commit()
        print(f"Created order {order_id} with status: {order.status}")

# Now try running the pipeline with the user's message
text = 'bhaiya Maggi 12 wala box 5, Surf 1kg 2 bhej dena kal'

print(f'\\nRunning pipeline for order {order_id}')
print(f'Text: {text}')
try:
    run_pipeline(order_id=order_id, msg_type='text', content=text, file_path=None)
    print('Pipeline completed successfully')
    
    # Check the order status
    with Session(engine) as session:
        order = session.get(Order, order_id)
        if order:
            print(f'\\nOrder status: {order.status}')
            print(f'Order decision: {order.decision}')
            print(f'Order decision_reasons: {order.decision_reasons}')
            print(f'Order buyer_raw: {order.buyer_raw}')
            print(f'Order customer_id: {order.customer_id}')
            print(f'Order status: {order.status}')
        else:
            print('Order not found')
except Exception as e:
    print(f'Pipeline error: {e}')
    import traceback
    traceback.print_exc()
