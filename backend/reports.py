"""ERP report definitions. Physical names are supplied by the ERP mapping."""
from sqlalchemy import MetaData, Table, select, func, and_, extract

REPORTS = {
    "product_revenue": ("Top products by revenue", "SELECT_JOIN"),
    "customer_revenue": ("Revenue by customer", "SELECT_JOIN"),
    "order_status": ("Order count by status", "SELECT_AGGREGATE"),
    "monthly_revenue": ("Monthly sales revenue", "SELECT_TEMPORAL"),
    "recent_orders": ("Recent orders", "SELECT_JOIN"),
    "average_order": ("Average order value by region", "SELECT_AGGREGATE"),
    "stock": ("Inventory on hand by product", "SELECT_JOIN"),
    "low_stock": ("Low stock products", "SELECT_SIMPLE"),
    "supplier_spend": ("Purchase spending by supplier", "SELECT_JOIN"),
    "purchase_monthly": ("Monthly purchase spending", "SELECT_TEMPORAL"),
    "outstanding": ("Outstanding order balances", "SELECT_JOIN"),
    "payment_monthly": ("Monthly payments received", "SELECT_TEMPORAL"),
}

DEPENDENCIES = {
    "product_revenue":["products","items","orders"],
    "customer_revenue":["customers","orders"],
    "order_status":["orders"], "monthly_revenue":["orders"],
    "recent_orders":["orders","customers"], "average_order":["orders","customers"],
    "stock":["inventory","products"], "low_stock":["inventory","products"],
    "supplier_spend":["purchases","suppliers"], "purchase_monthly":["purchases"],
    "outstanding":["orders","customers","payments"], "payment_monthly":["payments"]
}

class Reports:
    def __init__(self, engine, mapping):
        self.tables = {}
        self.columns = {}
        meta = MetaData()
        for entity, spec in mapping["entities"].items():
            table = Table(spec["table"], meta, schema=spec.get("schema"), autoload_with=engine)
            self.tables[entity] = table
            for logical, physical in spec["columns"].items():
                self.columns[entity, logical] = table.c[physical]

    def link(self, report):
        entities=DEPENDENCIES[report]
        return {"resolved_tables":[self.tables[e].fullname for e in entities],
                "resolved_columns":[f"{self.tables[e].fullname}.{col.name}"
                    for (e,_),col in self.columns.items() if e in entities],
                "ambiguities":[]}

    def statement(self, report, start=None, end=None, limit=100):
        c = lambda e, k: self.columns[e, k]
        o = lambda k: c("orders", k)
        p = lambda k: c("products", k)
        i = lambda k: c("items", k)
        u = lambda k: c("customers", k)
        v = lambda k: c("purchases", k)
        t = lambda k: c("payments", k)
        table = self.tables
        date = None
        if report in ("product_revenue","customer_revenue","order_status","monthly_revenue",
                      "recent_orders","average_order","outstanding"):
            date = o("ordered_at")
        if report == "product_revenue":
            total = func.sum(i("amount")).label("revenue")
            s = select(p("name").label("product"), total).select_from(
                table["items"].join(table["products"], i("product_id")==p("id"))
                .join(table["orders"], i("order_id")==o("id"))
            ).group_by(p("name")).order_by(total.desc())
        elif report == "customer_revenue":
            total = func.sum(o("total")).label("revenue")
            s = select(u("name").label("customer"), total).select_from(
                table["orders"].join(table["customers"], o("customer_id")==u("id"))
            ).group_by(u("name")).order_by(total.desc())
        elif report == "order_status":
            s = select(o("status").label("status"), func.count().label("orders")).group_by(o("status"))
        elif report in ("monthly_revenue", "purchase_monthly", "payment_monthly"):
            if report == "purchase_monthly":
                date, value = v("ordered_at"), v("total")
            elif report == "payment_monthly":
                date, value = t("paid_at"), t("amount")
            else:
                value = o("total")
            year, month = extract("year",date), extract("month",date)
            s = select(year.label("year"), month.label("month"), func.sum(value).label("total")).group_by(year,month).order_by(year,month)
        elif report == "recent_orders":
            s = select(o("id").label("order_id"), u("name").label("customer"), date.label("ordered_at"),
                o("status").label("status"), o("total").label("total")).select_from(
                table["orders"].join(table["customers"], o("customer_id")==u("id"))).order_by(date.desc(),o("id").desc())
        elif report == "average_order":
            s = select(u("region").label("region"),func.avg(o("total")).label("average_order")).select_from(
                table["orders"].join(table["customers"],o("customer_id")==u("id"))).group_by(u("region"))
        elif report in ("stock","low_stock"):
            stock = c("inventory","on_hand")
            s = select(p("name").label("product"),stock.label("on_hand")).select_from(
                table["inventory"].join(table["products"],c("inventory","product_id")==p("id"))).order_by(stock)
            if report == "low_stock":
                s = s.where(stock < 20)
            date = c("inventory","updated_at")
        elif report == "supplier_spend":
            supplier = c("suppliers","name")
            total = func.sum(v("total")).label("spend")
            s = select(supplier.label("supplier"), total).select_from(
                table["purchases"].join(table["suppliers"],v("supplier_id")==c("suppliers","id"))
            ).group_by(supplier).order_by(total.desc())
            date = v("ordered_at")
        elif report == "outstanding":
            paid = select(t("order_id").label("order_id"),func.sum(t("amount")).label("paid")).group_by(t("order_id")).subquery()
            balance = (o("total")-func.coalesce(paid.c.paid,0)).label("balance")
            s = select(o("id").label("order_id"),u("name").label("customer"),balance).select_from(
                table["orders"].join(table["customers"],o("customer_id")==u("id"))
                .outerjoin(paid,o("id")==paid.c.order_id)).where(balance > 0).order_by(balance.desc())
        else:
            raise ValueError("Unknown report")
        if start is not None and date is not None:
            s = s.where(date >= start)
        if end is not None and date is not None:
            s = s.where(date < end)
        return s.limit(limit)
