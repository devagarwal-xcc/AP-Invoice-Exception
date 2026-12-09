/**
 * SEED DATA (TypeScript reference): 12 vendors, 50 invoice specs (INV-2180 to INV-2229) and the templates used by
 * "Process new invoice". Change it together with its Python port (backend/app/seed/data.py); the parity tests fail
 * until both agree.
 */
import type { LineSpec, NewInvoiceTemplate, Vendor, VendorMeta } from '../../src/types';

export const VENDORS: Vendor[] = [
  { id: 'acme', name: 'Acme Fasteners GmbH', currency: 'EUR', contact: 'Jonas Keller', email: 'j.keller@acme-fasteners.de', country: 'Germany', address: 'Industriestraße 14, 70565 Stuttgart, Germany', refPrefix: 'AF-' },
  { id: 'vertex', name: 'Vertex Logistics Inc.', currency: 'USD', contact: 'Rachel Moore', email: 'billing@vertexlogistics.com', country: 'United States', address: '2200 Commerce Dr, Toledo, OH 43604, USA', refPrefix: 'VL-' },
  { id: 'nordic', name: 'Nordic Office Supplies AB', currency: 'USD', contact: 'Erik Lindqvist', email: 'ar@nordicoffice.se', country: 'Sweden', address: 'Kungsgatan 42, 111 35 Stockholm, Sweden', refPrefix: 'NOS-' },
  { id: 'helios', name: 'Helios Industrial Supply', currency: 'USD', contact: 'Mark Delgado', email: 'ar@heliosindustrial.com', country: 'United States', address: '915 Foundry Rd, Pittsburgh, PA 15222, USA', refPrefix: 'HIS-' },
  { id: 'brightline', name: 'Brightline Packaging', currency: 'USD', contact: 'Tara Nguyen', email: 'invoices@brightlinepack.com', country: 'United States', address: '48 Mill Pond Ave, Columbus, OH 43215, USA', refPrefix: 'BP-' },
  { id: 'meridian', name: 'Meridian Chemicals BV', currency: 'EUR', contact: 'Sanne de Vries', email: 'debiteuren@meridianchem.nl', country: 'Netherlands', address: 'Botlekweg 120, 3197 KA Rotterdam, Netherlands', refPrefix: 'MC-' },
  { id: 'atlas', name: 'Atlas Electrical Ltd', currency: 'GBP', contact: 'Oliver Hughes', email: 'accounts@atlaselectrical.co.uk', country: 'United Kingdom', address: 'Unit 7, Fenton Way, Birmingham B11 2RX, UK', refPrefix: 'AE-' },
  { id: 'summit', name: 'Summit Safety Gear', currency: 'USD', contact: 'Kevin Park', email: 'ar@summitsafety.com', country: 'United States', address: '301 Ridgeview Blvd, Denver, CO 80202, USA', refPrefix: 'SSG-' },
  { id: 'blueharbor', name: 'Blue Harbor Freight', currency: 'USD', contact: 'Lisa Grant', email: 'billing@blueharborfreight.com', country: 'United States', address: '1 Port Terminal Way, Newark, NJ 07114, USA', refPrefix: 'BHF-' },
  { id: 'kestrel', name: 'Kestrel IT Services', currency: 'GBP', contact: 'Amelia Clarke', email: 'finance@kestrel-it.co.uk', country: 'United Kingdom', address: '22 Albion Street, Leeds LS1 6HX, UK', refPrefix: 'KIT-' },
  { id: 'orion', name: 'Orion Metals SA', currency: 'EUR', contact: 'Lucas Moreau', email: 'comptabilite@orionmetals.fr', country: 'France', address: '18 Rue de la Forge, 69007 Lyon, France', refPrefix: 'OM-' },
  { id: 'pinecrest', name: 'Pinecrest Facilities', currency: 'USD', contact: 'Dana Brooks', email: 'ar@pinecrestfacilities.com', country: 'United States', address: '740 Lakeside Pkwy, Ann Arbor, MI 48104, USA', refPrefix: 'PF-' },
];

export const VENDOR_META: Record<string, VendorMeta> = {
  acme: { tax: 0.19, terms: '2/10 Net 30', requester: 'Sophie Martin' },
  vertex: { tax: 0, terms: 'Net 30', requester: 'Sophie Martin' },
  nordic: { tax: 0, terms: '2/10 Net 30', requester: 'Sophie Martin' },
  helios: { tax: 0, terms: '1/10 Net 45', requester: 'James Carter' },
  brightline: { tax: 0, terms: '2/10 Net 30', requester: 'Sophie Martin' },
  meridian: { tax: 0.21, terms: 'Net 45', requester: 'James Carter' },
  atlas: { tax: 0.2, terms: '2/10 Net 30', requester: 'James Carter' },
  summit: { tax: 0, terms: '2/10 Net 30', requester: 'Sophie Martin' },
  blueharbor: { tax: 0, terms: 'Net 30', requester: 'Sophie Martin' },
  kestrel: { tax: 0.2, terms: 'Net 30', requester: 'Elena Rossi' },
  orion: { tax: 0.2, terms: 'Net 45', requester: 'James Carter' },
  pinecrest: { tax: 0, terms: '2/10 Net 30', requester: 'Marcus Lee' },
};

export interface InvoiceSpec {
  n: number;
  v: string;
  /** hours ago received */
  h: number;
  lines: LineSpec[];
  req?: string;
  noPO?: boolean;
  noGRN?: boolean;
  ocr?: number;
  ref?: string;
  /** reuse the PO (and GRN) of another invoice: used by duplicates */
  samePOas?: number;
  /** invoice date = same as another invoice (duplicates) */
  invDateAs?: number;
  /** days between invoice date and receipt */
  invDays?: number;
  processing?: boolean;
}

export const INVOICE_SPECS: InvoiceSpec[] = [
  { n: 2180, v: 'brightline', h: 332, lines: [['Corrugated shipping boxes 18x12x10', 2000, 1.2], ['Packing tape 48mm', 240, 3.1]] },
  { n: 2181, v: 'meridian', h: 320, lines: [['Isopropyl alcohol 99% (200L drum)', 4, 312], ['Nitrile gloves (case)', 20, 38.5]] },
  { n: 2182, v: 'vertex', h: 305, lines: [['Freight FTL Detroit → Columbus', 1, 1850], ['Fuel surcharge', 1, 277.5]] },
  { n: 2183, v: 'blueharbor', h: 290, ref: 'BHF-10233', lines: [['Ocean freight 40ft HC Rotterdam → Newark', 1, 3200], ['Port handling', 1, 450]] },
  { n: 2184, v: 'atlas', h: 280, lines: [['Cable tray 300mm (3m)', 60, 24.5], ['Cable glands M20', 400, 1.15]] },
  { n: 2185, v: 'kestrel', h: 266, lines: [['Managed IT services (monthly)', 1, 2400], ['Laptop imaging', 12, 45]] },
  { n: 2186, v: 'meridian', h: 250, lines: [['Sodium hydroxide 50% (IBC)', 3, 655, 620], ['Citric acid (25kg)', 40, 31]] },
  { n: 2187, v: 'summit', h: 238, lines: [['Hi-vis vests class 2', 150, 8.4], ['Safety glasses anti-fog', 200, 4.95], ['Hard hats type I', 60, 18]] },
  { n: 2188, v: 'orion', h: 226, lines: [['Aluminium sheet 6061 2mm', 40, 96, undefined, 38], ['Stainless round bar 304 20mm', 120, 18.5]] },
  { n: 2189, v: 'meridian', h: 214, lines: [['Hydrochloric acid 32% (IBC)', 4, 540, 520], ['Hydrogen peroxide 35% (drum)', 10, 148, 142], ['Lab wipes (box)', 10, 6.2]] },
  { n: 2190, v: 'pinecrest', h: 200, lines: [['Janitorial services (monthly)', 1, 2400], ['Window cleaning', 1, 380]] },
  { n: 2191, v: 'blueharbor', h: 190, ref: 'BHF-10233', samePOas: 2183, invDateAs: 2183, lines: [['Ocean freight 40ft HC Rotterdam → Newark', 1, 3200], ['Port handling', 1, 450]] },
  { n: 2192, v: 'helios', h: 178, lines: [['Bearing 6205-2RS', 200, 6.8], ['V-belt B48', 50, 14.2], ['Grease cartridge EP2', 120, 7.5]] },
  { n: 2193, v: 'acme', h: 170, lines: [['M6 socket cap screws', 2000, 0.18], ['M6 flat washers', 2000, 0.04], ['M12 hex bolts', 300, 1.95]] },
  { n: 2194, v: 'atlas', h: 160, lines: [['LED high-bay 150W', 24, 89, undefined, 20], ['Emergency exit sign', 12, 42]] },
  { n: 2195, v: 'kestrel', h: 150, lines: [['Microsoft 365 E3 licences (monthly)', 120, 28.8]] },
  { n: 2196, v: 'nordic', h: 142, lines: [['Copy paper A4 (box)', 80, 32], ['Toner HP 89A', 12, 118]] },
  { n: 2197, v: 'vertex', h: 134, lines: [['Freight LTL Chicago → Detroit', 2, 1250], ['Fuel surcharge', 1, 350]] },
  { n: 2198, v: 'vertex', h: 126, invDays: 1, lines: [['Freight LTL Chicago → Detroit', 3, 1250], ['Fuel surcharge', 1, 525], ['Liftgate service', 3, 100]] },
  { n: 2199, v: 'brightline', h: 118, lines: [['Stretch wrap film 18in', 150, 14.85], ['Pallet labels (roll)', 40, 11.5]] },
  { n: 2200, v: 'kestrel', h: 110, lines: [['On-site support (hours)', 36, 85, undefined, 30]] },
  { n: 2201, v: 'orion', h: 100, ocr: 61, lines: [['Copper sheet C110 1mm', 25, 64, 61.5, 22], ['Brass rod CZ121 12mm', 80, 9.4]] },
  { n: 2202, v: 'summit', h: 92, noGRN: true, req: 'Sophie Martin', lines: [['Cut-resistant gloves A4', 300, 6.25], ['Ear plugs (box of 200)', 20, 24]] },
  { n: 2203, v: 'atlas', h: 84, lines: [['MCB 16A Type B', 200, 4.8], ['RCD 40A 30mA', 30, 38]] },
  { n: 2204, v: 'kestrel', h: 76, noPO: true, req: 'Elena Rossi', lines: [['Cybersecurity assessment (fixed fee)', 1, 2850]] },
  { n: 2205, v: 'helios', h: 68, lines: [['Hydraulic hose 1/2in (m)', 100, 9.8], ['JIC hose fittings', 80, 6.4]] },
  { n: 2206, v: 'pinecrest', h: 60, lines: [['HVAC filter replacement', 1, 1640]] },
  {
    n: 2207,
    v: 'acme',
    h: 52,
    req: 'Sophie Martin',
    lines: [
      ['M8 hex bolts', 500, 4.2, 4.0],
      ['M8 flat washers', 1000, 0.35],
      ['M10 nyloc nuts', 400, 0.8],
      ['Threadlocker 50ml', 10, 12.5],
    ],
  },
  { n: 2208, v: 'blueharbor', h: 48.5, lines: [['Drayage Newark → Edison', 2, 640], ['Chassis fee', 2, 95]] },
  {
    n: 2209,
    v: 'nordic',
    h: 44,
    noGRN: true,
    req: 'Sophie Martin',
    lines: [
      ['Ergonomic office chair', 4, 285],
      ['LED desk lamp', 12, 45],
      ['Whiteboard markers (box)', 20, 9],
    ],
  },
  { n: 2210, v: 'vertex', h: 40, samePOas: 2198, invDateAs: 2198, lines: [['Freight LTL Chicago → Detroit', 3, 1250], ['Fuel surcharge', 1, 525], ['Liftgate service', 3, 100]] },
  { n: 2211, v: 'pinecrest', h: 36, invDays: 1, lines: [['Janitorial services (monthly)', 1, 2400]] },
  { n: 2212, v: 'summit', h: 32, lines: [['Full-body safety harness', 5, 130, undefined, 4]] },
  { n: 2213, v: 'meridian', h: 28, lines: [['Denatured ethanol (drum)', 5, 210]] },
  { n: 2214, v: 'brightline', h: 23.5, lines: [['Void fill paper rolls', 30, 42], ['Edge protectors', 500, 0.85]] },
  {
    n: 2215,
    v: 'helios',
    h: 20,
    req: 'James Carter',
    lines: [
      ['Hydraulic pump assembly HP-400', 8, 1032, 1000],
      ['Pressure relief valve PRV-20', 48, 78],
    ],
  },
  { n: 2216, v: 'nordic', h: 17, noGRN: true, req: 'Sophie Martin', lines: [['A5 notebooks (pack of 10)', 40, 18.5], ['Ballpoint pens (box of 50)', 20, 14]] },
  { n: 2217, v: 'pinecrest', h: 15, noPO: true, req: 'Marcus Lee', lines: [['Emergency plumbing repair', 1, 1380], ['Parts: valves & fittings', 1, 265]] },
  { n: 2218, v: 'vertex', h: 13, lines: [['Freight FTL Detroit → Columbus', 1, 1850], ['Fuel surcharge', 1, 290]] },
  { n: 2219, v: 'blueharbor', h: 11, lines: [['Air freight Frankfurt → JFK (kg)', 1200, 2.36, 2.3], ['Customs clearance', 1, 185]] },
  { n: 2220, v: 'orion', h: 9, lines: [['Titanium bar Gr5 25mm (kg)', 60, 92], ['Nickel alloy 625 plate (kg)', 20, 61]] },
  { n: 2221, v: 'summit', h: 8, lines: [['Safety boots S3', 24, 72]] },
  { n: 2222, v: 'atlas', h: 7, lines: [['Armoured cable SWA 4c 6mm (m)', 600, 5.09, 5.0]] },
  { n: 2223, v: 'pinecrest', h: 6, invDays: 1, lines: [['Janitorial services (monthly)', 1, 2415]] },
  { n: 2224, v: 'summit', h: 5, lines: [['Nitrile gloves (case)', 12, 40, undefined, 11]] },
  { n: 2225, v: 'kestrel', h: 4, lines: [['Network engineer (days)', 10, 254.5, 250]] },
  { n: 2226, v: 'brightline', h: 3, lines: [['Corrugated shipping boxes 18x12x10', 1500, 1.2]] },
  { n: 2227, v: 'nordic', h: 2, lines: [['Desk organiser', 25, 22]] },
  { n: 2228, v: 'atlas', h: 0.2, processing: true, lines: [['Distribution board 12-way', 10, 154.2, 150]] },
  { n: 2229, v: 'meridian', h: 0.1, processing: true, lines: [['Acetone (drum)', 3, 245]] },
];

export const NEW_INVOICE_TEMPLATES: NewInvoiceTemplate[] = [
  {
    v: 'brightline',
    tax: 0.08,
    lines: [
      ['Corrugated shipping boxes 18x12x10', 1000, 1.218, 1.2],
      ['Stretch wrap film 18in', 120, 14.85],
    ],
  },
  { v: 'meridian', lines: [['Isopropyl alcohol 99% (200L drum)', 3, 326, 312], ['Nitrile gloves (case)', 10, 38.5]] },
  { v: 'summit', lines: [['Hi-vis vests class 2', 100, 8.4], ['Hard hats type I', 30, 18]] },
  { v: 'blueharbor', lines: [['Drayage Newark → Edison', 3, 640], ['Chassis fee', 3, 95]] },
  { v: 'atlas', lines: [['Cable glands M20', 300, 1.15], ['MCB 16A Type B', 100, 4.8]] },
];
