"""Demo seed data: 12 vendors, 50 invoice specs (INV-2180 to INV-2229), "Process new invoice" templates,
dashboard baselines and the two seeded uploads.

Ported from frontend/tests/support/mockData.ts and buildSeed.ts. A line spec is
[description, qty, invoice unit price, PO unit price or None (same as invoice), GRN qty or None (same as qty)].
"""

from dataclasses import dataclass, field

VENDORS: list[dict] = [
    {
        "id": "acme",
        "name": "Acme Fasteners GmbH",
        "currency": "EUR",
        "contact": "Jonas Keller",
        "email": "j.keller@acme-fasteners.de",
        "country": "Germany",
        "address": "Industriestraße 14, 70565 Stuttgart, Germany",
        "refPrefix": "AF-",
    },
    {
        "id": "vertex",
        "name": "Vertex Logistics Inc.",
        "currency": "USD",
        "contact": "Rachel Moore",
        "email": "billing@vertexlogistics.com",
        "country": "United States",
        "address": "2200 Commerce Dr, Toledo, OH 43604, USA",
        "refPrefix": "VL-",
    },
    {
        "id": "nordic",
        "name": "Nordic Office Supplies AB",
        "currency": "USD",
        "contact": "Erik Lindqvist",
        "email": "ar@nordicoffice.se",
        "country": "Sweden",
        "address": "Kungsgatan 42, 111 35 Stockholm, Sweden",
        "refPrefix": "NOS-",
    },
    {
        "id": "helios",
        "name": "Helios Industrial Supply",
        "currency": "USD",
        "contact": "Mark Delgado",
        "email": "ar@heliosindustrial.com",
        "country": "United States",
        "address": "915 Foundry Rd, Pittsburgh, PA 15222, USA",
        "refPrefix": "HIS-",
    },
    {
        "id": "brightline",
        "name": "Brightline Packaging",
        "currency": "USD",
        "contact": "Tara Nguyen",
        "email": "invoices@brightlinepack.com",
        "country": "United States",
        "address": "48 Mill Pond Ave, Columbus, OH 43215, USA",
        "refPrefix": "BP-",
    },
    {
        "id": "meridian",
        "name": "Meridian Chemicals BV",
        "currency": "EUR",
        "contact": "Sanne de Vries",
        "email": "debiteuren@meridianchem.nl",
        "country": "Netherlands",
        "address": "Botlekweg 120, 3197 KA Rotterdam, Netherlands",
        "refPrefix": "MC-",
    },
    {
        "id": "atlas",
        "name": "Atlas Electrical Ltd",
        "currency": "GBP",
        "contact": "Oliver Hughes",
        "email": "accounts@atlaselectrical.co.uk",
        "country": "United Kingdom",
        "address": "Unit 7, Fenton Way, Birmingham B11 2RX, UK",
        "refPrefix": "AE-",
    },
    {
        "id": "summit",
        "name": "Summit Safety Gear",
        "currency": "USD",
        "contact": "Kevin Park",
        "email": "ar@summitsafety.com",
        "country": "United States",
        "address": "301 Ridgeview Blvd, Denver, CO 80202, USA",
        "refPrefix": "SSG-",
    },
    {
        "id": "blueharbor",
        "name": "Blue Harbor Freight",
        "currency": "USD",
        "contact": "Lisa Grant",
        "email": "billing@blueharborfreight.com",
        "country": "United States",
        "address": "1 Port Terminal Way, Newark, NJ 07114, USA",
        "refPrefix": "BHF-",
    },
    {
        "id": "kestrel",
        "name": "Kestrel IT Services",
        "currency": "GBP",
        "contact": "Amelia Clarke",
        "email": "finance@kestrel-it.co.uk",
        "country": "United Kingdom",
        "address": "22 Albion Street, Leeds LS1 6HX, UK",
        "refPrefix": "KIT-",
    },
    {
        "id": "orion",
        "name": "Orion Metals SA",
        "currency": "EUR",
        "contact": "Lucas Moreau",
        "email": "comptabilite@orionmetals.fr",
        "country": "France",
        "address": "18 Rue de la Forge, 69007 Lyon, France",
        "refPrefix": "OM-",
    },
    {
        "id": "pinecrest",
        "name": "Pinecrest Facilities",
        "currency": "USD",
        "contact": "Dana Brooks",
        "email": "ar@pinecrestfacilities.com",
        "country": "United States",
        "address": "740 Lakeside Pkwy, Ann Arbor, MI 48104, USA",
        "refPrefix": "PF-",
    },
]

VENDOR_META: dict[str, dict] = {
    "acme": {"tax": 0.19, "terms": "2/10 Net 30", "requester": "Sophie Martin"},
    "vertex": {"tax": 0, "terms": "Net 30", "requester": "Sophie Martin"},
    "nordic": {"tax": 0, "terms": "2/10 Net 30", "requester": "Sophie Martin"},
    "helios": {"tax": 0, "terms": "1/10 Net 45", "requester": "James Carter"},
    "brightline": {"tax": 0, "terms": "2/10 Net 30", "requester": "Sophie Martin"},
    "meridian": {"tax": 0.21, "terms": "Net 45", "requester": "James Carter"},
    "atlas": {"tax": 0.2, "terms": "2/10 Net 30", "requester": "James Carter"},
    "summit": {"tax": 0, "terms": "2/10 Net 30", "requester": "Sophie Martin"},
    "blueharbor": {"tax": 0, "terms": "Net 30", "requester": "Sophie Martin"},
    "kestrel": {"tax": 0.2, "terms": "Net 30", "requester": "Elena Rossi"},
    "orion": {"tax": 0.2, "terms": "Net 45", "requester": "James Carter"},
    "pinecrest": {"tax": 0, "terms": "2/10 Net 30", "requester": "Marcus Lee"},
}


@dataclass(frozen=True)
class InvoiceSpec:
    n: int
    v: str
    h: float  # hours ago received
    lines: list[list] = field(default_factory=list)
    req: str | None = None
    no_po: bool = False
    no_grn: bool = False
    ocr: int | None = None
    ref: str | None = None
    same_po_as: int | None = None  # reuse the PO (and GRN) of another invoice: used by duplicates
    inv_date_as: int | None = None  # invoice date = same as another invoice (duplicates)
    inv_days: int | None = None  # days between invoice date and receipt
    processing: bool = False


S = InvoiceSpec
INVOICE_SPECS: list[InvoiceSpec] = [
    S(2180, "brightline", 332, [["Corrugated shipping boxes 18x12x10", 2000, 1.2], ["Packing tape 48mm", 240, 3.1]]),
    S(2181, "meridian", 320, [["Isopropyl alcohol 99% (200L drum)", 4, 312], ["Nitrile gloves (case)", 20, 38.5]]),
    S(2182, "vertex", 305, [["Freight FTL Detroit → Columbus", 1, 1850], ["Fuel surcharge", 1, 277.5]]),
    S(
        2183,
        "blueharbor",
        290,
        [["Ocean freight 40ft HC Rotterdam → Newark", 1, 3200], ["Port handling", 1, 450]],
        ref="BHF-10233",
    ),
    S(2184, "atlas", 280, [["Cable tray 300mm (3m)", 60, 24.5], ["Cable glands M20", 400, 1.15]]),
    S(2185, "kestrel", 266, [["Managed IT services (monthly)", 1, 2400], ["Laptop imaging", 12, 45]]),
    S(2186, "meridian", 250, [["Sodium hydroxide 50% (IBC)", 3, 655, 620], ["Citric acid (25kg)", 40, 31]]),
    S(
        2187,
        "summit",
        238,
        [["Hi-vis vests class 2", 150, 8.4], ["Safety glasses anti-fog", 200, 4.95], ["Hard hats type I", 60, 18]],
    ),
    S(
        2188,
        "orion",
        226,
        [["Aluminium sheet 6061 2mm", 40, 96, None, 38], ["Stainless round bar 304 20mm", 120, 18.5]],
    ),
    S(
        2189,
        "meridian",
        214,
        [
            ["Hydrochloric acid 32% (IBC)", 4, 540, 520],
            ["Hydrogen peroxide 35% (drum)", 10, 148, 142],
            ["Lab wipes (box)", 10, 6.2],
        ],
    ),
    S(2190, "pinecrest", 200, [["Janitorial services (monthly)", 1, 2400], ["Window cleaning", 1, 380]]),
    S(
        2191,
        "blueharbor",
        190,
        [["Ocean freight 40ft HC Rotterdam → Newark", 1, 3200], ["Port handling", 1, 450]],
        ref="BHF-10233",
        same_po_as=2183,
        inv_date_as=2183,
    ),
    S(
        2192,
        "helios",
        178,
        [["Bearing 6205-2RS", 200, 6.8], ["V-belt B48", 50, 14.2], ["Grease cartridge EP2", 120, 7.5]],
    ),
    S(
        2193,
        "acme",
        170,
        [["M6 socket cap screws", 2000, 0.18], ["M6 flat washers", 2000, 0.04], ["M12 hex bolts", 300, 1.95]],
    ),
    S(2194, "atlas", 160, [["LED high-bay 150W", 24, 89, None, 20], ["Emergency exit sign", 12, 42]]),
    S(2195, "kestrel", 150, [["Microsoft 365 E3 licences (monthly)", 120, 28.8]]),
    S(2196, "nordic", 142, [["Copy paper A4 (box)", 80, 32], ["Toner HP 89A", 12, 118]]),
    S(2197, "vertex", 134, [["Freight LTL Chicago → Detroit", 2, 1250], ["Fuel surcharge", 1, 350]]),
    S(
        2198,
        "vertex",
        126,
        [["Freight LTL Chicago → Detroit", 3, 1250], ["Fuel surcharge", 1, 525], ["Liftgate service", 3, 100]],
        inv_days=1,
    ),
    S(2199, "brightline", 118, [["Stretch wrap film 18in", 150, 14.85], ["Pallet labels (roll)", 40, 11.5]]),
    S(2200, "kestrel", 110, [["On-site support (hours)", 36, 85, None, 30]]),
    S(2201, "orion", 100, [["Copper sheet C110 1mm", 25, 64, 61.5, 22], ["Brass rod CZ121 12mm", 80, 9.4]], ocr=61),
    S(
        2202,
        "summit",
        92,
        [["Cut-resistant gloves A4", 300, 6.25], ["Ear plugs (box of 200)", 20, 24]],
        no_grn=True,
        req="Sophie Martin",
    ),
    S(2203, "atlas", 84, [["MCB 16A Type B", 200, 4.8], ["RCD 40A 30mA", 30, 38]]),
    S(2204, "kestrel", 76, [["Cybersecurity assessment (fixed fee)", 1, 2850]], no_po=True, req="Elena Rossi"),
    S(2205, "helios", 68, [["Hydraulic hose 1/2in (m)", 100, 9.8], ["JIC hose fittings", 80, 6.4]]),
    S(2206, "pinecrest", 60, [["HVAC filter replacement", 1, 1640]]),
    S(
        2207,
        "acme",
        52,
        [
            ["M8 hex bolts", 500, 4.2, 4.0],
            ["M8 flat washers", 1000, 0.35],
            ["M10 nyloc nuts", 400, 0.8],
            ["Threadlocker 50ml", 10, 12.5],
        ],
        req="Sophie Martin",
    ),
    S(2208, "blueharbor", 48.5, [["Drayage Newark → Edison", 2, 640], ["Chassis fee", 2, 95]]),
    S(
        2209,
        "nordic",
        44,
        [["Ergonomic office chair", 4, 285], ["LED desk lamp", 12, 45], ["Whiteboard markers (box)", 20, 9]],
        no_grn=True,
        req="Sophie Martin",
    ),
    S(
        2210,
        "vertex",
        40,
        [["Freight LTL Chicago → Detroit", 3, 1250], ["Fuel surcharge", 1, 525], ["Liftgate service", 3, 100]],
        same_po_as=2198,
        inv_date_as=2198,
    ),
    S(2211, "pinecrest", 36, [["Janitorial services (monthly)", 1, 2400]], inv_days=1),
    S(2212, "summit", 32, [["Full-body safety harness", 5, 130, None, 4]]),
    S(2213, "meridian", 28, [["Denatured ethanol (drum)", 5, 210]]),
    S(2214, "brightline", 23.5, [["Void fill paper rolls", 30, 42], ["Edge protectors", 500, 0.85]]),
    S(
        2215,
        "helios",
        20,
        [["Hydraulic pump assembly HP-400", 8, 1032, 1000], ["Pressure relief valve PRV-20", 48, 78]],
        req="James Carter",
    ),
    S(
        2216,
        "nordic",
        17,
        [["A5 notebooks (pack of 10)", 40, 18.5], ["Ballpoint pens (box of 50)", 20, 14]],
        no_grn=True,
        req="Sophie Martin",
    ),
    S(
        2217,
        "pinecrest",
        15,
        [["Emergency plumbing repair", 1, 1380], ["Parts: valves & fittings", 1, 265]],
        no_po=True,
        req="Marcus Lee",
    ),
    S(2218, "vertex", 13, [["Freight FTL Detroit → Columbus", 1, 1850], ["Fuel surcharge", 1, 290]]),
    S(2219, "blueharbor", 11, [["Air freight Frankfurt → JFK (kg)", 1200, 2.36, 2.3], ["Customs clearance", 1, 185]]),
    S(2220, "orion", 9, [["Titanium bar Gr5 25mm (kg)", 60, 92], ["Nickel alloy 625 plate (kg)", 20, 61]]),
    S(2221, "summit", 8, [["Safety boots S3", 24, 72]]),
    S(2222, "atlas", 7, [["Armoured cable SWA 4c 6mm (m)", 600, 5.09, 5.0]]),
    S(2223, "pinecrest", 6, [["Janitorial services (monthly)", 1, 2415]], inv_days=1),
    S(2224, "summit", 5, [["Nitrile gloves (case)", 12, 40, None, 11]]),
    S(2225, "kestrel", 4, [["Network engineer (days)", 10, 254.5, 250]]),
    S(2226, "brightline", 3, [["Corrugated shipping boxes 18x12x10", 1500, 1.2]]),
    S(2227, "nordic", 2, [["Desk organiser", 25, 22]]),
    S(2228, "atlas", 0.2, [["Distribution board 12-way", 10, 154.2, 150]], processing=True),
    S(2229, "meridian", 0.1, [["Acetone (drum)", 3, 245]], processing=True),
]

NEW_INVOICE_TEMPLATES: list[dict] = [
    {
        "v": "brightline",
        "tax": 0.08,
        "lines": [["Corrugated shipping boxes 18x12x10", 1000, 1.218, 1.2], ["Stretch wrap film 18in", 120, 14.85]],
    },
    {
        "v": "meridian",
        "lines": [["Isopropyl alcohol 99% (200L drum)", 3, 326, 312], ["Nitrile gloves (case)", 10, 38.5]],
    },
    {"v": "summit", "lines": [["Hi-vis vests class 2", 100, 8.4], ["Hard hats type I", 30, 18]]},
    {"v": "blueharbor", "lines": [["Drayage Newark → Edison", 3, 640], ["Chassis fee", 3, 95]]},
    {"v": "atlas", "lines": [["Cable glands M20", 300, 1.15], ["MCB 16A Type B", 100, 4.8]]},
]

# Baselines for the dashboard and report charts (history before the 50 seeded invoices).
HISTORY: dict = {
    "resolvedPerDayBase": [7, 9, 6, 10, 8, 4, 3, 11, 9, 12, 10, 13, 11, 6],
    "weeklyResolutionDays": [4.6, 4.3, 4.1, 3.8, 3.2, 2.9, 2.5, 2.2],
    "weeklySavings": [
        {"discounts": 1240, "credits": 310},
        {"discounts": 1385, "credits": 0},
        {"discounts": 1510, "credits": 455},
        {"discounts": 1620, "credits": 220},
        {"discounts": 1945, "credits": 610},
        {"discounts": 2110, "credits": 380},
        {"discounts": 2290, "credits": 725},
        {"discounts": 0, "credits": 0},
    ],
    "vendorExceptionBase": {
        "acme": 9,
        "meridian": 11,
        "atlas": 7,
        "kestrel": 6,
        "blueharbor": 5,
        "orion": 6,
        "vertex": 4,
        "helios": 3,
        "summit": 3,
        "nordic": 2,
        "brightline": 2,
        "pinecrest": 3,
    },
    "resolvedBase": {"n": 46, "totalDays": 46 * 2.4},
}

# Counter values right after seeding: the next new invoice is INV-2231, F3 posts GRN-5530, CN-0912 is F2's.
COUNTERS: dict = {"invoice": 2231, "po": 7791, "grn": 5530, "cn": 913, "newTpl": 0, "doc": 1}

# What the document reader returns for the two seeded uploads (sample files in app/seed/sample-docs).
# Kept as data until the reader itself moves to the backend (phase 7).
SEEDED_UPLOADS: dict[str, dict] = {
    "s5-nordic-grn-8506.pdf": {
        "size": 1706,
        "extraction": {
            "ok": True,
            "message": "Read 5 fields and 2 line items from the PDF.",
            "detectedType": "grn",
            "confidence": 97,
            "fields": {
                "poNo": "PO-8106",
                "number": "GRN-8506",
                "date": "2026-12-06",
                "supplier": "Nordic Office Supplies AB",
                "receivedBy": "Reception, Head office (M. Kowalski)",
            },
            "fieldConfidence": {"poNo": 97, "number": 97, "date": 97, "supplier": 97, "receivedBy": 97, "lines": 95},
            "lines": [
                {"description": "Monitor stand (dual arm)", "qty": 10},
                {"description": "USB-C docking station", "qty": 10},
            ],
        },
    },
    "s6-pinecrest-invoice-PF-91007.pdf": {
        "size": 1811,
        "extraction": {
            "ok": True,
            "message": "Read 9 fields and 2 line items from the PDF.",
            "detectedType": "invoice",
            "confidence": 96,
            "fields": {
                "number": "PF-91007",
                "date": "2026-12-05",
                "supplier": "Pinecrest Facilities",
                "currency": "USD",
                "terms": "2/10 Net 30",
                "taxRate": 0,
                "subtotal": 1620,
                "tax": 0,
                "total": 1620,
            },
            "fieldConfidence": {
                "number": 97,
                "date": 97,
                "supplier": 90,
                "currency": 97,
                "terms": 97,
                "taxRate": 97,
                "subtotal": 97,
                "tax": 97,
                "total": 97,
                "lines": 95,
            },
            "lines": [
                {"description": "Carpet deep cleaning (offices)", "qty": 1, "unitPrice": 980},
                {"description": "Pressure washing, car park", "qty": 1, "unitPrice": 640},
            ],
        },
    },
}
