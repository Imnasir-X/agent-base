"""Scripted solutions: each task done with office/tools.py, to prove it can be done."""
from office import tex_tools as x, tools as t  # noqa: I001


def _each(func, doc, items):
    for item in items:
        func(doc, *item)


def d01(d):
    _each(t.set_heading, d, [("Sales Overview", 1), ("Stock Position", 1), ("Problems", 1)])


def d03(d):
    t.insert_paragraph(d, "Next Steps", style="Heading 1")
    t.insert_paragraph(d, "Order packaging by 10 January.")


def d04(d):
    t.add_table(d, [["Saree", "Price"], ["Jamdani", "4500"], ["Cotton Tant", "850"], ["Silk", "3200"]],
                after="Prices are per piece")


def d06(d):
    t.set_heading(d, "ঈদ অফার", 1)
    t.replace_text(d, "১০%", "১৫%")


def d07(d):
    t.apply_style(d, "Shop Staff Handbook", "Title")
    t.set_heading(d, "Opening Hours", 1)
    t.set_heading(d, "Saturday", 2)


def x02(b):
    for i in range(2, 8):
        t.set_formula(b, "Sales", f"E{i}", f"=D{i}*0.05")


def x03(b):
    clean = [("Jamdani", 4500), ("Benarasi", 9200), ("Cotton Tant", 850), ("Silk", 3200), (None, None)]
    for i, (name, price) in enumerate(clean, 2):
        t.set_value(b, "Prices", f"A{i}", name)
        t.set_value(b, "Prices", f"B{i}", price)


def x04(b):
    t.set_value(b, "Expense", "A7", "Total")
    t.set_formula(b, "Expense", "B7", "=SUM(B2:B6)")


def x07(b):
    t.format_range(b, "Sales", "C2:D7", number_format='"৳" #,##0')
    t.format_range(b, "Sales", "A1:D1", bold=True, fill="FFD966")


def x08(b):
    t.add_sheet(b, "Summary", [["Total sales", "=SUM(Sales!D2:D7)"], ["Average sale", "=AVERAGE(Sales!D2:D7)"]])


def x09(b):
    for i in range(2, 6):
        t.set_formula(b, "Margin", f"D{i}", f"=IFERROR((B{i}-C{i})/C{i},0)")


def x10(b):
    t.set_value(b, "Stock", "D1", "Stock Value")
    for i in range(2, 6):
        t.set_formula(b, "Stock", f"D{i}", f"=B{i}*C{i}")
    t.set_value(b, "Stock", "A6", "Total")
    t.set_formula(b, "Stock", "D6", "=SUM(D2:D5)")


def p02(p):
    for title, body in [("The offer", ["15% off Jamdani", "Free delivery in Dhaka"]),
                        ("Timeline", ["Posts start 1 March", "Offer ends on Chand Raat"]),
                        ("Budget", ["Tk 25,000 for boosted posts"])]:
        t.add_slide(p, "Title and Content", title, body)


def p04(p):
    t.add_slide(p, "Title and Content", "Thank you", ["Order on 01700-000000"])


def p06(p):
    t.move_shape(p, 2, "Left", left=2, width=10)
    t.move_shape(p, 2, "Right", left=13, width=10)


def p07(p):
    t.set_text(p, 2, "body", ["Dhaka: Tk 70", "Outside: Tk 130"])


def p09(p):
    t.set_text(p, 2, "body", ["Orders: 236", "Returns: 9"])
    t.set_notes(p, 2, "Returns fell after we changed the packaging.")


SOLUTIONS = {
    "d01": d01,
    "d02": lambda d: t.replace_text(d, "Rahim Traders", "Rahim & Sons"),
    "d03": d03,
    "d04": d04,
    "d05": lambda d: t.set_cell(d, 0, 2, 1, "150"),
    "d06": d06,
    "d07": d07,
    "d08": lambda d: t.add_table(d, [["Who", "Task", "Due"], ["Nasrin", "Photograph new stock", "Thursday"],
                                     ["Karim", "Call courier about returns", "Tuesday"]], after="Action Items"),
    "d09": lambda d: t.insert_paragraph(d, "Unused casual leave does not carry over to the next year.",
                                        after="casual leave a year"),
    "d10": lambda d: t.replace_text(d, "3 March", "5 March"),
    "x01": lambda b: t.set_formula(b, "Sales", "D8", "=SUM(D2:D7)"),
    "x02": x02,
    "x03": x03,
    "x04": x04,
    "x05": lambda b: t.add_chart(b, "Monthly", "B1:B7", "A2:A7", "bar", "D2", "Monthly sales"),
    "x06": lambda b: t.add_chart(b, "Monthly", "B1:B7", "A2:A7", "line", "D2", "Sales trend"),
    "x07": x07,
    "x08": x08,
    "x09": x09,
    "x10": x10,
    "p01": lambda p: t.fit_text(p, 2, "Story"),
    "p02": p02,
    "p03": lambda p: t.set_notes(p, 2, "Ask the courier for waterproof bags and a fixed 4 pm pickup."),
    "p04": p04,
    "p05": lambda p: t.move_shape(p, 2, "Callout", left=8),
    "p06": p06,
    "p07": p07,
    "p08": lambda p: t.fit_text(p, 2, "Offer"),
    "p09": p09,
    "p10": lambda p: t.set_text(p, 1, "title", "Eid Collection 2027"),
    "t01": lambda d: x.edit_text(d, "m = \\frac{p - c}{p\n", "m = \\frac{p - c}{p}\n"),
    "t02": lambda d: x.edit_text(d, "\\ref{fig:delivery}", "\\ref{fig:deliveries}"),
    "t03": lambda d: x.edit_text(d, "closing.\n\\section{Contacts}", "closing.\n\\end{itemize}\n\\section{Contacts}"),
    "t04": lambda d: x.edit_text(d, "recieve", "receive"),
    "t05": lambda d: (x.add_section(d, "Limitations", "The data covers only three months. See Equation~\\ref{eq:speed}.",
                                    level=2, after="Results"),
                      x.add_equation(d, "v = d / t", after="as Figure~\\ref{fig:delivery} shows.", label="eq:speed")),
    "m01": lambda d: x.edit_text(d, "\\left(p_i - c_i$$", "\\left(p_i - c_i\\right)$$"),
    "m02": lambda d: x.add_section(d, "Quadratic formula", "$$x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}$$",
                                   level=2, after="Linear equations"),
    "m03": lambda d: x.add_table(d, [["Courier", "Rate"], ["Pathao", "60 taka"], ["RedX", "70 taka"],
                                     ["Steadfast", "80 taka"]], after="Check the courier rates."),
}


def solve(task: dict, path) -> None:
    doc = t.load(path)
    SOLUTIONS[task["id"]](doc)
    t.save(doc, path)
