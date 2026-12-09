"""Deterministic synthetic source data for Use-Case-10 (Unused Billing & LTC Flip Tracking).

Every source system the requirement names gets a bronze table (<= 100 rows each, seed 1010, as-of 2026-12-09):

  bronze_customer_master            Customer Master (customer type, country, CS owner, sales rep, country manager)
  bronze_ref_fx_rates               Treasury month-end FX rates (doc currency -> USD) used for the USD exposure
  bronze_unused_billing_lines       the legacy Excel flagging workbooks (regional extracts, incl. 2 duplicate rows)
  bronze_sales_order_history        Sales Order History (order-management header: case date, surgeon, PO, rep, channel)
  bronze_ltc_consignment_agreements LTC Consignment Agreements (header)
  bronze_ltc_agreement_lines        LTC agreement schedule lines; a line with source SO/line + flip date = an LTC flip
  bronze_business_comments          Business Comments as written back by the legacy Power Apps form
  bronze_jde_f4101_item_master      JDE F4101 Item Master
  bronze_jde_f4211_sales_order_detail JDE F4211 Sales Order Detail (billed lines, credit orders)
  bronze_jde_f41021_item_location   JDE F41021 Item Location (consignment stock at customer consignment locations)
  bronze_jde_f03b11_customer_ledger JDE F03B11 Customer Ledger (invoices RI, credit memos RM)

The scenarios the app must handle are built in on purpose (and asserted in tests/test_generate.py):
partial usage, cancelled surgeries, kits not fully used, duplicate workbook rows, workbook quantity that disagrees with
JDE, a workbook still "Open" although JDE already posted the credit memo, LTC flips spread over Aug-Dec 2026 (6 in
November, the "last month" of the as-of date), a flip under an expired agreement, a flip whose consignment stock is
missing, and open lines in every ageing bucket in every country (Canada carries six 90+ lines).

Nothing here is real: customers, people, orders and invoices are fictional; SKUs follow Stryker-style numbering only.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

SEED = 1010
AS_OF = date(2026, 12, 9)
KCOO = "00100"  # JDE order company

# --------------------------------------------------------------------------------------------- reference data
COUNTRIES = {
    # code: (name, region, currency, usd_rate, country manager, consignment branch/plant)
    "US": ("United States", "North America", "USD", 1.0, "Daniel Okafor", "CNSUS01"),
    "CA": ("Canada", "North America", "CAD", 0.72, "Genevieve Roy", "CNSCA01"),
    "GB": ("United Kingdom", "EMEA", "GBP", 1.27, "Oliver Bennett", "CNSGB01"),
    "DE": ("Germany", "EMEA", "EUR", 1.08, "Katrin Vogel", "CNSDE01"),
    "AU": ("Australia", "APAC", "AUD", 0.66, "Liam Gallagher", "CNSAU01"),
    "JP": ("Japan", "APAC", "JPY", 0.0067, "Haruto Sato", "CNSJP01"),
}
FX_LOCAL_PER_USD_PRICE = {"USD": 1.0, "CAD": 1.36, "GBP": 0.79, "EUR": 0.93, "AUD": 1.52, "JPY": 150.0}

CS_OWNERS = {
    "US": ["Megan Alvarez", "Tyler Brooks", "Jasmine Patel"],
    "CA": ["Marie Tremblay", "Ethan Chen"],
    "GB": ["Amelia Hughes"],
    "DE": ["Jonas Becker"],
    "AU": ["Chloe Nguyen"],
    "JP": ["Yuki Tanaka"],
}
SALES_REPS = {
    "US": ["Ryan Mitchell", "Sofia Ramirez", "Brandon Lee"],
    "CA": ["Alexandre Gagnon", "Priya Sharma"],
    "GB": ["Harry Clarke"],
    "DE": ["Lukas Schmidt"],
    "AU": ["Jack Thompson"],
    "JP": ["Ren Kobayashi"],
}
FINANCE_PEOPLE = ["Anika Verma (Finance Lead)", "Marcus Hall (Finance)", "Elena Rossi (Finance)"]

SKA, KA, STD = "Strategic Key Account", "Key Account", "Standard"
CUSTOMERS = [
    # an8, name, type, country, city, ltc agreement?
    (4100101, "Lakeshore Regional Medical Center", SKA, "US", "Chicago, IL", True),
    (4100102, "Summit Orthopedic Institute", SKA, "US", "Denver, CO", True),
    (4100103, "Bayview University Hospital", KA, "US", "San Diego, CA", True),
    (4100104, "Riverside Surgical Partners", KA, "US", "Columbus, OH", False),
    (4100105, "Cedar Valley Health System", KA, "US", "Cedar Rapids, IA", True),
    (4100106, "Prairie Ridge Community Hospital", STD, "US", "Lincoln, NE", False),
    (4100107, "Harborview Spine & Joint Center", SKA, "US", "Baltimore, MD", True),
    (4100108, "Mesa Verde Ambulatory Surgery Center", STD, "US", "Phoenix, AZ", False),
    (4100109, "Grand Forks Trauma Center", STD, "US", "Grand Forks, ND", False),
    (4100110, "Blue Ridge Children's Hospital", KA, "US", "Roanoke, VA", False),
    (4200201, "Toronto Lakeshore Health Sciences", SKA, "CA", "Toronto, ON", True),
    (4200202, "Montreal Saint-Laurent Hospital", KA, "CA", "Montreal, QC", True),
    (4200203, "Vancouver Coastal Orthopaedic Centre", SKA, "CA", "Vancouver, BC", True),
    (4200204, "Calgary Foothills Medical Centre", KA, "CA", "Calgary, AB", False),
    (4200205, "Ottawa Rideau General", STD, "CA", "Ottawa, ON", False),
    (4200206, "Halifax Harbour Health", STD, "CA", "Halifax, NS", False),
    (4200207, "Winnipeg Red River Surgical", STD, "CA", "Winnipeg, MB", False),
    (4300301, "St Aldhelm's NHS Foundation Trust", SKA, "GB", "Salisbury", True),
    (4300302, "Pennine Royal Infirmary", KA, "GB", "Leeds", False),
    (4300303, "Thames Valley Orthopaedic Unit", STD, "GB", "Reading", False),
    (4300304, "Caledonia University Hospital", KA, "GB", "Glasgow", False),
    (4400401, "Klinikum Rheinland", SKA, "DE", "Koeln", True),
    (4400402, "Universitaetsklinikum Elbtal", KA, "DE", "Dresden", True),
    (4400403, "Orthopaedische Klinik Isar", STD, "DE", "Muenchen", False),
    (4400404, "Kreiskrankenhaus Schwarzwald", STD, "DE", "Freiburg", False),
    (4500501, "Harbour City Private Hospital", SKA, "AU", "Sydney, NSW", True),
    (4500502, "Brisbane Riverside Orthopaedics", KA, "AU", "Brisbane, QLD", False),
    (4500503, "Perth Swan Valley Hospital", STD, "AU", "Perth, WA", False),
    (4600601, "Tokyo Minato Medical Center", KA, "JP", "Tokyo", True),
    (4600602, "Osaka Bay General Hospital", STD, "JP", "Osaka", False),
]

ITEMS = [
    # short item, 2nd item (SKU), description, franchise (SRP1), product line (SRP2), USD list price, consignable
    (210011, "5520-F-500", "Triathlon CR Femoral Component #5 Left", "JR", "Knee", 3450.0, True),
    (210012, "5521-B-604", "Triathlon Tritanium Tibial Baseplate #4", "JR", "Knee", 2180.0, True),
    (210013, "5532-G-511", "Triathlon X3 Tibial Insert PS #5 11mm", "JR", "Knee", 980.0, True),
    (210014, "6260-4-120", "Accolade II Femoral Stem 132deg #4", "JR", "Hip", 2950.0, True),
    (210015, "6570-0-152", "Trident II Tritanium Acetabular Shell 52mm", "JR", "Hip", 2400.0, True),
    (210016, "6276-1-236", "X3 Polyethylene Liner 36mm E", "JR", "Hip", 860.0, True),
    (210017, "MAKO-RK-120", "Mako Robotic-Arm Knee Disposable Kit", "JR", "Robotics", 1250.0, True),
    (220021, "3213-0-380", "Gamma4 Long Nail 11x380mm 125deg", "TE", "Trauma Nailing", 1650.0, True),
    (220022, "1806-0185", "T2 Alpha Tibia Nail 10x330mm", "TE", "Trauma Nailing", 1420.0, True),
    (220023, "6022-4-112", "VariAx 2 Distal Radius Plate Left", "TE", "Plating", 640.0, True),
    (220024, "4061-0-412", "AxSOS 3 Ti Locking Screw 5.0x40mm", "TE", "Plating", 145.0, True),
    (220025, "4425-0-002", "Hoffmann LRF Hexapod Strut Kit", "TE", "External Fixation", 4300.0, True),
    (230031, "48370035", "Tritanium PL Posterior Lumbar Cage 11x35mm", "SP", "Interbody", 2750.0, True),
    (230032, "48580545", "Xia 3 Polyaxial Screw 5.5x45mm", "SP", "Fixation", 420.0, True),
    (230033, "48650210", "Serrato Pedicle Rod 5.5x210mm CoCr", "SP", "Fixation", 610.0, True),
    (240041, "7408-000-000", "System 8 Sagittal Saw Handpiece", "IN", "Power Tools", 9800.0, True),
    (240042, "2296-003-111", "Precision Sagittal Saw Blade (box of 5)", "IN", "Power Tools", 210.0, True),
    (240043, "0277-100-100", "System 8 SmartLife Battery", "IN", "Power Tools", 890.0, True),
    (250051, "3910-500-110", "ReelX STT Knotless Suture Anchor 4.5mm", "SM", "Sports Medicine", 520.0, True),
    (250052, "3910-500-125", "Iconix 2 All-Suture Anchor (2 sutures)", "SM", "Sports Medicine", 480.0, True),
    (250053, "0233-050-100", "1688 AIM 4K Arthroscope 4mm 30deg", "EN", "Endoscopy", 6200.0, True),
    (260061, "NV-T360-0520", "Target 360 Soft Detachable Coil 5mm x 20cm", "NV", "Neurovascular", 1180.0, True),
    (260062, "NV-TRV-XP420", "Trevo XP ProVue Retriever 4x20mm", "NV", "Neurovascular", 7400.0, True),
    (260063, "NV-AXS-CAT6", "AXS Catalyst 6 Distal Access Catheter", "NV", "Neurovascular", 1350.0, True),
    (270071, "50-30320", "Universal CMF Midface Plate 1.5mm", "CM", "CMF", 760.0, True),
    (270072, "62-20510", "Universal Neuro III Cranial Plate Set", "CM", "CMF", 1890.0, True),
    (280081, "1115-000-000", "ProCuity Bed Pressure Sensor Pad", "MD", "Medical", 310.0, False),
    (280082, "6500-001-430", "Power-PRO XT Cot Mattress", "MD", "Medical", 1240.0, False),
]
FRANCHISE = {"JR": "Joint Replacement", "TE": "Trauma & Extremities", "SP": "Spine", "IN": "Instruments",
             "SM": "Sports Medicine", "EN": "Endoscopy", "NV": "Neurovascular", "CM": "Craniomaxillofacial",
             "MD": "Medical"}

REASONS_BY_TYPE = {
    "SB": [("USAGE_SHEET_SHORTFALL", "Bill-only order raised from the kit list; the usage sheet shows fewer implants used"),
           ("SURGERY_CANCELLED", "Case cancelled or postponed after the bill-only order was raised")],
    "SK": [("KIT_NOT_FULLY_USED", "Loaner/consignment kit billed on shipment; part of the kit came back unused"),
           ("LOANER_RETURN_PENDING", "Kit billed at shipment, unused items still at the hospital awaiting return")],
    "SO": [("OVER_SHIPMENT", "Shipped and billed more than the customer PO quantity"),
           ("DUPLICATE_BILLING", "Usage billed twice (bill-only order and standard order for the same case)")],
}
CHANNELS = ["Consignment bill-only", "Loaner kit", "Direct order", "EDI"]
SURGEONS = ["Dr. A. Kowalski", "Dr. M. Haddad", "Dr. S. Iyer", "Dr. L. Moreau", "Dr. K. Weber", "Dr. J. O'Neill",
            "Dr. T. Nakamura", "Dr. R. Fischer", "Dr. E. Lindqvist", "Dr. C. Duarte"]


def jde_julian(d: date | None) -> int:
    """JDE CYYDDD Julian date (C = century offset from 1900: 1 for 2000-2099), 0 when empty."""
    if d is None:
        return 0
    return (d.year - 1900) * 1000 + d.timetuple().tm_yday


def money(x: float) -> float:
    return round(float(x) + 1e-9, 2)


@dataclass
class Line:
    idx: int
    customer: tuple
    item: tuple
    billed: int
    used: int
    invoice_date: date
    final_status: str            # OPEN | IN_PROGRESS | PENDING_CREDIT | PENDING_APPROVAL | FLIPPED_TO_LTC | RESOLVED | WRITTEN_OFF | RECLASSIFIED
    order_type: str = "SB"
    reason: tuple = ("", "")
    flip_date: date | None = None
    resolved_date: date | None = None
    workbook_status: str = ""
    open_action: str | None = None
    flagged_date: date | None = None
    so_number: int = 0
    so_line: int = 0
    invoice_doc: int = 0
    dq: list = field(default_factory=list)

    @property
    def country(self) -> str:
        return self.customer[3]

    @property
    def currency(self) -> str:
        return COUNTRIES[self.country][2]

    @property
    def unit_price(self) -> float:
        cur = self.currency
        p = self.item[5] * FX_LOCAL_PER_USD_PRICE[cur]
        # strategic accounts get contract pricing 8% below list, key accounts 4%
        disc = {SKA: 0.92, KA: 0.96, STD: 1.0}[self.customer[2]]
        p *= disc
        return float(round(p)) if cur == "JPY" else money(p)


# --------------------------------------------------------------------------------------------- the generator
def _customers_in(country: str) -> list[tuple]:
    return [c for c in CUSTOMERS if c[3] == country]


def build_lines(rng: random.Random) -> list[Line]:
    lines: list[Line] = []
    consignable = [i for i in ITEMS if i[6]]
    non_consignable = [i for i in ITEMS if not i[6]]

    def pick_item(country: str, high_value: bool | None = None) -> tuple:
        pool = consignable
        if high_value is True:
            pool = [i for i in consignable if i[5] >= 2000]
        elif high_value is False:
            pool = [i for i in consignable if i[5] < 2000]
        return rng.choice(pool)

    def qty_for(item: tuple) -> tuple[int, int]:
        price = item[5]
        billed = rng.randint(1, 3) if price >= 4000 else rng.randint(2, 5) if price >= 1000 else rng.randint(3, 10)
        used = rng.randint(0, billed - 1)
        return billed, used

    def add(customer, item, status, invoice_date, **kw) -> Line:
        billed, used = kw.pop("qty", None) or qty_for(item)
        ln = Line(idx=len(lines) + 1, customer=customer, item=item, billed=billed, used=used,
                  invoice_date=invoice_date, final_status=status, **kw)
        lines.append(ln)
        return ln

    # ---- open (unresolved) lines: 40, every bucket in every major country; Canada carries six 90+ lines
    buckets = {  # country -> list of ageing-day targets
        "CA": [96, 104, 118, 133, 151, 187, 74, 66, 45, 38, 12, 22],
        "US": [92, 109, 126, 140, 171, 63, 81, 35, 52, 9, 27, 17],
        "GB": [99, 144, 70, 41, 19],
        "DE": [101, 122, 85, 56, 8],
        "AU": [113, 62, 33],
        "JP": [77, 48, 14],
    }
    statuses_cycle = ["OPEN", "IN_PROGRESS", "IN_PROGRESS", "OPEN", "PENDING_CREDIT", "IN_PROGRESS", "OPEN"]
    pending_approval_slots = {("CA", 104), ("US", 140), ("GB", 144), ("DE", 85)}
    k = 0
    for country, ages in buckets.items():
        custs = _customers_in(country)
        for j, age in enumerate(ages):
            cust = custs[j % len(custs)]
            if (country, age) in pending_approval_slots:
                status = "PENDING_APPROVAL"
            else:
                status = statuses_cycle[k % len(statuses_cycle)]
                k += 1
            # make the long-outstanding strategic-account lines high-value so P1 actually occurs
            hv = True if (age > 90 and cust[2] == SKA) else (None if age > 60 else False if j % 2 else None)
            item = pick_item(country, hv)
            if (country, age) in (("CA", 104), ("US", 140)):
                item = next(i for i in ITEMS if i[1] in ("NV-TRV-XP420", "7408-000-000") and (i[1] == "NV-TRV-XP420") == (country == "US"))
            qty = None
            if age > 90 and cust[2] == SKA:
                qty = (rng.randint(3, 5), rng.randint(0, 1))  # long-outstanding, high-value strategic lines -> P1
            if (country, age) == ("US", 140):
                qty = (5, 1)  # the > 25k two-level write-off
            elif (country, age) == ("CA", 104):
                qty = (3, 1)
            add(cust, item, status, AS_OF - timedelta(days=age), qty=qty)

    # ---- LTC flips: 15 (Aug 1, Sep 2, Oct 4, Nov 6, Dec 2) only at customers that hold an LTC agreement
    ltc_customers = [c for c in CUSTOMERS if c[5]]
    flip_plan = [
        (date(2026, 8, 19), "US"),
        (date(2026, 9, 9), "CA"), (date(2026, 9, 23), "GB"),
        (date(2026, 10, 6), "US"), (date(2026, 10, 14), "CA"), (date(2026, 10, 21), "DE"), (date(2026, 10, 29), "JP"),
        (date(2026, 11, 3), "CA"), (date(2026, 11, 10), "US"), (date(2026, 11, 13), "CA"), (date(2026, 11, 18), "US"),
        (date(2026, 11, 24), "DE"), (date(2026, 11, 27), "AU"),
        (date(2026, 12, 2), "US"), (date(2026, 12, 4), "CA"),
    ]
    for n, (fdate, country) in enumerate(flip_plan):
        custs = [c for c in ltc_customers if c[3] == country]
        cust = custs[n % len(custs)]
        inv = fdate - timedelta(days=rng.randint(18, 75))
        add(cust, pick_item(country, None), "FLIPPED_TO_LTC", inv, flip_date=fdate, resolved_date=fdate)

    # ---- resolved by credit memo (6), written off (2), reclassified (1)
    for n in range(6):
        country = ["US", "CA", "GB", "US", "AU", "DE"][n]
        cust = _customers_in(country)[(n + 1) % len(_customers_in(country))]
        inv = AS_OF - timedelta(days=rng.randint(45, 120))
        add(cust, pick_item(country, False), "RESOLVED", inv, resolved_date=inv + timedelta(days=rng.randint(15, 35)))
    for n, country in enumerate(["US", "CA"]):
        cust = [c for c in _customers_in(country) if c[2] == STD][n]
        inv = AS_OF - timedelta(days=150 + 10 * n)
        add(cust, pick_item(country, False), "WRITTEN_OFF", inv, resolved_date=inv + timedelta(days=95), qty=(4, 1))
    cust = _customers_in("GB")[2]
    add(cust, next(i for i in ITEMS if i[1] == "2296-003-111"), "RECLASSIFIED", AS_OF - timedelta(days=88),
        resolved_date=AS_OF - timedelta(days=20), qty=(6, 2))
    del non_consignable  # medical capital items are not consigned and never flagged
    return lines


def assign_orders(rng: random.Random, lines: list[Line]) -> list[dict]:
    """Group lines into sales orders (same customer, 1-2 unused lines per order); returns the order headers."""
    orders: list[dict] = []
    by_customer: dict[int, list[Line]] = {}
    for ln in lines:
        by_customer.setdefault(ln.customer[0], []).append(ln)
    doco = 41260100
    for an8 in sorted(by_customer):
        group = sorted(by_customer[an8], key=lambda x: x.invoice_date)
        i = 0
        while i < len(group):
            chunk = [group[i]]
            if i + 1 < len(group) and (group[i + 1].invoice_date - group[i].invoice_date).days <= 21 \
                    and group[i + 1].final_status in ("OPEN", "IN_PROGRESS") and group[i].final_status in ("OPEN", "IN_PROGRESS"):
                chunk.append(group[i + 1])
            i += len(chunk)
            doco += rng.randint(3, 40)
            otype = rng.choice(["SB", "SB", "SB", "SK", "SK", "SO"])
            order_date = min(c.invoice_date for c in chunk) - timedelta(days=rng.randint(2, 9))
            for n, ln in enumerate(chunk, start=1):
                ln.so_number, ln.order_type, ln.so_line = doco, otype, n * 1000
                ln.reason = rng.choice(REASONS_BY_TYPE[otype])
            cust = chunk[0].customer
            orders.append({"doco": doco, "dcto": otype, "an8": an8, "order_date": order_date,
                           "case_date": order_date + timedelta(days=rng.randint(0, 3)) if otype != "SO" else None,
                           "lines": chunk, "country": cust[3]})
    return orders


def generate() -> dict[str, list[dict]]:
    rng = random.Random(SEED)
    lines = build_lines(rng)
    orders = assign_orders(rng, lines)
    country_of = {c[0]: c[3] for c in CUSTOMERS}

    # owners: CS owner per customer (round-robin within the country)
    cs_owner_of: dict[int, str] = {}
    rep_of: dict[int, str] = {}
    for country in COUNTRIES:
        for j, c in enumerate(_customers_in(country)):
            cs_owner_of[c[0]] = CS_OWNERS[country][j % len(CS_OWNERS[country])]
            rep_of[c[0]] = SALES_REPS[country][j % len(SALES_REPS[country])]

    # ------------------------------------------------------------------ customer master
    customer_rows = []
    for an8, name, ctype, country, city, has_ltc in CUSTOMERS:
        cname, region, cur, _, cm, _ = COUNTRIES[country]
        customer_rows.append({
            "customer_number": an8, "customer_name": name, "customer_type": ctype, "country_code": country,
            "country_name": cname, "region": region, "city": city, "currency_code": cur,
            "payment_terms": {"US": "N30", "CA": "N45", "GB": "N60", "DE": "N60", "AU": "N30", "JP": "N90"}[country],
            "credit_limit": float({SKA: 750000, KA: 300000, STD: 120000}[ctype]) * (150 if cur == "JPY" else 1),
            "cs_owner": cs_owner_of[an8], "sales_rep": rep_of[an8], "country_manager": cm,
            "ltc_eligible": "Y" if ctype != STD or has_ltc else "N",
            "account_since": date(2008 + (an8 % 13), 1 + (an8 % 12), 1),
            "source_system": "CRM customer master (MDM golden record)",
        })

    fx_rows = [{"currency_code": cur, "usd_rate": rate, "rate_date": date(2026, 11, 30), "rate_type": "Month-end closing",
                "source": "Group Treasury"} for _, (_, _, cur, rate, _, _) in sorted(COUNTRIES.items())]

    # ------------------------------------------------------------------ item master F4101
    item_rows = [{"IMITM": itm, "IMLITM": litm, "IMDSC1": d, "IMDSC2": FRANCHISE[f], "IMSRP1": f, "IMSRP2": pl,
                  "IMUOM1": "EA", "IMSTKT": "S" if cons else "N", "IMGLPT": f"IN{f}", "IMLNTY": "S"}
                 for itm, litm, d, f, pl, _, cons in ITEMS]

    # ------------------------------------------------------------------ F4211 billed lines + credit orders
    f4211 = []
    so_history = []
    f03b11 = []
    invoice_no = 26100000
    credit_lines: list[tuple[Line, int, date | None]] = []  # (line, credit doco, credit memo date or None)
    for order in orders:
        inv_date = min(c.invoice_date for c in order["lines"])
        invoice_no += rng.randint(7, 61)
        order_total = 0.0
        cur = COUNTRIES[order["country"]][2]
        branch = {"US": "US10", "CA": "CA20", "GB": "GB30", "DE": "DE40", "AU": "AU50", "JP": "JP60"}[order["country"]]
        for ln in order["lines"]:
            ln.invoice_doc = invoice_no
            price = ln.unit_price
            ext = money(price * ln.billed)
            order_total += ext
            f4211.append({
                "SDKCOO": KCOO, "SDDOCO": ln.so_number, "SDDCTO": ln.order_type, "SDLNID": ln.so_line,
                "SDMCU": branch, "SDAN8": order["an8"], "SDSHAN": order["an8"], "SDTRDJ": jde_julian(order["order_date"]),
                "SDDRQJ": jde_julian(order["case_date"] or order["order_date"]), "SDIVD": jde_julian(ln.invoice_date),
                "SDITM": ln.item[0], "SDLITM": ln.item[1], "SDDSC1": ln.item[2], "SDLNTY": "S",
                "SDNXTR": "999", "SDLTTR": "620", "SDUOM": "EA", "SDUORG": ln.billed, "SDSOQS": ln.billed,
                "SDSOBK": 0, "SDSOCN": 0, "SDUPRC": price, "SDAEXP": ext, "SDCRCD": cur,
                "SDDOC": invoice_no, "SDDCT": "RI", "SDVR01": f"PO-{order['an8'] % 1000:03d}-{ln.so_number % 10000:04d}",
                "SDLOTN": f"L{ln.invoice_date:%y%m}{ln.item[0] % 1000:03d}{ln.idx:02d}",
            })
        # six orders also carry a fully-used line (billed == used, never flagged)
        if len(f4211) % 7 == 3:
            item = rng.choice([i for i in ITEMS if i[6]])
            qty = rng.randint(1, 3)
            price = Line(0, next(c for c in CUSTOMERS if c[0] == order["an8"]), item, qty, qty, inv_date, "").unit_price
            ext = money(price * qty)
            order_total += ext
            f4211.append({
                "SDKCOO": KCOO, "SDDOCO": order["doco"], "SDDCTO": order["dcto"], "SDLNID": (len(order["lines"]) + 1) * 1000,
                "SDMCU": branch, "SDAN8": order["an8"], "SDSHAN": order["an8"], "SDTRDJ": jde_julian(order["order_date"]),
                "SDDRQJ": jde_julian(order["case_date"] or order["order_date"]), "SDIVD": jde_julian(inv_date),
                "SDITM": item[0], "SDLITM": item[1], "SDDSC1": item[2], "SDLNTY": "S", "SDNXTR": "999", "SDLTTR": "620",
                "SDUOM": "EA", "SDUORG": qty, "SDSOQS": qty, "SDSOBK": 0, "SDSOCN": 0, "SDUPRC": price, "SDAEXP": ext,
                "SDCRCD": cur, "SDDOC": invoice_no, "SDDCT": "RI", "SDVR01": f"PO-{order['an8'] % 1000:03d}-{order['doco'] % 10000:04d}",
                "SDLOTN": f"L{inv_date:%y%m}{item[0] % 1000:03d}00",
            })
        paid = rng.random() < 0.55
        unused_total = sum(money(ln.unit_price * (ln.billed - ln.used)) for ln in order["lines"])
        open_amt = 0.0 if paid else money(unused_total if rng.random() < 0.7 else order_total)
        terms = {"US": 30, "CA": 45, "GB": 60, "DE": 60, "AU": 30, "JP": 90}[order["country"]]
        f03b11.append({
            "RPKCO": KCOO, "RPDOC": invoice_no, "RPDCT": "RI", "RPSFX": "001", "RPAN8": order["an8"],
            "RPDIVJ": jde_julian(inv_date), "RPDDJ": jde_julian(inv_date + timedelta(days=terms)),
            "RPAG": money(order_total), "RPAAP": open_amt, "RPPST": "P" if open_amt == 0 else ("H" if open_amt < order_total else "A"),
            "RPCRCD": cur, "RPSDOC": order["doco"], "RPSDCT": order["dcto"],
            "RPVR01": f"PO-{order['an8'] % 1000:03d}-{order['doco'] % 10000:04d}",
            "RPRMK": "Short-paid: unused items disputed" if 0 < open_amt < order_total else ("" if open_amt == 0 else "Open"),
        })
        so_history.append({
            "so_number": order["doco"], "order_type": order["dcto"], "customer_number": order["an8"],
            "order_date": order["order_date"], "case_date": order["case_date"],
            "surgeon": rng.choice(SURGEONS) if order["dcto"] != "SO" else None,
            "hospital_department": rng.choice(["OR - Orthopaedics", "OR - Spine", "Cath/Neuro IR", "OR - Trauma", "Day Surgery"]),
            "customer_po": f"PO-{order['an8'] % 1000:03d}-{order['doco'] % 10000:04d}",
            "channel": {"SB": "Consignment bill-only", "SK": "Loaner kit", "SO": rng.choice(["Direct order", "EDI"])}[order["dcto"]],
            "sales_rep": rep_of[order["an8"]], "header_status": "Invoiced",
            "order_total": money(order_total), "currency_code": cur,
            "source_system": "Order management (SO history extract)",
        })
        for ln in order["lines"]:
            if ln.final_status in ("RESOLVED", "FLIPPED_TO_LTC", "PENDING_CREDIT"):
                credit_lines.append((ln, 0, None))

    # credit orders (CO): one per credited line; posted (RM) for resolved + 12 of 15 flips, entered only for pending
    flips = [ln for ln in lines if ln.final_status == "FLIPPED_TO_LTC"]
    flips_without_credit = {flips[3].idx, flips[9].idx, flips[14].idx}
    co_doco = 41290000
    for ln, _, _ in sorted(credit_lines, key=lambda t: t[0].idx):
        co_doco += rng.randint(5, 30)
        if ln.final_status == "FLIPPED_TO_LTC" and ln.idx in flips_without_credit:
            continue
        posted = ln.final_status != "PENDING_CREDIT"
        credit_date = (ln.flip_date or ln.resolved_date) if posted else None
        unused = ln.billed - ln.used
        price = ln.unit_price
        cur = ln.currency
        branch = {"US": "US10", "CA": "CA20", "GB": "GB30", "DE": "DE40", "AU": "AU50", "JP": "JP60"}[ln.country]
        entered = credit_date or (AS_OF - timedelta(days=rng.randint(3, 12)))
        invoice_no += rng.randint(7, 61)
        f4211.append({
            "SDKCOO": KCOO, "SDDOCO": co_doco, "SDDCTO": "CO", "SDLNID": 1000, "SDMCU": branch,
            "SDAN8": ln.customer[0], "SDSHAN": ln.customer[0], "SDTRDJ": jde_julian(entered),
            "SDDRQJ": jde_julian(entered), "SDIVD": jde_julian(credit_date), "SDITM": ln.item[0], "SDLITM": ln.item[1],
            "SDDSC1": ln.item[2], "SDLNTY": "C" if ln.final_status != "FLIPPED_TO_LTC" else "CF",
            "SDNXTR": "999" if posted else "540", "SDLTTR": "620" if posted else "520", "SDUOM": "EA",
            "SDUORG": -unused, "SDSOQS": -unused if posted else 0, "SDSOBK": 0, "SDSOCN": 0, "SDUPRC": price,
            "SDAEXP": money(-unused * price), "SDCRCD": cur, "SDDOC": invoice_no if posted else 0,
            "SDDCT": "RM" if posted else "", "SDVR01": f"CR {ln.so_number}/{ln.so_line // 1000}",
            "SDLOTN": f"L{ln.invoice_date:%y%m}{ln.item[0] % 1000:03d}{ln.idx:02d}",
        })
        if posted:
            f03b11.append({
                "RPKCO": KCOO, "RPDOC": invoice_no, "RPDCT": "RM", "RPSFX": "001", "RPAN8": ln.customer[0],
                "RPDIVJ": jde_julian(credit_date), "RPDDJ": jde_julian(credit_date), "RPAG": money(-unused * price),
                "RPAAP": 0.0, "RPPST": "P", "RPCRCD": cur, "RPSDOC": co_doco, "RPSDCT": "CO",
                "RPVR01": f"CR {ln.so_number}/{ln.so_line // 1000}",
                "RPRMK": "Credit for LTC flip" if ln.final_status == "FLIPPED_TO_LTC" else "Credit: unused items returned",
            })
        so_history.append({
            "so_number": co_doco, "order_type": "CO", "customer_number": ln.customer[0], "order_date": entered,
            "case_date": None, "surgeon": None, "hospital_department": None,
            "customer_po": f"CR {ln.so_number}/{ln.so_line // 1000}", "channel": "Credit order",
            "sales_rep": rep_of[ln.customer[0]], "header_status": "Credited" if posted else "Entered",
            "order_total": money(-unused * price), "currency_code": cur,
            "source_system": "Order management (SO history extract)",
        })

    # ------------------------------------------------------------------ LTC agreements + lines
    agreements = []
    agreement_lines = []
    agr_of: dict[int, str] = {}
    n = 0
    for an8, name, ctype, country, city, has_ltc in CUSTOMERS:
        if not has_ltc:
            continue
        n += 1
        aid = f"LTC-{country}-{2026 if n % 3 else 2025}-{n:03d}"
        agr_of[an8] = aid
        status = "Active"
        start = date(2025, 1 + (n % 12), 1)
        end = date(2027, 1 + (n % 12), 1) - timedelta(days=1)
        if an8 == 4600601:         # Tokyo: agreement expired before its October flip -> exception
            status, start, end = "Expired", date(2024, 10, 1), date(2026, 9, 30)
        elif an8 in (4100105, 4400402):
            status = "Pending Signature"
        cur = COUNTRIES[country][2]
        agreements.append({
            "agreement_id": aid, "customer_number": an8, "country_code": country, "agreement_type": "Long-Term Consignment",
            "status": status, "start_date": start, "end_date": end,
            "consignment_branch": COUNTRIES[country][5], "consignment_location": f"{an8}.CONS",
            "max_consigned_value": float({SKA: 400000, KA: 180000, STD: 80000}[ctype]) * (150 if cur == "JPY" else 1),
            "currency_code": cur, "review_cycle": "Quarterly" if ctype == SKA else "Semi-annual",
            "customer_signatory": f"Materials Director, {name}", "stryker_owner": COUNTRIES[country][4],
        })
    seq = 0
    for ag in agreements:
        base_items = random.Random(SEED + ag["customer_number"]).sample([i for i in ITEMS if i[6]], 2)
        for it in base_items:
            seq += 1
            agreement_lines.append({
                "agreement_line_id": f"{ag['agreement_id']}-L{seq:03d}", "agreement_id": ag["agreement_id"],
                "item_number": it[1], "agreed_par_qty": 2 if it[5] > 2000 else 6, "source_so_number": None,
                "source_so_type": None, "source_so_line": None, "flipped_qty": None, "flip_date": None,
                "flip_reference": None, "line_status": "Active",
            })
    for ln in flips:
        seq += 1
        aid = agr_of[ln.customer[0]]
        agreement_lines.append({
            "agreement_line_id": f"{aid}-L{seq:03d}", "agreement_id": aid, "item_number": ln.item[1],
            "agreed_par_qty": ln.billed - ln.used, "source_so_number": ln.so_number, "source_so_type": ln.order_type,
            "source_so_line": ln.so_line, "flipped_qty": ln.billed - ln.used, "flip_date": ln.flip_date,
            "flip_reference": f"FLIP-{ln.flip_date:%Y%m}-{seq:03d}", "line_status": "Active",
        })

    # ------------------------------------------------------------------ F41021 consignment stock
    f41021 = []
    lot_seq = 0
    missing_stock_flip = flips[10].idx      # a flip whose stock never reached the consignment location
    for ag in agreements:
        an8 = ag["customer_number"]
        branch = ag["consignment_branch"]
        for al in [x for x in agreement_lines if x["agreement_id"] == ag["agreement_id"]]:
            it = next(i for i in ITEMS if i[1] == al["item_number"])
            flipped = next((ln for ln in flips if ln.so_number == al["source_so_number"] and ln.so_line == al["source_so_line"]), None)
            if flipped is not None and flipped.idx == missing_stock_flip:
                continue
            lot_seq += 1
            onhand = (al["flipped_qty"] or 0) + random.Random(SEED + lot_seq).randint(0 if flipped else 1, 3)
            f41021.append({
                "LIITM": it[0], "LILITM": it[1], "LIMCU": branch, "LILOCN": f"{an8}.CONS",
                "LILOTN": f"C{an8 % 1000:03d}{lot_seq:04d}", "LIPQOH": onhand,
                "LIHCOM": 1 if onhand > 2 and lot_seq % 4 == 0 else 0, "LIPCOM": 1 if lot_seq % 5 == 0 else 0,
                "LIUPMJ": jde_julian((flipped.flip_date if flipped else AS_OF - timedelta(days=lot_seq * 3 % 60))),
            })

    # ------------------------------------------------------------------ workbook lines (incl. duplicates + DQ cases)
    workbook = []
    region_book = {"North America": "UB_Flagging_NA_FY26.xlsx", "EMEA": "UB_Flagging_EMEA_FY26.xlsx",
                   "APAC": "UB_Flagging_APAC_FY26.xlsx"}
    status_label = {
        "OPEN": "Open", "IN_PROGRESS": "In progress", "PENDING_CREDIT": "Credit requested",
        "PENDING_APPROVAL": "Write-off review", "FLIPPED_TO_LTC": "Flipped to LTC", "RESOLVED": "Resolved",
        "WRITTEN_OFF": "Written off", "RECLASSIFIED": "Reclassified",
    }
    action_for = {
        "OPEN": "Contact customer for signed usage sheet", "IN_PROGRESS": "Await customer confirmation of unused items",
        "PENDING_CREDIT": "Await JDE credit memo posting", "PENDING_APPROVAL": "Finance approval of write-off",
    }
    resolved = [ln for ln in lines if ln.final_status == "RESOLVED"]
    stale_status = {resolved[0].idx, resolved[3].idx}        # workbook never updated after the credit memo
    qty_mismatch = {lines[5].idx, lines[30].idx}             # workbook billed qty disagrees with JDE
    ltc_flag_unconfirmed = {lines[8].idx}                    # workbook says flipped, no LTC agreement line
    for ln in sorted(lines, key=lambda x: x.idx):
        region = COUNTRIES[ln.country][1]
        flagged = ln.invoice_date + timedelta(days=random.Random(SEED + ln.idx).randint(3, 14))
        flagged = min(flagged, AS_OF - timedelta(days=1))
        ln.flagged_date = flagged
        wb_status = status_label[ln.final_status]
        if ln.idx in stale_status:
            wb_status = "Open"
        if ln.final_status == "PENDING_APPROVAL":
            ln.open_action = "Finance approval of write-off" if ln.country != "GB" else "Finance approval of reclassification"
        else:
            ln.open_action = action_for.get(ln.final_status)
        billed_wb = ln.billed + (1 if ln.idx in qty_mismatch else 0)
        workbook.append({
            "ub_line_id": f"UB-26-{ln.idx:04d}", "source_workbook": region_book[region], "sheet_row": 10 + ln.idx,
            "flagged_date": flagged, "flagged_by": cs_owner_of[ln.customer[0]],
            "so_number": ln.so_number, "so_type": ln.order_type, "so_line": f"{ln.so_line / 1000:.3f}",
            "invoice_number": str(ln.invoice_doc), "customer_number": ln.customer[0], "item_number": ln.item[1],
            "billed_qty": billed_wb, "used_qty": ln.used, "unit_price": ln.unit_price, "currency_code": ln.currency,
            "reason_code": ln.reason[0], "reason_text": ln.reason[1], "workbook_status": wb_status,
            "open_action": ln.open_action, "action_owner": cs_owner_of[ln.customer[0]],
            "ltc_flip_flag": "Y" if (ln.final_status == "FLIPPED_TO_LTC" or ln.idx in ltc_flag_unconfirmed) else "N",
            "ltc_flip_date": ln.flip_date, "notes": None,
        })
    # two duplicate rows: the same SO line pasted into a second workbook tab later
    for dup_of in (lines[2], lines[17]):
        src = next(w for w in workbook if w["ub_line_id"] == f"UB-26-{dup_of.idx:04d}")
        dup = dict(src)
        dup["ub_line_id"] = f"UB-26-{dup_of.idx + 900:04d}"
        dup["sheet_row"] = src["sheet_row"] + 400
        dup["flagged_date"] = src["flagged_date"] + timedelta(days=9)
        dup["notes"] = "Re-flagged from the weekly CS sweep"
        workbook.append(dup)

    # ------------------------------------------------------------------ legacy Power Apps comments
    comments = []
    templates = [
        ("Customer Service", "Called {cust} materials team; they confirm {unused} x {sku} were not implanted. Requesting the signed usage sheet."),
        ("Customer Service", "Usage sheet received: {used} of {billed} used. Remaining {unused} still on the loaner shelf."),
        ("Sales", "Surgeon schedule moved; rep suggests keeping the {unused} unused units on site as consignment instead of a return."),
        ("Finance", "Invoice {inv} is short-paid by the unused value; please resolve before month-end close."),
        ("Customer Service", "Customer asked for a credit rather than a return; waiting on their PO for the replacement order."),
        ("Finance", "Ageing past 60 days - please prioritise. Exposure is {value}."),
        ("Sales", "Account wants the items under their LTC agreement; I will confirm par levels with the materials director."),
        ("Customer Service", "Return authorisation sent; courier pickup not yet booked by the hospital."),
    ]
    rng_c = random.Random(SEED + 77)
    cid = 0
    for ln in lines:
        if len(comments) >= 70:
            break
        k = 0 if ln.idx % 9 == 0 else (1 if ln.final_status in ("OPEN",) else 2 if ln.idx % 3 else 1)
        when = ln.flagged_date
        for j in range(k):
            if len(comments) >= 70:
                break
            cid += 1
            role, text = templates[(ln.idx + j * 3) % len(templates)]
            author = {"Customer Service": cs_owner_of[ln.customer[0]], "Sales": rep_of[ln.customer[0]],
                      "Finance": rng_c.choice(FINANCE_PEOPLE[1:])}[role]
            when = when + timedelta(days=rng_c.randint(2, 12))
            if when >= AS_OF:
                when = AS_OF - timedelta(days=1)
            value = money(ln.unit_price * (ln.billed - ln.used))
            comments.append({
                "comment_id": f"PA-{cid:05d}", "ub_line_id": f"UB-26-{ln.idx:04d}",
                "so_number": ln.so_number, "so_line": f"{ln.so_line / 1000:.3f}",
                "comment_text": text.format(cust=ln.customer[1], unused=ln.billed - ln.used, sku=ln.item[1],
                                            used=ln.used, billed=ln.billed, inv=ln.invoice_doc, value=f"{value:,.2f} {ln.currency}"),
                "author_name": author, "author_role": role,
                "created_at": datetime.combine(when, datetime.min.time()) + timedelta(hours=9 + (cid % 8), minutes=(cid * 7) % 60),
                "category": {"Customer Service": "Customer contact", "Sales": "Sales feedback", "Finance": "Finance note"}[role],
                "source_app": "PowerApps UB Comments v2",
            })

    return {
        "bronze_customer_master": customer_rows,
        "bronze_ref_fx_rates": fx_rows,
        "bronze_unused_billing_lines": workbook,
        "bronze_sales_order_history": so_history,
        "bronze_ltc_consignment_agreements": agreements,
        "bronze_ltc_agreement_lines": agreement_lines,
        "bronze_business_comments": comments,
        "bronze_jde_f4101_item_master": item_rows,
        "bronze_jde_f4211_sales_order_detail": f4211,
        "bronze_jde_f41021_item_location": f41021,
        "bronze_jde_f03b11_customer_ledger": f03b11,
    }


if __name__ == "__main__":
    data = generate()
    for name, rows in data.items():
        print(f"{name:40s} {len(rows):4d}")
