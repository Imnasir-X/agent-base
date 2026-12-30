"""Shop admin pages as plain HTML. Replace this module to restyle the app; shop.py stays."""
from apps.html import area, button, choose, esc, field, form, link, money, page, search, table
from apps.web import url_with

NAV = [("/shop", "Dashboard"), ("/shop/orders", "Orders"), ("/shop/customers", "Customers"), ("/shop/products", "Products")]
LABEL = {"paid": "Mark as paid", "shipped": "Mark as shipped", "overdue": "Mark as overdue"}


def render(name: str, data: dict, flash: str = "", path: str = "") -> str:
    title, body = globals()["_" + name](**data)
    return page("Shop Admin", title, NAV, body, flash)


def _order_rows(orders, customers) -> list:
    return [[link(f"/shop/orders/{o['id']}", f"#{o['id']}"), esc(o["date"]), esc(customers[o["customer_id"]]["name"]),
             esc(o["status"]), esc(money(o["total"]))] for o in orders]


def _dashboard(counts, recent, customers, today):
    stats = table(["Status", "Orders"], [[link(url_with("/shop/orders", status=s), s.capitalize()), esc(n)] for s, n in counts.items()],
                  "Orders by status")
    latest = table(["Order", "Date", "Customer", "Status", "Total"], _order_rows(recent, customers), "Latest orders")
    return "Dashboard", f'<p class="muted">Today is {esc(today.strftime("%A, %d %B %Y"))}.</p>{stats}{latest}'


def _orders(orders, customers, status, q, page, pages, total, statuses):
    options = [("", "All statuses")] + [(s, s.capitalize()) for s in statuses]
    finder = search("/shop/orders", "Search orders (number or customer)", "q", q, choose("Status", "status", options, status), "Filter")
    pager = []
    if page > 1:
        pager.append(link(url_with("/shop/orders", status=status, q=q, page=page - 1), "Previous page"))
    if page < pages:
        pager.append(link(url_with("/shop/orders", status=status, q=q, page=page + 1), "Next page"))
    rows = table(["Order", "Date", "Customer", "Status", "Total"], _order_rows(orders, customers))
    summary = f'<p class="muted">{esc(total)} orders, page {esc(page)} of {esc(pages)}, newest first. {link("/shop/orders/export.csv", "Export all as CSV")}</p>'
    return "Orders", finder + summary + rows + f'<nav class="pager">{"".join(pager)}</nav>'


def _order(order, customer, moves, refundable):
    items = table(["Product", "Quantity", "Unit price", "Line total"],
                  [[esc(i["name"]), esc(i["qty"]), esc(money(i["price"])), esc(money(i["qty"] * i["price"]))] for i in order["items"]])
    who = link("/shop/customers/" + str(customer["id"]), customer["name"])
    facts = (f"<p>Placed on {esc(order['date'])} by {who}. "
             f"Status: <strong>{esc(order['status'])}</strong>. Total: {esc(money(order['total']))}.</p>")
    note = f'<h2>Customer note</h2><p class="note">{esc(order["note"])}</p>' if order["note"] else ""
    notes = "".join(f"<li>{esc(n)}</li>" for n in order["internal_notes"]) or "<li>None yet.</li>"
    actions = "".join(button(f"/shop/orders/{order['id']}/status", LABEL[to], {"to": to}) for to in moves)
    if refundable:
        actions += link(f"/shop/orders/{order['id']}/refund", "Refund order")
    act = f"<h2>Actions</h2><p>{actions}</p>" if actions else "<p class=\"muted\">No status changes are possible.</p>"
    add = form(f"/shop/orders/{order['id']}/note", area("Internal note", "text"), "Add note")
    return f"Order #{order['id']}", facts + items + note + act + f"<h2>Internal notes</h2><ul>{notes}</ul>" + add


def _refund(order, customer, refundable):
    if not refundable:
        return f"Refund order #{order['id']}", f"<p>Order #{esc(order['id'])} is {esc(order['status'])} and cannot be refunded.</p>"
    body = (f"<p>Refund {esc(money(order['total']))} to {esc(customer['name'])} for order #{esc(order['id'])}? "
            "This cannot be undone.</p>" + button(f"/shop/orders/{order['id']}/refund", "Confirm refund")
            + link(f"/shop/orders/{order['id']}", "Cancel"))
    return f"Refund order #{order['id']}", body


def _customers(customers, q):
    rows = [[link(f"/shop/customers/{c['id']}", c["name"]), esc(c["email"]), esc(c["city"])] for c in customers]
    return "Customers", search("/shop/customers", "Search customers", "q", q) + table(["Name", "Email", "City"], rows)


def _customer(customer, orders, error, values):
    err = f'<p role="alert">{esc(error)}</p>' if error else ""
    fields = "".join(field(label, key, values.get(key, "")) for key, label in
                     (("name", "Name"), ("email", "Email"), ("phone", "Phone"), ("city", "City")))
    edit = form(f"/shop/customers/{customer['id']}", fields, "Save customer")
    history = table(["Order", "Date", "Status", "Total"],
                    [[link(f"/shop/orders/{o['id']}", f"#{o['id']}"), esc(o["date"]), esc(o["status"]), esc(money(o["total"]))] for o in orders],
                    "Orders")
    return customer["name"], err + edit + history


def _products(products, category, q, categories):
    finder = search("/shop/products", "Search products", "q", q,
                    choose("Category", "category", [("", "All categories")] + categories, category), "Filter")
    rows = [[link(f"/shop/products/{p['id']}", p["name"]), esc(p["category"]), esc(money(p["price"])), esc(p["stock"])] for p in products]
    return "Products", finder + f"<p>{link('/shop/products/new', 'Add product')}</p>" + table(["Name", "Category", "Price", "Stock"], rows)


def _product_fields(values, categories) -> str:
    price = values.get("price", "")
    shown = f"{price / 100:.2f}" if isinstance(price, int) else price
    return (field("Name", "name", values.get("name", "")) + choose("Category", "category", categories, values.get("category", ""))
            + field("Price", "price", shown) + field("Stock", "stock", values.get("stock", "")))


def _product(product, values, error, categories):
    err = f'<p role="alert">{esc(error)}</p>' if error else ""
    edit = form(f"/shop/products/{product['id']}", _product_fields(values, categories), "Save product")
    remove = link("/shop/products/" + str(product["id"]) + "/delete", "Delete product")
    return product["name"], err + edit + f"<p>{remove}</p>"


def _new_product(values, error, categories):
    err = f'<p role="alert">{esc(error)}</p>' if error else ""
    return "New product", err + form("/shop/products/new", _product_fields(values, categories), "Create product")


def _delete_product(product):
    body = (f"<p>Delete {esc(product['name'])} from the catalogue? This cannot be undone.</p>"
            + button(f"/shop/products/{product['id']}/delete", "Delete product") + link(f"/shop/products/{product['id']}", "Cancel"))
    return f"Delete {product['name']}", body
