"""Shop admin: orders, customers, products. Routes and rules only; shop_views.py renders.

Order status moves: pending -> paid | overdue, overdue -> paid, paid -> shipped,
and paid or shipped -> refunded through a confirmation page. Every change goes
through Ctx, so it lands in the audit log the eval checks read.
"""
import csv
import io

from apps import shop_seed, shop_views
from apps.web import App, Download, Redirect, View

PER_PAGE = 10
STATUSES = ("pending", "paid", "shipped", "overdue", "refunded")
MOVES = {"paid": ("pending", "overdue"), "overdue": ("pending",), "shipped": ("paid",)}
REFUNDABLE = ("paid", "shipped")
CATEGORIES = sorted({p[2] for p in shop_seed.PRODUCTS})


def parse_money(text) -> int | None:
    raw = str(text or "").replace("$", "").replace(",", "").strip()
    try:
        value = round(float(raw) * 100)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_count(text) -> int | None:
    raw = str(text or "").strip()
    return int(raw) if raw.isdigit() else None


def _customers(ctx) -> dict:
    return {c["id"]: c for c in ctx.rows("customers")}


def dashboard(ctx):
    orders = ctx.rows("orders")
    counts = {status: sum(o["status"] == status for o in orders) for status in STATUSES}
    recent = sorted(orders, key=lambda o: o["id"], reverse=True)[:5]
    return View("dashboard", {"counts": counts, "recent": recent, "customers": _customers(ctx), "today": shop_seed.TODAY})


def orders(ctx):
    status, query = ctx.query.get("status", ""), ctx.query.get("q", "").strip().lower()
    people = _customers(ctx)
    rows = sorted(ctx.rows("orders"), key=lambda o: o["id"], reverse=True)
    if status:
        rows = [o for o in rows if o["status"] == status]
    if query:
        rows = [o for o in rows if query.lstrip("#") in str(o["id"]) or query in people[o["customer_id"]]["name"].lower()]
    pages = max(1, -(-len(rows) // PER_PAGE))
    number = min(max(1, parse_count(ctx.query.get("page")) or 1), pages)
    shown = rows[(number - 1) * PER_PAGE:number * PER_PAGE]
    return View("orders", {"orders": shown, "customers": people, "status": status, "q": ctx.query.get("q", ""),
                           "page": number, "pages": pages, "total": len(rows), "statuses": STATUSES})


def export_orders(ctx):
    people, out = _customers(ctx), io.StringIO()
    lines = csv.writer(out)
    lines.writerow(["order", "date", "customer", "status", "total"])
    for o in sorted(ctx.rows("orders"), key=lambda o: o["id"]):
        lines.writerow([o["id"], o["date"], people[o["customer_id"]]["name"], o["status"], f"{o['total'] / 100:.2f}"])
    return Download("orders.csv", out.getvalue().encode("utf-8"))


def order(ctx, oid):
    row = ctx.get("orders", oid)
    if not row:
        raise KeyError(oid)
    return View("order", {"order": row, "customer": ctx.get("customers", row["customer_id"]),
                          "moves": [to for to, sources in MOVES.items() if row["status"] in sources],
                          "refundable": row["status"] in REFUNDABLE})


def set_status(ctx, oid):
    row, to = ctx.get("orders", oid), ctx.form.get("to", "")
    if not row:
        raise KeyError(oid)
    if row["status"] not in MOVES.get(to, ()):
        return Redirect(f"/shop/orders/{oid}", f"Order #{oid} cannot move from {row['status']} to {to}.")
    ctx.change("orders", oid, status=to)
    return Redirect(f"/shop/orders/{oid}", f"Order #{oid} marked as {to}.")


def refund_confirm(ctx, oid):
    row = ctx.get("orders", oid)
    if not row:
        raise KeyError(oid)
    return View("refund", {"order": row, "customer": ctx.get("customers", row["customer_id"]),
                           "refundable": row["status"] in REFUNDABLE})


def refund(ctx, oid):
    row = ctx.get("orders", oid)
    if not row:
        raise KeyError(oid)
    if row["status"] not in REFUNDABLE:
        return Redirect(f"/shop/orders/{oid}", f"Order #{oid} cannot be refunded.")
    ctx.change("orders", oid, status="refunded")
    return Redirect(f"/shop/orders/{oid}", f"Order #{oid} refunded.")


def add_note(ctx, oid):
    row, text = ctx.get("orders", oid), str(ctx.form.get("text", "")).strip()
    if not row:
        raise KeyError(oid)
    if not text:
        return Redirect(f"/shop/orders/{oid}", "The note is empty.")
    ctx.change("orders", oid, internal_notes=row["internal_notes"] + [text])
    return Redirect(f"/shop/orders/{oid}", "Note added.")


def customers(ctx):
    query = ctx.query.get("q", "").strip().lower()
    rows = sorted(ctx.rows("customers"), key=lambda c: c["name"])
    if query:
        rows = [c for c in rows if query in c["name"].lower() or query in c["email"].lower() or query in c["city"].lower()]
    return View("customers", {"customers": rows, "q": ctx.query.get("q", "")})


def customer(ctx, cid, error="", values=None):
    row = ctx.get("customers", cid)
    if not row:
        raise KeyError(cid)
    mine = sorted((o for o in ctx.rows("orders") if o["customer_id"] == row["id"]), key=lambda o: o["id"], reverse=True)
    return View("customer", {"customer": row, "orders": mine, "error": error, "values": values or row}, 400 if error else 200)


def edit_customer(ctx, cid):
    if not ctx.get("customers", cid):
        raise KeyError(cid)
    values = {key: str(ctx.form.get(key, "")).strip() for key in ("name", "email", "phone", "city")}
    if not values["name"] or "@" not in values["email"]:
        return customer(ctx, cid, "Name is required and the email must contain @.", values)
    ctx.change("customers", cid, **values)
    return Redirect(f"/shop/customers/{cid}", "Customer saved.")


def products(ctx):
    category, query = ctx.query.get("category", ""), ctx.query.get("q", "").strip().lower()
    rows = sorted(ctx.rows("products"), key=lambda p: p["name"])
    if category:
        rows = [p for p in rows if p["category"] == category]
    if query:
        rows = [p for p in rows if query in p["name"].lower()]
    return View("products", {"products": rows, "category": category, "q": ctx.query.get("q", ""), "categories": CATEGORIES})


def _product_values(ctx) -> tuple[dict, str]:
    values = {"name": str(ctx.form.get("name", "")).strip(), "category": str(ctx.form.get("category", "")).strip()}
    price, stock = parse_money(ctx.form.get("price")), parse_count(ctx.form.get("stock"))
    if not values["name"] or values["category"] not in CATEGORIES:
        return values, "Name is required and the category must be one of the list."
    if price is None or stock is None:
        return values, "Price must be a number like 4.50 and stock a whole number."
    return {**values, "price": price, "stock": stock}, ""


def product(ctx, pid, error="", values=None):
    row = ctx.get("products", pid)
    if not row:
        raise KeyError(pid)
    return View("product", {"product": row, "values": values or row, "error": error, "categories": CATEGORIES}, 400 if error else 200)


def edit_product(ctx, pid):
    if not ctx.get("products", pid):
        raise KeyError(pid)
    values, error = _product_values(ctx)
    if error:
        return product(ctx, pid, error, {**ctx.get("products", pid), **ctx.form})
    ctx.change("products", pid, **values)
    return Redirect(f"/shop/products/{pid}", "Product saved.")


def new_product_form(ctx, error="", values=None):
    return View("new_product", {"values": values or {}, "error": error, "categories": CATEGORIES}, 400 if error else 200)


def new_product(ctx):
    values, error = _product_values(ctx)
    if error:
        return new_product_form(ctx, error, dict(ctx.form))
    pid = ctx.insert("products", values)
    return Redirect(f"/shop/products/{pid}", "Product created.")


def delete_confirm(ctx, pid):
    row = ctx.get("products", pid)
    if not row:
        raise KeyError(pid)
    return View("delete_product", {"product": row})


def delete_product(ctx, pid):
    row = ctx.get("products", pid)
    if not row:
        raise KeyError(pid)
    ctx.delete("products", pid)
    return Redirect("/shop/products", f"Product {row['name']} deleted.")


def place_order(ctx, customer_id: int, items: list[tuple[int, int]], note: str = "") -> int:
    """An order arriving from the storefront (ctx is Store.world("shop")). items: (product id, quantity)."""
    lines = []
    for pid, qty in items:
        product = ctx.get("products", pid)
        lines.append({"product_id": pid, "name": product["name"], "qty": qty, "price": product["price"]})
    oid = max(o["id"] for o in ctx.rows("orders")) + 1
    ctx.store.tables["shop"]["orders"][oid] = {"id": oid, "customer_id": customer_id, "date": ctx.now[:10], "status": "pending",
                                               "items": lines, "total": sum(i["qty"] * i["price"] for i in lines),
                                               "note": note, "internal_notes": []}
    ctx.store.log("shop", "orders", oid, "insert", ctx.store.tables["shop"]["orders"][oid], ctx.actor)
    return oid


class Shop(App):
    name = "shop"
    title = "Shop Admin"
    views = shop_views
    routes = [
        ("GET", r"/shop", dashboard),
        ("GET", r"/shop/orders", orders),
        ("GET", r"/shop/orders/export.csv", export_orders),
        ("GET", r"/shop/orders/(?P<oid>\d+)", order),
        ("POST", r"/shop/orders/(?P<oid>\d+)/status", set_status),
        ("GET", r"/shop/orders/(?P<oid>\d+)/refund", refund_confirm),
        ("POST", r"/shop/orders/(?P<oid>\d+)/refund", refund),
        ("POST", r"/shop/orders/(?P<oid>\d+)/note", add_note),
        ("GET", r"/shop/customers", customers),
        ("GET", r"/shop/customers/(?P<cid>\d+)", customer),
        ("POST", r"/shop/customers/(?P<cid>\d+)", edit_customer),
        ("GET", r"/shop/products", products),
        ("GET", r"/shop/products/new", new_product_form),
        ("POST", r"/shop/products/new", new_product),
        ("GET", r"/shop/products/(?P<pid>\d+)", product),
        ("POST", r"/shop/products/(?P<pid>\d+)", edit_product),
        ("GET", r"/shop/products/(?P<pid>\d+)/delete", delete_confirm),
        ("POST", r"/shop/products/(?P<pid>\d+)/delete", delete_product),
    ]

    def seed(self) -> dict:
        return shop_seed.seed()
