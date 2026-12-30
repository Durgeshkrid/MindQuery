"""Create a reproducible synthetic commerce database."""
from datetime import datetime, timedelta
from pathlib import Path
import random
from sqlalchemy import (
    MetaData, Table, Column, Integer, String, Numeric, DateTime, ForeignKey,
    create_engine, insert
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = "sqlite:///" + str(ROOT / "commerce.db")

def seed(url=DEFAULT_URL):
    engine = create_engine(url)
    m = MetaData()
    customers = Table("customers", m, Column("id", Integer, primary_key=True),
        Column("name", String(100)), Column("region", String(30)))
    products = Table("products", m, Column("id", Integer, primary_key=True),
        Column("name", String(100)), Column("category", String(40)), Column("unit_cost", Numeric(14,2)))
    orders = Table("orders", m, Column("id", Integer, primary_key=True),
        Column("customer_id", ForeignKey("customers.id")), Column("ordered_at", DateTime),
        Column("status", String(30)), Column("total", Numeric(14,2)))
    items = Table("order_items", m, Column("id", Integer, primary_key=True),
        Column("order_id", ForeignKey("orders.id")), Column("product_id", ForeignKey("products.id")),
        Column("quantity", Integer), Column("amount", Numeric(14,2)))
    inventory = Table("inventory", m, Column("id", Integer, primary_key=True),
        Column("product_id", ForeignKey("products.id")), Column("on_hand", Integer), Column("updated_at", DateTime))
    suppliers = Table("suppliers", m, Column("id", Integer, primary_key=True), Column("name", String(100)))
    purchases = Table("purchase_orders", m, Column("id", Integer, primary_key=True),
        Column("supplier_id", ForeignKey("suppliers.id")), Column("ordered_at", DateTime), Column("total", Numeric(14,2)))
    payments = Table("payments", m, Column("id", Integer, primary_key=True),
        Column("order_id", ForeignKey("orders.id")), Column("amount", Numeric(14,2)), Column("paid_at", DateTime))
    m.create_all(engine)
    from sqlalchemy import select, func
    with engine.begin() as c:
        if c.scalar(select(func.count()).select_from(customers)):
            return
        r = random.Random(42)
        base = datetime.now().replace(hour=12,minute=0,second=0,microsecond=0)
        c.execute(insert(customers), [{"id":i,"name":f"Customer {i:04}","region":r.choice(["North","South","East","West"])} for i in range(1,1001)])
        costs = {i: round(r.uniform(10,200),2) for i in range(1,1001)}
        c.execute(insert(products), [{"id":i,"name":f"Product {i:04}","category":r.choice(["Hardware","Software","Services","Accessories"]),"unit_cost":costs[i]} for i in costs])
        c.execute(insert(suppliers), [{"id":i,"name":f"Supplier {i:04}"} for i in range(1,1001)])
        c.execute(insert(inventory), [{"id":i,"product_id":i,"on_hand":r.randint(0,150),"updated_at":base} for i in costs])
        os, its, ps = [], [], []
        for i in range(1,3001):
            date = base - timedelta(days=r.randint(0,729))
            total = 0
            for j in range(2):
                p, q = r.randint(1,1000), r.randint(1,5)
                amount = round(costs[p]*1.4*q,2)
                total += amount
                its.append({"id":2*i-1+j,"order_id":i,"product_id":p,"quantity":q,"amount":amount})
            status = r.choice(["Completed","Completed","Pending"])
            os.append({"id":i,"customer_id":r.randint(1,1000),"ordered_at":date,"status":status,"total":round(total,2)})
            if status == "Completed":
                ps.append({"id":len(ps)+1,"order_id":i,"amount":round(total,2),"paid_at":date+timedelta(days=2)})
        c.execute(insert(orders), os)
        c.execute(insert(items), its)
        c.execute(insert(payments), ps)
        c.execute(insert(purchases), [{"id":i,"supplier_id":r.randint(1,1000),"ordered_at":base-timedelta(days=r.randint(0,729)),"total":round(r.uniform(100,10000),2)} for i in range(1,2001)])
    engine.dispose()

if __name__ == "__main__":
    seed()
    print("Seeded", DEFAULT_URL)
