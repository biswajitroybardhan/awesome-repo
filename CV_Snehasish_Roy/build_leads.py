# -*- coding: utf-8 -*-
"""Live job leads sheet (DOCX + PDF) - verified links only."""
import os
from itertools import groupby

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

OUT = os.path.dirname(os.path.abspath(__file__))
NAVY = RGBColor(0x1F, 0x38, 0x64)
ACCENT = RGBColor(0x2F, 0x54, 0x96)
GREY = RGBColor(0x44, 0x44, 0x44)
LIGHT = RGBColor(0x5A, 0x5A, 0x5A)

CHECKED = "1 November 2026"

# Every row carries a selection score out of 5 - the chance of actually being
# hired, not how much the job suits. Five yes/no tests, one point each:
#   English  - the advert and the workplace run in English
#   Visa     - the employer can sponsor this occupation at this level: no
#              lottery, no points test, no multi-year queue
#   Level    - the advert asks for roughly 3-8 years plus a degree
#   Material - spares, consumables or materials, in an industrial/technical setting
#   Reach    - the employer demonstrably hires from outside the country, or the
#              route needs no employer at all
# Half points where the evidence is genuinely partial. Rows are ordered by score,
# and within a score by the order I would work down the list.
# (role, employer, place, why it fits, status and gate, url, link label, score)
ROLES = [

    # ---------------------------------------------------------- tier 5.0
    ("Buyer - Trading Items and Consumables",
     "NAFFCO",
     "Dubai, UAE",
     "Buying exactly what you buy now: anchors, structural hardware, fasteners, abrasives, "
     "welding consumables, packing materials and workshop tools, recorded in Oracle ERP. The "
     "advert asks 3-5 years and names Hilti, Fischer and Wurth. The closest match to your daily "
     "work on this sheet, in a market that hires from India as a matter of routine.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa, no points test. English.",
     "https://www.linkedin.com/jobs/view/4481936830",
     "linkedin.com - job 4481936830", 5.0),

    ("Buyer",
     "TECNIMONT (Maire Group)",
     "Abu Dhabi, UAE",
     "Project buyer on an EPC contract: bid tabulations, purchase recommendations, commercial "
     "negotiation, PO issue and expediting, alongside engineering, inspection and logistics. The "
     "same purchase cycle as a steel plant, run against a project schedule.",
     "Live on LinkedIn, 1 Nov 2026. Asks 3-4 years of EPC buying. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4477359481",
     "linkedin.com - job 4477359481", 5.0),

    ("Procurement Executive",
     "Al Ghurair",
     "Dubai, UAE",
     "Category buying and supplier management for a large Dubai conglomerate: sourcing, "
     "negotiation, supplier registration in Oracle, payment terms and gate passes for JAFZA "
     "sites. Builds directly on the vendor side of your current role.",
     "Live on LinkedIn, 1 Nov 2026. Asks 3-5 years. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4481108040",
     "linkedin.com - job 4481108040", 5.0),

    ("Purchase Officer - Trucks & Vehicles",
     "NAFFCO",
     "Dubai, UAE",
     "Buying parts and services for a truck and vehicle fleet - vehicle spares, lubricants, "
     "supplier follow-up and purchase orders. The nearest Gulf match to your vehicle-spares and "
     "lubricant portfolio.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4478143782",
     "linkedin.com - job 4478143782", 5.0),

    ("Senior Storekeeper",
     "James L Williams Middle East",
     "Dubai, UAE",
     "Senior stores role with an MEP contractor: material control, issue against requisitions, "
     "stock reconciliation, supervision of store assistants. Your FSNL seniority and 1,000+ "
     "line-item stores fit the scope exactly.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4432401556",
     "linkedin.com - job 4432401556", 5.0),

    ("Storeperson",
     "Hancock Industries / Northern Testing",
     "Winnellie, Darwin NT, Australia",
     "Receiving, checking deliveries against documents, stock records, stocktakes, dispatch. The "
     "only Australian advert on this sheet that names visa sponsorship in the text itself: NT "
     "DAMA nomination, subject to approval. Salary $67,510/yr.",
     "Full time, posted 28 Oct 2026. Sponsorship stated in the advert - still the highest-odds "
     "Australian role here.",
     "https://au.seek.com/job/95546696",
     "au.seek.com - job 95546696", 5.0),

    # ---------------------------------------------------------- tier 4.5
    ("IT Purchasing Coordinator",
     "New Zealand Steel (Bluescope)",
     "Glenbrook, Auckland, NZ",
     "Purchasing coordination inside a steel plant: purchase requests, supplier quotes, PO "
     "creation, matching goods received against invoices. The closest match on this list to what "
     "you do daily - 40 indents a month, steel-plant stores, SAP-style discipline.",
     "6-month fixed term, closes Tue 17 Nov 2026. Job no. 8745. AEWV: NZ Steel is a large "
     "accredited employer, but the fixed term is the weak point.",
     "https://nzsteel.careercentre.net.nz/job/it-purchasing-coordinator/glenbrook/2230",
     "nzsteel.careercentre.net.nz", 4.5),

    ("Overseas Purchasing",
     "Hotel-amenity manufacturer (via Daijob)",
     "Tokyo, Japan",
     "Buying from overseas suppliers for a manufacturer with a global share in hotel amenities. "
     "The advert asks for English ability and purchasing experience and states no Japanese "
     "requirement - rare in Japan, and the reason this row scores as high as it does.",
     "Live on Daijob, 1 Nov 2026. JPY 4.0-6.0M/yr, dormitory JPY 9,000/month. Employer sponsors "
     "the work visa.",
     "https://www.daijob.com/en/jobs/detail/1555495",
     "daijob.com - job 1555495", 4.5),

    ("Procurement & Sourcing Manager",
     "Gauder GmbH",
     "Berlin, Germany",
     "Supplier qualification and sourcing for an e-commerce home-improvement brand: finding "
     "products, benchmarking samples, auditing suppliers, coordinating inbound goods across "
     "warehouses. English C1 is the stated language; no German required.",
     "Live on LinkedIn, 1 Nov 2026. Asks 2-5 years; permanent, immediate start. Route: the "
     "Opportunity Card lets you move first and job-hunt from inside Germany.",
     "https://www.linkedin.com/jobs/view/4480046834",
     "linkedin.com - job 4480046834", 4.5),

    ("Purchaser",
     "Emirates Electrical Engineering (Al Rostamani Group)",
     "Dubai, UAE",
     "Project materials purchasing for an electrical contractor: placing orders for materials, "
     "equipment, plant hire, labour hire, subcontracts and services, then tracking delivery to "
     "site, supplier performance and purchase records. Equipment, hire and subcontract buying is "
     "the same commercial shape as your spares and services portfolio.",
     "Live on LinkedIn, 1 Nov 2026. Asks 5 years of project materials purchasing; a degree is "
     "preferred, not required. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4478783763",
     "linkedin.com - job 4478783763", 4.5),

    ("Storekeeper",
     "Al-Futtaim Automotive",
     "Dubai, UAE",
     "Automotive parts stores in one of the Gulf's largest dealer groups: receiving, binning, "
     "issuing against job cards, stock counts. Your 1,000+ line-item stores experience maps "
     "across without translation.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa. Scored below the buyer roles: the "
     "title sits under your experience.",
     "https://www.linkedin.com/jobs/view/4484458326",
     "linkedin.com - job 4484458326", 4.5),

    ("Storekeeper",
     "Noorka Logistics",
     "Dubai, UAE",
     "Warehouse and stores keeping for a logistics operator: goods in, storage, dispatch, stock "
     "records. A fast bridge into Dubai if speed matters more than title.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4482635585",
     "linkedin.com - job 4482635585", 4.5),

    ("Storekeeper",
     "Sundus",
     "Sharjah, UAE",
     "Stores keeping on the Sharjah industrial side - usually lower housing cost than Dubai and "
     "a shorter commute. Same core duties, slightly less competition per vacancy.",
     "Live on LinkedIn, 1 Nov 2026. Employer-sponsored visa.",
     "https://www.linkedin.com/jobs/view/4476178954",
     "linkedin.com - job 4476178954", 4.5),

    # ---------------------------------------------------------- tier 4.0
    ("Buyer - Steelmaking and Finishing",
     "ArcelorMittal",
     "Luxembourg",
     "The most junior of the current Luxembourg buyer openings. Category buying for steelmaking "
     "and finishing: spares, consumables and services for the production lines, supplier "
     "negotiation and contract follow-up. The closest ArcelorMittal role to your IISCO stores and "
     "spares work.",
     "Posted 30 Oct 2026, no closing date. English-run function. Gate: EU Blue Card or a work "
     "permit after Luxembourg's labour-market test.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/42788",
     "ArcelorMittal - req 42788", 4.0),

    ("Buyer - General Industrial Services",
     "ArcelorMittal",
     "Belval, Luxembourg",
     "Indirect buying of industrial services for the Belval site - the services half of the same "
     "plant purchasing you do now. English-run function; French helps with site suppliers.",
     "Posted 22 Sep 2026, no closing date. Gate: Blue Card or labour-market test.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/40147",
     "ArcelorMittal - req 40147", 4.0),

    ("Procurement Specialist (Raw and Consumables)",
     "Foster Clark Products Ltd",
     "San Gwann, Malta",
     "Sourcing projects for new product development plus consumables buying for the factories: "
     "requisition review, timely PO placement, expediting. Food manufacturing rather than steel, "
     "but the purchase-to-pay cycle and the consumables portfolio are identical.",
     "Live on LinkedIn, 1 Nov 2026. English is an official language. Gate: employer applies for a "
     "Single Permit after a labour-market test.",
     "https://www.linkedin.com/jobs/view/4477805587",
     "linkedin.com - job 4477805587", 4.0),

    ("Procurement Manager",
     "Crane Currency",
     "Valletta, Malta",
     "Buying for a banknote printer: technical consumables, capital equipment and services for a "
     "secure manufacturing site. Manager title with EUR 45-53k stated; the technical-stores and "
     "spares background is the transferable part.",
     "Live on LinkedIn, 1 Nov 2026. EUR 45,000-53,000. English. Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4471868858",
     "linkedin.com - job 4471868858", 4.0),

    ("Stores Supervisor",
     "JMC Aviation (for an aviation client)",
     "Luqa, Malta",
     "Stores supervision in Malta's aviation maintenance cluster: receiving, binning, issuing, "
     "tooling and parts traceability, reporting to a Supply Chain Manager. Malta's MRO base "
     "(Lufthansa Technik, VistaJet, easyJet) is the strongest technical-stores market on the "
     "island.",
     "Live on LinkedIn, 1 Nov 2026. Permanent, full time. Aviation stores experience preferred; "
     "the recruiter screens for it. Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4484462440",
     "linkedin.com - job 4484462440", 4.0),

    ("Aircraft Parts and Inventory Specialist",
     "VistaJet",
     "Luqa, Malta",
     "Parts and inventory control for a business-aviation operator at Luqa. The advert says the "
     "aviation-specific knowledge and systems can be learned on the job, with training and "
     "support - which is exactly the opening a stores professional from another industry needs.",
     "Live on LinkedIn, 1 Nov 2026. Includes on-call rotation on weekends and public holidays. "
     "Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4452985911",
     "linkedin.com - job 4452985911", 4.0),

    ("Supply Chain Management Expert - Materials and Logistics",
     "Lufthansa Technik Malta",
     "Luqa, Malta",
     "Coordinates logistics and material flow during aircraft layovers: monitoring material "
     "consumption, allocations, priority shipments, transfers and returns, working between "
     "warehouse, production and the customer. SAP, fluent English, material-control discipline - "
     "your stores reporting experience in a heavier technical setting.",
     "Live on the company site and LinkedIn, 1 Nov 2026. Apply direct: recruitment@ltm.com.mt. "
     "Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4476433038",
     "linkedin.com - job 4476433038", 4.0),

    ("Strategic Procurement Specialist",
     "ContourGlobal",
     "Milan, Italy",
     "Procurement for a power producer's plant portfolio: sourcing, tendering, supplier "
     "management and contract execution for O&M spares and services. The closest Italian "
     "equivalent of buying and storing spares for a captive plant, and one of the few Italian "
     "adverts written in English.",
     "Live on LinkedIn, 1 Nov 2026. English advert; Italian helps with local suppliers but is not "
     "stated as required. Gate: EU Blue Card or Decreto Flussi quota.",
     "https://www.linkedin.com/jobs/view/4468572110",
     "linkedin.com - job 4468572110", 4.0),

    ("Buyer - Regional Category",
     "AGCO",
     "Breganze, Vicenza, Italy",
     "Category buying for an agricultural-machinery plant: castings, components and indirect "
     "spend. Steel-plant buying discipline transfers, and the advert is in English with the "
     "salary published.",
     "Live on LinkedIn, 1 Nov 2026. EUR 40,000-50,000 stated. Gate: Blue Card or Decreto Flussi.",
     "https://www.linkedin.com/jobs/view/4477916819",
     "linkedin.com - job 4477916819", 4.0),

    ("Stores & Purchasing Coordinator",
     "Millbrook Resort",
     "Queenstown-Lakes, Otago, NZ",
     "One role covering hands-on stores operations plus purchasing and inventory management, "
     "working alongside a stores assistant and the procurement team. Your FSNL job in one "
     "description, in a resort rather than a plant.",
     "Permanent full time, listed 30 Oct 2026. Gate: AEWV, employer accreditation.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory/otago/"
     "queenstown-lakes/full-time/listing/6204700621",
     "trademe.co.nz - listing 6204700621", 4.0),

    ("Procurement and Inventory Coordinator",
     "Acorn Manufacturing Group",
     "Motueka, Tasman, NZ",
     "Owns the purchase order lifecycle, inventory accuracy, supplier relationships and inbound "
     "freight for a NZ manufacturer. Matches your indent-to-PO cycle and stock reconciliation.",
     "$75,000-85,000. Permanent, listed 14 Oct 2026. Gate: AEWV.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory/"
     "nelson-tasman/tasman/full-time/listing/6180228101",
     "trademe.co.nz - listing 6180228101", 4.0),

    ("Workshop Procurement and Planning Coordinator",
     "Tanker Solutions Ltd",
     "Porirua, Wellington, NZ",
     "Purchasing from local and overseas suppliers, inventory and stock control, plus production "
     "planning in a heavy fabrication workshop. Spare-parts and consumables background fits the "
     "material list closely.",
     "Permanent, listed 7 Oct 2026; closes early Nov - apply first. Gate: AEWV.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory/"
     "wellington/porirua/full-time/listing/6167304907",
     "trademe.co.nz - listing 6167304907", 4.0),

    ("Local Inventory Controller",
     "Toyota New Zealand",
     "Palmerston North, NZ",
     "Inventory control for an automotive brand - the same material family as the vehicle spares "
     "and lubricants you hold, with a strong name for a first NZ entry.",
     "Contract, full time, listed 27 Oct 2026. Gate: AEWV.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory/"
     "manawatu-whanganui/palmerston-north/full-time/listing/6199638210",
     "trademe.co.nz - listing 6199638210", 4.0),

    ("Local Cross-Category Buyer",
     "BASF",
     "Tokyo, Japan",
     "Cross-category local buying for BASF in Japan - indirect categories, tenders and supplier "
     "management inside an international procurement system. Strong employer, weak language "
     "position: local supplier work usually needs Japanese.",
     "Live on LinkedIn, 1 Nov 2026. Japanese likely needed for the local-supplier half of the "
     "role - confirm before applying.",
     "https://www.linkedin.com/jobs/view/4480658693",
     "linkedin.com - job 4480658693", 4.0),

    # ---------------------------------------------------------- tier 3.5
    ("Procurement Specialist",
     "DuluxGroup (Lincoln Sentry)",
     "Acacia Ridge, Brisbane, Australia",
     "Buying and supplier management for a building-hardware distributor: domestic and "
     "international suppliers, SAP, advanced Excel, negotiation. A buyer title rather than a "
     "stores one, and close to a technical-spares portfolio.",
     "Full time, permanent. No sponsorship stated - the employer would have to nominate, and a "
     "482 needs the occupation on the skilled list.",
     "https://www.linkedin.com/jobs/view/4476634792",
     "linkedin.com - job 4476634792", 3.5),

    ("Procurement Specialist",
     "TransAlta",
     "Perth, WA, Australia",
     "Procurement for a power generator's Australian fleet - parts, services and maintenance "
     "contracts for heavy plant. The same shape as buying spares and consumables for a plant, in "
     "a different industry.",
     "Full time. No sponsorship stated - the employer would have to nominate.",
     "https://www.linkedin.com/jobs/view/4484425251",
     "linkedin.com - job 4484425251", 3.5),

    ("Inventory Coordinator",
     "CARTERS (Wellington South, Rongotai)",
     "Wellington, NZ",
     "Stock accuracy ownership: ordering from preferred suppliers, verifying prices, goods-in "
     "checks, following up purchase orders, stocktakes. Building-products trade store, same "
     "issue-against-indent discipline.",
     "Permanent, posted 22 Oct 2026, closes 21 Nov 2026. Gate: AEWV. Scored down on level - the "
     "role is a step below your current scope.",
     "https://careers.carters.co.nz/jobdetails/ajid/bZRW8/"
     "Inventory-Coordinator-CSR,38460.html",
     "careers.carters.co.nz - ref 38460", 3.5),

    ("Procurement & Inventory Specialist",
     "Mitre 10 Ponsonby",
     "Auckland City, NZ",
     "Owns procurement and inventory for a busy retail store - supplier contact, ordering, stock "
     "levels and availability. A realistic first NZ role rather than a career move.",
     "Permanent, listed 20 Oct 2026. Gate: AEWV. Retail rather than industrial.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory/auckland/"
     "auckland-city/full-time/listing/6188099539",
     "trademe.co.nz - listing 6188099539", 3.5),

    ("Inventory Coordinator (2 roles)",
     "Mitre 10 MEGA Henderson & Westgate",
     "Waitakere City, Auckland, NZ",
     "Newly created specialist inventory roles - governance, accuracy, process discipline, "
     "working with department managers during an SAP changeover. Two positions, one per store.",
     "Permanent, listed 18 Oct 2026. Gate: AEWV. Retail rather than industrial.",
     "https://www.trademe.co.nz/a/jobs/other/auckland/waitakere-city/full-time/listing/6186519205",
     "trademe.co.nz - listing 6186519205", 3.5),

    ("Warehouse & Inventory Coordinator",
     "Downer EDI Services (Telecommunications)",
     "Hamilton, Waikato, NZ",
     "Inventory records, purchase order processing, stock movements and returns, dispatch to "
     "field crews. Also advertised in Porirua if you prefer Wellington.",
     "Permanent, listed 15 Oct 2026. Gate: AEWV. Scored down on level and material.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/storepersons-warehousing/waikato/"
     "hamilton/full-time/listing/6182129720",
     "trademe.co.nz - listing 6182129720", 3.5),

    ("Material Coordinator",
     "easyJet Engineering Malta",
     "Luqa, Malta",
     "Aircraft material coordination: parts availability for the maintenance base, unserviceable "
     "returns, logistics. Included for the sector, not the odds - the advert asks for aviation "
     "experience and SAP/AMOS.",
     "Live on LinkedIn, 1 Nov 2026. Aviation experience and AMOS required. Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4479146942",
     "linkedin.com - job 4479146942", 3.5),

    ("Procurement & Sales Officer",
     "Abertax Quality Ltd",
     "Paola, Malta",
     "Buying plus customer quotations for a manufacturer of battery and water-treatment "
     "components: MRP-driven purchasing, supplier follow-up, sales support. Small company, broad "
     "role - a realistic entry point if the bigger Maltese employers stay silent.",
     "Live on LinkedIn, 1 Nov 2026. English. Gate: Single Permit.",
     "https://www.linkedin.com/jobs/view/4335369032",
     "linkedin.com - job 4335369032", 3.5),

    ("Service & Spare Parts Specialist",
     "Tenova",
     "Castellanza, Varese, Italy",
     "Spare-parts and service quotations for machine tools: part identification, spare-parts "
     "lists, customer quotations, order follow-up, technical upgrades. Real spare-parts work, but "
     "the advert wants a CNC machine-tool and service background you do not have.",
     "Live on LinkedIn, 1 Nov 2026, advert in English. Gate: Blue Card or Decreto Flussi; "
     "Italian needed for the customer side.",
     "https://www.linkedin.com/jobs/view/4478902124",
     "linkedin.com - job 4478902124", 3.5),

    # ---------------------------------------------------------- tier 3.0
    ("Lead Buyer - Refractory",
     "ArcelorMittal",
     "Luxembourg",
     "Category ownership for refractory materials - the consumable side of steelmaking that you "
     "already buy, store and issue. The material knowledge is genuinely yours; the title is a "
     "stretch.",
     "Posted 25 Sep 2026, no closing date. Lead Buyer level: expect several years of strategic "
     "sourcing and tendering. One attempt, not a campaign.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/39924",
     "ArcelorMittal - req 39924", 3.0),

    ("Buyer",
     "Cleveland-Cliffs",
     "Toledo, Ohio, USA",
     "Operational buying inside a US steel producer: procure-to-pay for assigned commodities, "
     "RFQ/RFP issue, bid analysis, purchase award, expediting. The same transaction set you run "
     "now, at a steel company - the best job on this sheet, and the one you cannot reach.",
     "Live on LinkedIn, 1 Nov 2026. No sponsorship stated, no relocation. Gate: H-1B lottery or "
     "L-1B only.",
     "https://www.linkedin.com/jobs/view/4465579756",
     "linkedin.com - job 4465579756", 3.0),

    ("Technical Buyer PII",
     "Danieli Corporation",
     "Cranberry Township, Pennsylvania, USA",
     "Technical buying of equipment and spare parts for rolling mills and metals plant - the OEM "
     "side of the spares you store and issue. Danieli also owns Danieli India Ltd in Salt Lake, "
     "Kolkata, which is the intracompany route.",
     "Live on LinkedIn, 1 Nov 2026. 'Experienced' buyer; no sponsorship stated. Gate: H-1B or "
     "L-1B.",
     "https://www.linkedin.com/jobs/view/4456267862",
     "linkedin.com - job 4456267862", 3.0),

    ("Purchasing Agent",
     "Schuff Steel",
     "Phoenix, Arizona (also Humble, Texas), USA",
     "Buying structural steel and outsourced plate work against MRP demand: material "
     "availability, price volatility, supplier performance. Steel buying in English at a level "
     "close to yours.",
     "Live on LinkedIn, 1 Nov 2026. No sponsorship stated. Gate: H-1B or L-1B.",
     "https://www.linkedin.com/jobs/view/4482556090",
     "linkedin.com - job 4482556090", 3.0),

    ("Steel Procurer",
     "T&B Tube",
     "Gary, Indiana, USA",
     "MRP-driven buying of steel and raw materials for a tube mill: raising and managing POs, "
     "chasing on-time delivery, resolving shortages and quality claims. The indent-to-delivery "
     "cycle, in English.",
     "Live on LinkedIn, 1 Nov 2026. No sponsorship stated. Gate: H-1B or L-1B.",
     "https://www.linkedin.com/jobs/view/4472094122",
     "linkedin.com - job 4472094122", 3.0),

    # ---------------------------------------------------------- tier 2.5
    ("Lead Buyer - Interim & Professional Services",
     "ArcelorMittal",
     "Luxembourg",
     "Buying interim staff and professional services across the group. Commercial rather than "
     "technical buying - your MBA supply-chain work and vendor negotiation are the relevant parts.",
     "Posted 20 Oct 2026, no closing date. Lead Buyer level, indirect services - two stretches at "
     "once.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/42354",
     "ArcelorMittal - req 42354", 2.5),

    ("Lead Buyer - Rail Assets and Logistics",
     "ArcelorMittal",
     "Luxembourg",
     "Buying and contract management for rail and logistics assets - wagons, locomotives and "
     "logistics equipment. Adjacent to your transport and spares experience, at category-manager "
     "level.",
     "Posted 3 Sep 2026, no closing date. Lead Buyer level.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/39145",
     "ArcelorMittal - req 39145", 2.5),

    ("Lead Buyer - Travel and Fleet",
     "ArcelorMittal",
     "Luxembourg",
     "Category buying for travel and the vehicle fleet. Fleet buying is the closest thing in "
     "Luxembourg to your vehicle-spares and lubricants portfolio, but the title is two levels up.",
     "Posted 25 Sep 2026, no closing date. Lead Buyer level.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/job/41405",
     "ArcelorMittal - req 41405", 2.5),

    ("Technical Inventory Officer",
     "MSC Cruises",
     "Valletta, Malta (shipboard)",
     "Technical spare-parts inventory on a cruise ship, working with the Chief Engineer: stock "
     "levels, requisitions, AMOS records. Real stores work on your material families, but the job "
     "is at sea on rotation - not a family-settlement route.",
     "Live on LinkedIn, 1 Nov 2026. Shipboard contract; no settled base in Malta.",
     "https://www.linkedin.com/jobs/view/4396586554",
     "linkedin.com - job 4396586554", 2.5),

    ("Engine Storekeeper",
     "Explora Journeys",
     "Valletta, Malta (shipboard)",
     "Engine stores on board: loading, storage, discharge, AMOS inventory accuracy, par levels, "
     "safety and sanitation standards. Same work, same systems, no home address.",
     "Live on LinkedIn, 1 Nov 2026. Shipboard contract.",
     "https://www.linkedin.com/jobs/view/4395983062",
     "linkedin.com - job 4395983062", 2.5),
]

DEAD = [
    ("United States - SteelFab Procurement Specialist, Charlotte NC",
     "the application form asks 'Are you a US citizen?' - a hard gate, not a preference"),
    ("Germany - AIXTRON Category Buyer, Herzogenrath",
     "advertised and interviewed in German, and asks 5-10 years of category management"),
    ("Germany - EagleBurgmann Global Commodity Buyer, Wolfratshausen",
     "requires business-fluent German plus 5-10 years of global category management"),
    ("Australia - Ertech Senior Procurement Officer, Perth",
     "states 'MUST hold valid Australian Working Rights'"),
    ("Japan - Rakuten Hardware/Indirect Sourcing, Tokyo",
     "requires Japanese at N1 or native level, despite an English-language advert"),
    ("Japan - Takeda Sourcing Specialist, Osaka",
     "requires native-level Japanese"),
    ("Canada - storekeeper, Hamilton ON (Job Bank 50610841)",
     "$28.23-31.44/hr, but the ad says do not apply without Canadian work authorisation"),
    ("Canada - purchasing clerk, Edmonton AB (Job Bank 50542730)",
     "$20-25/hr, same restriction - citizens, PRs or valid work-permit holders only"),
    ("Singapore - store and inventory roles (MyCareersFuture)",
     "S$3,000-4,300/month is below the S$5,600 Employment Pass threshold"),
    ("Cargolux - Agent Warehouse Control (req 432)",
     "requires English + French + German"),
    ("Renesas - Sr Procurement/Purchasing, Tokyo",
     "Japanese-language role and Japanese-language application"),
    ("Health NZ - Purchasing Officer, Burwood", "listing now redirects to a search page"),
    ("Allied Medical - Inventory Controller, North Shore", "listing now redirects to a search page"),
    ("Fonterra - stores role", "closed"),
    ("Hilton - stores role", "closed"),
    ("PepsiCo - supply chain role", "no relocation support offered"),
    ("Tatua - stores role", "closed 18 Oct 2026"),
    ("Luxembourg - uni.lu Procurement Officer", "requires French C1"),
    ("Luxembourg - Luxair Magasinier", "requires CATP magasinier + French"),
    ("Malta - SASMAR Inventory & Procurement Specialist, Ta' Xbiex",
     "states that applicants need full, unrestricted Maltese work rights and that no visa or "
     "permit support is available"),
    ("Malta - Malta International Airport Projects Procurement Specialist, Luqa",
     "asks 10 years of project procurement plus FIDIC/NEC contracts and MRICS - a different "
     "profession"),
    ("Italy - Nidec Buyer", "asks for excellent Italian and English"),
    ("Italy - EBARA Pumps Buyer", "advertised in Italian only"),
    ("Italy - Haiki+ procurement role", "advertised in Italian only"),
    ("Italy - Contship Italia procurement role", "advertised in Italian only"),
]

PORTALS = [
    ("New Zealand - Trade Me Jobs, purchasing & inventory",
     "All current NZ buying / stores / inventory vacancies, same source as the roles above.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/purchasing-inventory"),
    ("New Zealand - Trade Me Jobs, storepersons & warehousing",
     "Shop-floor stores and warehouse roles, often with immediate starts.",
     "https://www.trademe.co.nz/a/jobs/manufacturing-operations/storepersons-warehousing"),
    ("New Zealand - SEEK",
     "Everything indexed in NZ, including roles not listed on Trade Me.",
     "https://nz.seek.com/storeperson-jobs"),
    ("Australia - SEEK, storeperson with sponsorship keyword",
     "Broad filter; check each ad for visa sponsorship wording before applying.",
     "https://au.seek.com/storeperson-sponsorship-jobs"),
    ("Australia - Visa Sponsor Jobs",
     "Free board that gathers ads naming sponsorship; no membership needed.",
     "https://visasponsor.jobs/"),
    ("Luxembourg - ArcelorMittal careers (all Luxembourg reqs)",
     "The company's own Oracle feed: filter Location = Luxembourg. 73 open reqs on 31 Oct 2026, "
     "12 in buying / supply / logistics.",
     "https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001/jobs"),
    ("Europe - EURES (includes Luxembourg and Germany)",
     "Official EU job-mobility portal: search by country and by occupation, with the work-permit "
     "rules shown on each vacancy.",
     "https://eures.europa.eu/index_en"),
    ("Canada - Job Bank",
     "Government board. Read the 'Who can apply' box first: most ads exclude anyone without "
     "Canadian work authorisation.",
     "https://www.jobbank.gc.ca/jobsearch/"),
    ("Canada - Express Entry (IRCC)",
     "The realistic route in: your MBA and eight years of skilled experience count. Check your "
     "CRS score before spending on applications.",
     "https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/"
     "express-entry.html"),
    ("UAE - LinkedIn Jobs, storekeeper, buyer and purchase officer",
     "Where the live Gulf roles above came from. Filter to Dubai and Sharjah, last 7 days.",
     "https://www.linkedin.com/jobs/search/?keywords=storekeeper&location=Dubai"),
    ("Japan - Daijob",
     "Bilingual (English) roles in Japan, including supply chain and logistics.",
     "https://www.daijob.com/en/"),
    ("Malta - KeepMePosted",
     "The main Maltese jobs board. Search 'procurement', 'stores', 'buyer'; most ads are in "
     "English and state whether a permit is supported.",
     "https://www.keepmeposted.com.mt/"),
    ("Malta - JobsPlus (government employment service)",
     "The national portal, including the Single Permit vacancy register employers must use for "
     "the labour-market test. The clearest signal that a role is open to a third-country "
     "national.",
     "https://jobsplus.gov.mt/"),
    ("Italy - LinkedIn Jobs, buyer and procurement, Italy filter",
     "English-language adverts are a minority, but the filter is where the three live roles above "
     "came from. Check Lombardy and Veneto weekly.",
     "https://www.linkedin.com/jobs/search/?keywords=buyer&location=Italy"),
    ("Konoike Group - corporate careers (internal transfer route)",
     "FSNL is part of Konoike Transport. Ask HR about group vacancies in Japan and Germany "
     "before applying cold; the group page lists operating companies.",
     "https://www.konoike.net/en/"),
]

# Scores: 1-5, higher is better. (country, geo, econ, safety, education, community,
# violence, air, tax, medical, old-age, quality total, access, final)
RANK = [
    ("Singapore", 5, 5, 5, 5, 4, 5, 2, 5, 3, 5, 44, 2, 46),
    ("Japan", 4, 3, 5, 5, 2, 5, 3, 3, 5, 2, 37, 7, 44),
    ("Australia", 3, 4, 2, 4, 4, 4, 5, 4, 4, 4.5, 38.5, 5, 43.5),
    ("UAE", 1, 5, 5, 1, 5, 4, 1, 5, 3, 3, 33, 9, 42),
    ("New Zealand", 5, 2, 2, 2, 4, 3, 4, 5, 2, 4, 33, 6, 39),
    ("Luxembourg", 5, 4, 4, 3, 3, 3, 4, 2, 4, 4, 36, 3, 39),
    ("Canada", 4, 2, 2, 3, 5, 2, 4, 3, 2, 4, 31, 5, 36),
    ("Germany", 3, 4, 3, 2, 3, 4, 3, 1, 4, 4, 31, 5, 36),
]

# Raw figures, one row per metric, countries in the same order as RANK.
EVIDENCE = [
    ("Global Peace Index 2026 - rank (score)",
     ["8 (1.435)", "10 (1.489)", "20 (1.602)", "73 (1.927)",
      "2 (1.343)", "not ranked", "14 (1.525)", "28 (1.657)"]),
    ("GDP per head, PPP, 2024 (US$)",
     ["153,161", "54,156", "72,118", "79,344",
      "55,794", "156,079", "65,483", "73,957"]),
    ("Unemployment 2024 (%)",
     ["2.7", "2.5", "3.9", "2.2", "4.7", "6.4", "6.4", "3.4"]),
    ("Safety index 2026 (Numbeo, higher = safer)",
     ["77.5", "77.2", "52.5", "86.0", "51.2", "66.8", "54.4", "61.6"]),
    ("PISA 2022 mathematics (OECD average 472)",
     ["575", "536", "525", "425", "479", "483", "497", "475"]),
    ("Homicides per 100,000 (years in note)",
     ["0.07", "0.23", "0.85", "0.69", "1.46", "1.53", "1.98", "0.91"]),
    ("PM2.5, 2025 annual average (ug/m3)",
     ["11.9", "9.8", "4.4", "36.4", "5.1", "7.4", "7.4", "9.4"]),
    ("Tax wedge, single average wage, 2025 (%)",
     ["n/a*", "33.1", "27.9", "0*", "20.8", "40.2", "32.1", "49.3"]),
    ("Health care index 2026 (Numbeo)",
     ["71.9", "80.1", "72.0", "70.8", "68.2", "74.2", "68.6", "72.4"]),
    ("Pension grade 2025 (Mercer index)",
     ["A", "C", "B+", "C+", "B", "n/a**", "B", "B"]),
]

COUNTRY_ORDER = ["SG", "JP", "AU", "AE", "NZ", "LU", "CA", "DE"]


# ------------------------------------------------------------------ helpers
def add_hyperlink(paragraph, url, text, size=8.4, bold=False):
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True)
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "2F5496")
    rPr.append(color)
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rPr.append(u)
    if bold:
        rPr.append(OxmlElement("w:b"))
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(size * 2)))
    rPr.append(sz)
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:ascii"), "Calibri")
    fonts.set(qn("w:hAnsi"), "Calibri")
    rPr.append(fonts)
    new_run.append(rPr)
    t = OxmlElement("w:t")
    t.text = text
    new_run.append(t)
    hl.append(new_run)
    paragraph._p.append(hl)
    return hl


def _border(p, color="BFBFBF", sz=6):
    pPr = p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(sz))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    pPr.append(pbdr)


def shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def cell_borders(table):
    tbl = table._tbl
    tblPr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement("w:" + edge)
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "D0D0D0")
        borders.append(el)
    tblPr.append(borders)


def keep_row(row):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))


def repeat_header(table):
    trPr = table.rows[0]._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))


def keep_table_together(table):
    """Stop Word splitting a short table across pages."""
    rows = list(table.rows)
    for row in rows[:-1]:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True


def set_cell_margins(table, left, right, top=0.02, bottom=0.02):
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement("w:" + side)
        el.set(qn("w:w"), str(int(val * 1440)))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblPr.append(mar)


# ------------------------------------------------------------------ document
def build(path):
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
    sec.left_margin = sec.right_margin = Inches(0.65)
    sec.top_margin = Inches(0.55)
    sec.bottom_margin = Inches(0.5)

    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(9.2)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.line_spacing = 1.0
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Yu Gothic")

    # header
    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run("SNEHASISH ROY")
    r.bold = True
    r.font.size = Pt(17)
    r.font.color.rgb = NAVY

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run("+91 95478 66427  \u00b7  snehasishroy95@gmail.com  \u00b7  Kolkata, India")
    r.font.size = Pt(8.4)
    r.font.color.rgb = LIGHT
    _border(p, "1F3864", 8)

    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run("Live Store, Inventory and Purchasing Vacancies")
    r.bold = True
    r.font.size = Pt(14)
    r.font.color.rgb = NAVY

    p = d.add_paragraph()
    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(7)
    r = p.add_run("Forty-six live roles in nine markets  \u00b7  ranked by the chance of being "
                  "selected, not by how well they fit  \u00b7  every link re-checked on " + CHECKED)
    r.font.size = Pt(8.5)
    r.italic = True
    r.font.color.rgb = GREY

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(7)
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.add_run(
        "Most job lists are sorted by how much the reader likes the job. This one is sorted by the "
        "chance of actually getting it: English-language work, an employer who can sponsor this "
        "occupation at this level, a level match, material you already handle, and a market that "
        "hires from India without a lottery or a points test. One point for each, out of five. The "
        "United Arab Emirates takes five of the first six places for exactly that reason - the work "
        "is familiar and the door is open. Forty-six live vacancies across the UAE, New Zealand, "
        "Australia, Malta, Italy, Luxembourg, Japan, Germany and the United States. Closed adverts, "
        "adverts you are not eligible for, and adverts that need a language you do not speak are "
        "listed at the end with the reason, so that no time is wasted on them. The last pages score "
        "the countries themselves on the things that decide whether a move is worth making."
    ).font.size = Pt(9.2)

    def heading(text, before=9, new_page=False, size=9.4):
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.keep_with_next = True
        if new_page:
            p.paragraph_format.page_break_before = True
        r = p.add_run(text.upper())
        r.bold = True
        r.font.size = Pt(size)
        r.font.color.rgb = NAVY
        _border(p)

    def body(text, size=8.8, space_after=3, italic=False, color=None, indent=0.0):
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(space_after)
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if indent:
            p.paragraph_format.left_indent = Inches(indent)
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.italic = italic
        if color is not None:
            r.font.color.rgb = color
        return p

    def bullet(head, text, size=8.6, after=2.0):
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.keep_together = True
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run("\u2022  ")
        r.font.size = Pt(size)
        r.font.color.rgb = ACCENT
        r = p.add_run(head + " ")
        r.bold = True
        r.font.size = Pt(size)
        r.font.color.rgb = NAVY
        r = p.add_run(text)
        r.font.size = Pt(size)
        return p

    # ---------------------------------------------------------------- tiers
    TIER = {
        5.0: ("Tier 1 \u2014 5 of 5 \u2014 apply first",
              "All five tests pass: English-language work, an employer who can sponsor this "
              "occupation at your level, a level match, material you already handle, and a market "
              "that hires from India as normal practice. Send these six first, in this order."),
        4.5: ("Tier 2 \u2014 4.5 of 5 \u2014 strong, one soft spot",
              "One test is only half met - a fixed-term contract, an over-qualification risk, or an "
              "employer who hires locally first and sponsors only when nobody local applies. Still "
              "worth a tailored application this month."),
        4.0: ("Tier 3 \u2014 4 of 5 \u2014 worth a tailored application",
              "The work fits and the employer can hire you, but something has to be argued: a "
              "labour-market test, a language the advert does not demand but the office uses, or a "
              "permit quota. This is the largest tier, and the one where a cover letter changes the "
              "outcome."),
        3.5: ("Tier 4 \u2014 3.5 of 5 \u2014 send it, expect a long shot",
              "Two tests are partial: the employer has never sponsored anyone, the role sits a step "
              "below your scope, or the sector knowledge is missing. Cheap to apply. Do not build a "
              "plan on one of these."),
        3.0: ("Tier 5 \u2014 3 of 5 \u2014 real jobs, blocked door",
              "The work here is the best on the sheet and the access is the worst. The four US steel "
              "buyers score 3 only because the United States scores zero on visa; the ArcelorMittal "
              "refractory role scores 3 because it is two levels up. Know them. Do not lead with "
              "them."),
        2.5: ("Tier 6 \u2014 2.5 of 5 \u2014 know them, do not lead with them",
              "Two levels above you, or a shipboard contract with no settled base. Listed so that "
              "the names are familiar when they reappear."),
    }

    rank_no = 0

    def table_for(rows):
        nonlocal rank_no
        t = d.add_table(rows=1, cols=3)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        widths = (Inches(2.45), Inches(2.65), Inches(1.85))
        cell_borders(t)

        hdr = t.rows[0].cells
        for i, label in enumerate(("Role, employer, place", "Why it fits", "Link and gate")):
            hdr[i].width = widths[i]
            shade(hdr[i], "EDF0F7")
            p = hdr[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(label.upper())
            r.bold = True
            r.font.size = Pt(7.8)
            r.font.color.rgb = NAVY
        keep_row(t.rows[0])
        repeat_header(t)
        for cell in t.rows[0].cells:
            for hp in cell.paragraphs:
                hp.paragraph_format.keep_with_next = True

        for role, emp, place, why, status, url, label, score in rows:
            rank_no += 1
            row = t.add_row()
            keep_row(row)
            c = row.cells
            for i in range(3):
                c[i].width = widths[i]
                c[i].paragraphs[0].paragraph_format.space_after = Pt(0)

            p = c[0].paragraphs[0]
            r = p.add_run("%d.  " % rank_no)
            r.bold = True
            r.font.size = Pt(8.6)
            r.font.color.rgb = ACCENT
            r = p.add_run(role)
            r.bold = True
            r.font.size = Pt(8.8)
            r.font.color.rgb = NAVY
            p2 = c[0].add_paragraph()
            p2.paragraph_format.space_after = Pt(0)
            r = p2.add_run(emp)
            r.font.size = Pt(8.4)
            p3 = c[0].add_paragraph()
            p3.paragraph_format.space_after = Pt(1)
            r = p3.add_run(place)
            r.font.size = Pt(8.1)
            r.italic = True
            r.font.color.rgb = LIGHT
            r = p3.add_run("  \u00b7  %g/5" % score)
            r.font.size = Pt(8.1)
            r.bold = True
            r.font.color.rgb = ACCENT

            p = c[1].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(why)
            r.font.size = Pt(8.4)

            p = c[2].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            add_hyperlink(p, url, label, size=8.1, bold=True)
            p2 = c[2].add_paragraph()
            p2.paragraph_format.space_after = Pt(0)
            r = p2.add_run(status)
            r.font.size = Pt(7.8)
            r.font.color.rgb = GREY

        rows = list(t.rows)
        if len(rows) > 2:
            for row in (rows[1], rows[-2]):
                for cell in row.cells:
                    for p in cell.paragraphs:
                        p.paragraph_format.keep_with_next = True
        return t

    def tier_block(score):
        label, note = TIER[score]
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.keep_with_next = True
        r = p.add_run(label.upper())
        r.bold = True
        r.font.size = Pt(9.8)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        pPr = p._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "1F3864")
        pPr.append(shd)
        q = body(note, size=8.5, space_after=4)
        q.paragraph_format.keep_with_next = True

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run("Read a row as: number and title, employer, place, score  \u00b7  why it fits  "
                  "\u00b7  the link, and under it the gate - the one fact that decides whether an "
                  "application can succeed. A score is a judgement, not a measurement: the "
                  "Cleveland-Cliffs buyer job in Toledo would suit you better than anything in "
                  "Tier 1, and still scores 3, because the work is right and the visa is shut.")
    r.font.size = Pt(8.4)
    r.italic = True
    r.font.color.rgb = LIGHT

    for score, rows in groupby(ROLES, key=lambda r: r[7]):
        tier_block(score)
        table_for(list(rows))

    # ---------------------------------------------------------------- markets
    heading("What each market actually requires", before=13, size=11)
    markets = [
        ("United Arab Emirates \u2014 nine live roles, the highest hit rate on this sheet.",
         "English is enough, the employer sponsors the visa, and there is no points test or "
         "lottery. Two honest caveats: many Dubai employers prefer candidates already in the "
         "country, so state your notice period and visa position in the first line; and there is "
         "no permanent residence, so treat the UAE as a well-paid chapter rather than a settlement "
         "plan."),
        ("New Zealand \u2014 the AEWV works off a job offer.",
         "New Zealand Steel is the closest matching job on the entire sheet and closes on 17 "
         "November; the other eight are genuine but thinner. Pay is below Australia's and the "
         "6.4% unemployment figure is not the problem - the problem is that a small employer must "
         "be willing to become accredited and wait out the process."),
        ("Australia \u2014 one advert names sponsorship; the rest do not.",
         "The Darwin storeperson role carries an NT DAMA nomination. Everything else needs a 482 "
         "with the occupation on the skilled list and an employer willing to nominate - for "
         "'procurement specialist' that is possible, for 'storeperson' it generally is not. Apply "
         "to the DAMA role first and treat the other two as speculative."),
        ("Malta \u2014 English-speaking, EU, and the most underrated route here.",
         "English is an official language, so there is no language gate at all. The employer "
         "applies for a Single Permit after a labour-market test, which means the odds depend on "
         "one employer's willingness rather than on a points score. Wages are low against housing "
         "cost - a EUR 45-53k procurement manager salary is a real ceiling, not a starting point. "
         "The aviation cluster at Luqa (Lufthansa Technik, VistaJet, easyJet, JMC) is the strongest "
         "technical-stores market on the island, and it is the one place where your stores "
         "discipline competes directly with aviation specialists."),
        ("Italy \u2014 Italian decides most of it.",
         "Four of the seven Italian buying roles I checked were advertised in Italian and are in "
         "the closed list: Nidec, EBARA, Haiki+ and Contship. English-run multinationals are the "
         "only realistic entry - ContourGlobal in Milan, AGCO in Breganze, Tenova in Castellanza - "
         "and even there Italian decides who gets the customer-facing half of the job. Permit "
         "route: EU Blue Card, or the Decreto Flussi quota, which opens once a year and fills "
         "fast. Tenova and Danieli also connect your steel-spares specialism to the metals-plant "
         "OEM world, which is worth a speculative letter even without a vacancy."),
        ("Luxembourg \u2014 ArcelorMittal is the market.",
         "Seventy-three requisitions were open in Luxembourg on 1 November, twelve in buying, "
         "supply, stores or logistics; six are on this sheet. Be clear-eyed: most are "
         "category-management jobs expecting years of strategic sourcing and tendering, and the "
         "labour-market test means the employer must show no EU candidate first. Application "
         "order: 42788, then 40147; the four Lead Buyer roles are one attempt each, not a "
         "campaign. French or German still decides most stores work."),
        ("Japan \u2014 the Konoike route is the real one.",
         "FSNL is part of Konoike Transport. An internal group transfer avoids the points test, "
         "the language school and the recruitment agency, and it is the highest-probability route "
         "into Japan that exists for you. Ask FSNL HR in writing for current Konoike group "
         "vacancies in Japan and Germany before applying cold anywhere; the Daijob role above is "
         "the only current English-language match with no Japanese requirement stated."),
        ("Germany \u2014 one English-first role, and an open door without an employer.",
         "The plant-level buying jobs are advertised in German; two of the three I checked this "
         "week said so explicitly and are in the closed list. Gauder is genuinely English-first, "
         "at the cost of being consumer-goods sourcing rather than steel. But Germany is the one "
         "country where you can move before you have a job: the Opportunity Card (Chancenkarte) "
         "with a recognised degree, an MBA and eight years of experience lets you job-hunt from "
         "inside the country, which changes how employers read the application. Start A1 now; B1 "
         "is what turns a first job into a career there."),
        ("Canada and Singapore \u2014 no apply-now lead, for opposite reasons.",
         "Canada's live storekeeping and purchasing-clerk adverts carry the standard Job Bank "
         "box: citizens, permanent residents, or temporary residents with a valid permit only. "
         "Sending a CV from Kolkata would be ignored. The route is Express Entry first - your MBA "
         "and eight years of skilled experience count - or an employer who will do an LMIA, and "
         "both take months, so start the paperwork before job-hunting. Singapore is a salary "
         "problem: the Employment Pass minimum is S$5,600 a month and store or inventory roles pay "
         "S$3,000-4,300, so no employer can obtain a pass at that level."),
    ]
    for i, (name, text) in enumerate(markets):
        mp = bullet(name, text, size=8.5, after=2.4)
        if i == 0:
            mp.paragraph_format.keep_with_next = True

    # ---------------------------------------------------------------- US
    heading("The United States \u2014 why the four best jobs score 3", before=11)
    body(
        "The four US steel buyers fit you better than almost anything else here, and not one is "
        "worth a cold application from Kolkata. Three gates are shut at the same time, and any one "
        "of them is enough on its own.", size=8.6, space_after=3)
    bullet("H-1B \u2014 the lottery has already run.",
           "Registrations for the year starting October 2027 open in March 2027. Selection is now "
           "weighted by offered wage: the modelled odds are roughly 15% at entry-level pay and 31% "
           "one level up. A buyer's salary in Toledo or Gary sits in the bottom band, so the honest "
           "figure is the lower one.", size=8.5)
    bullet("Green card \u2014 a thirteen-year queue.",
           "The November 2026 Visa Bulletin sets EB-2 India at 1 November 2013 and EB-3 India at "
           "22 January 2014. A PERM filed today joins a queue roughly thirteen years long, so "
           "'we will sponsor a green card' is not something a move can be planned on.", size=8.5)
    bullet("Cost \u2014 unresolved in court.",
           "The $100,000 fee announced for new H-1B petitions in September 2025 is currently "
           "blocked, with appeals running into 2027. Employers cannot budget for a fee that may or "
           "may not apply, and many have stopped filing at this level altogether.", size=8.5,
           after=4)
    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run("The one route that works: L-1B. ")
    r.bold = True
    r.font.size = Pt(8.7)
    r.font.color.rgb = NAVY
    r = p.add_run(
        "An L-1B intracompany transfer needs twelve months of employment with the group's Indian "
        "entity in the previous three years, then a US entity willing to petition. Danieli is the "
        "clearest case: Danieli India Ltd has an office at Technopolis, Salt Lake, Kolkata, and "
        "Danieli Corporation in Cranberry Township is advertising the Technical Buyer above. "
        "Konoike also owns four US companies in the Los Angeles and Long Beach port area, but an "
        "L-1 needs Konoike-group payroll - and you are on a site contractor's payroll at an FSNL "
        "site. That door stays shut until you are an FSNL employee, which is worth one question "
        "to HR.")
    r.font.size = Pt(8.7)
    body("So the sequence, if the US is the goal: join the Indian arm of a metals OEM in Kolkata "
         "(Danieli India, Primetals, SMS group, Tenova), do twelve months, then ask for the "
         "transfer. Applying cold to a Pennsylvania buyer job will not produce a visa, however "
         "well the CV matches.", size=8.6, space_after=3)

    # ---------------------------------------------------------------- closed
    heading("Closed or unsuitable \u2014 do not apply", before=12)
    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run("Each was checked and removed for the reason shown.")
    r.font.size = Pt(8.4)
    r.italic = True
    r.font.color.rgb = LIGHT
    for role, why in DEAD:
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(1.2)
        p.paragraph_format.keep_together = True
        r = p.add_run("\u2013  ")
        r.font.size = Pt(8.4)
        r.font.color.rgb = LIGHT
        r = p.add_run(role + " \u2014 ")
        r.font.size = Pt(8.4)
        r = p.add_run(why)
        r.font.size = Pt(8.4)
        r.font.color.rgb = LIGHT

    # ------------------------------------------------ country ranking
    heading("Which country actually suits you \u2014 scored", before=12, size=11)
    intro = body(
        "Ten things you asked me to weigh, plus one that decides whether any of the rest is "
        "reachable: can a stores and purchasing professional actually get a work permit there? "
        "Scores run 1-5, 5 is best. Quality of life is out of 50, access is out of 10, total out "
        "of 60. These are my scores from the published figures set out after this table, not an "
        "official index; where a country is not covered by an index I say so rather than invent a "
        "number.",
        size=8.5, space_after=4)
    intro.paragraph_format.keep_with_next = True

    widths = [Inches(1.0), Inches(0.38), Inches(0.38), Inches(0.38), Inches(0.40),
              Inches(0.48), Inches(0.35), Inches(0.38), Inches(0.36), Inches(0.36),
              Inches(0.36), Inches(0.45), Inches(0.40), Inches(0.48)]
    heads = ["Country", "Geo", "Econ", "Safe", "Educ", "Comm", "Viol", "AQI", "Tax", "Med",
             "Old", "QoL /50", "You /10", "Total /60"]
    t = d.add_table(rows=1, cols=len(heads))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    cell_borders(t)
    hdr = t.rows[0].cells
    for i, label in enumerate(heads):
        hdr[i].width = widths[i]
        shade(hdr[i], "1F3864")
        p = hdr[i].paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i else WD_ALIGN_PARAGRAPH.LEFT
        r = p.add_run(label)
        r.bold = True
        r.font.size = Pt(6.6)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    keep_row(t.rows[0])
    repeat_header(t)
    set_cell_margins(t, 0.05, 0.05)

    for row_i, (name, geo, econ, safe, edu, comm, viol, air, tax, med, old,
                qol, access, total) in enumerate(RANK):
        row = t.add_row()
        keep_row(row)
        c = row.cells
        vals = ["%d. %s" % (row_i + 1, name), geo, econ, safe, edu, comm, viol, air, tax, med,
                old, qol, access, total]
        for i, v in enumerate(vals):
            c[i].width = widths[i]
            p = c[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i else WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(str(v))
            r.font.size = Pt(7.6 if i == 0 else 7.4)
            if i == 0:
                r.bold = True
                r.font.color.rgb = NAVY
            if i >= 11:
                r.bold = True
            if i == 13:
                r.font.color.rgb = ACCENT
        shade(row.cells[13], "EDF0F7")

    keep_table_together(t)

    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(
        "Geo = geopolitical risk (Global Peace Index 2026). Econ = GDP per head plus "
        "unemployment. Safe = perceived public safety (Numbeo 2026). Educ = PISA 2022 maths. "
        "Comm = how easily an Indian family settles: existing Indian community, English in daily "
        "life, schools and places of worship. Viol = homicide rate. AQI = 2025 PM2.5. Tax = tax "
        "wedge on an average single wage. Med = health-care index. Old = pension system grade. "
        "You = my judgement of your realistic access: live roles at your level, visa route, "
        "language. Luxembourg is not in the Global Peace Index (too small to be scored); its 5 is "
        "a judgement from EU/NATO membership and a homicide rate of 1.53, not a GPI score.")
    r.font.size = Pt(7.2)
    r.font.color.rgb = LIGHT
    r.italic = True

    gap = body(
        "Italy and Malta are deliberately not scored in this table. I could not verify the same "
        "ten indices for them to the standard used above - the peace-index and air-quality figures "
        "would have been guesses - and a gap is more useful than an invented number. What can be "
        "said without guessing: Malta is strong on access (English is an official language and the "
        "permit is employer-led) and weak on earnings (EUR 45-53k for a procurement manager against "
        "Maltese housing costs); Italy is the weakest of the nine on access, because Italian is "
        "required for most plant buying roles and the Decreto Flussi quota is small and annual. "
        "Both are ranked fully on the job pages instead - Malta's nine roles sit in Tiers 3, 4 and "
        "6, Italy's three in Tiers 3 and 4.",
        size=8.2, space_after=5)
    gap.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run("The short version")
    r.bold = True
    r.font.size = Pt(9.6)
    r.font.color.rgb = NAVY

    bullets = [
        ("Singapore \u2014 best numbers, closed door.",
         "44/50 on quality of life, the highest here: top-three safety score, best schools, strong "
         "finances, top pension grade. Access 2/10. The Employment Pass threshold of S$5,600 is "
         "roughly double what a store or inventory role pays. Do not spend money on it."),
        ("Japan \u2014 44/60, the best realistic package.",
         "Tenth on the peace index with near-zero homicide (0.23 per 100,000), the best health "
         "care on this list (80.1) and strong schools. Weak pension (C), high language barrier, "
         "and the culture will take real adjustment. The Konoike transfer is the door."),
        ("Australia \u2014 43.5/60.",
         "Cleanest air of the eight (4.4), good schools, decent tax, strong pension. The problem "
         "is the visa: storeperson is not a sponsored skilled occupation, so it needs an employer "
         "DAMA/482 or a different occupation code. The Darwin DAMA role is the live test of that."),
        ("UAE \u2014 42/60 and the fastest yes.",
         "Best safety index (86.0), zero income tax, English, employer visa, nine live roles at "
         "your level. But worst air by far (36.4, seven times the WHO guideline), no PR, weak "
         "pension, and 73rd on the peace index because of regional risk. Good chapter, poor "
         "forever-home."),
        ("New Zealand \u2014 39/60.",
         "Second on the peace index, clean air, and the AEWV route works off a job "
         "offer. But its perceived safety score is the lowest of the eight, GDP per head is the "
         "second-lowest, and pay is thin. Best used as the fast-entry option, not the "
         "highest-ceiling one."),
        ("Luxembourg \u2014 39/60.",
         "Richest country on the list, strong health care, low homicide, top-ten happiness. But a "
         "40.2% tax wedge, an EU labour-market test, French or German for most stores work, and "
         "ArcelorMittal's buyer roles sit above your current level. A stretch, not a plan."),
        ("Canada / Germany \u2014 36/60.",
         "Both have real industrial demand for buyers, and both fail on something concrete. Canada "
         "has 6.4% unemployment, the highest homicide rate here and adverts that exclude anyone "
         "without work authorisation. Germany has the second-highest tax wedge in the OECD "
         "(49.3%, against an OECD average of 35.1) and "
         "needs German for the plant-level roles you would target."),
    ]
    for head, text in bullets:
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(2.2)
        r = p.add_run("\u2022  ")
        r.font.size = Pt(8.0)
        r.font.color.rgb = ACCENT
        r = p.add_run(head + " ")
        r.bold = True
        r.font.size = Pt(8.0)
        r.font.color.rgb = NAVY
        r = p.add_run(text)
        r.font.size = Pt(8.0)

    # ------------------------------------------------ evidence
    heading("The figures behind the scores", before=12, size=11)
    ev_intro = body(
        "Everything in this table is a published figure, collected on " + CHECKED + ". The two "
        "gaps are marked rather than filled with a guess.", size=8.5, space_after=4)
    ev_intro.paragraph_format.keep_with_next = True

    ew = [Inches(2.35)] + [Inches(0.57)] * 8
    et = d.add_table(rows=1, cols=9)
    et.alignment = WD_TABLE_ALIGNMENT.CENTER
    et.autofit = False
    cell_borders(et)
    hdr = et.rows[0].cells
    for i, label in enumerate(["Metric"] + ["SG", "JP", "AU", "AE", "NZ", "LU", "CA", "DE"]):
        hdr[i].width = ew[i]
        shade(hdr[i], "EDF0F7")
        p = hdr[i].paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i else WD_ALIGN_PARAGRAPH.LEFT
        r = p.add_run(label)
        r.bold = True
        r.font.size = Pt(7.2)
        r.font.color.rgb = NAVY
    keep_row(et.rows[0])
    repeat_header(et)
    set_cell_margins(et, 0.05, 0.05)

    for metric, vals in EVIDENCE:
        row = et.add_row()
        keep_row(row)
        c = row.cells
        for i, v in enumerate([metric] + vals):
            c[i].width = ew[i]
            p = c[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if i == 0 else WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(str(v))
            r.font.size = Pt(7.2)
            if i == 0:
                r.font.color.rgb = GREY

    keep_table_together(et)

    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(
        "* Singapore has no OECD tax wedge: income tax on an average wage is low, but CPF is a "
        "compulsory saving, not a tax, so the two are not comparable. The UAE levies no personal "
        "income tax.  ** Luxembourg is not one of the 52 systems in the Mercer index. The OECD's "
        "2025 survey finds high replacement rates but says the system needs reform to stay "
        "financed, so its 4 is a judgement, not a grade. Mercer bands: A 80+, B+ 75-80, B 65-75, "
        "C+ 60-65, C 50-60. Homicide years: Singapore, Japan, Australia, Canada and Germany 2023; "
        "New Zealand, Luxembourg and the UAE 2022.")
    r.font.size = Pt(7.0)
    r.font.color.rgb = LIGHT
    r.italic = True

    body("Sources", size=9.0, space_after=2)
    sources = [
        ("Global Peace Index 2026", "Institute for Economics and Peace; 163 countries, 2026 edition."),
        ("World Bank World Development Indicators", "GDP per head at PPP and unemployment, 2024; "
         "homicide rate, latest available year (2022 or 2023)."),
        ("Numbeo", "Safety index, health-care index and cost-of-living index, 2026 mid-year."),
        ("IQAir World Air Quality Report 2025", "Annual average PM2.5 by country, published March 2026."),
        ("OECD Taxing Wages 2026", "Tax wedge for a single worker at the average wage, 2025 data."),
        ("OECD PISA 2022", "Mathematics mean score for 15-year-olds."),
        ("Mercer CFA Institute Global Pension Index 2025", "Overall grade, 52 systems."),
        ("World Happiness Report 2026", "Context only, not scored: Luxembourg 9th, New Zealand "
         "11th, Australia 15th, Germany 17th, Canada 25th, UAE 21st."),
    ]
    for name, note in sources:
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(1.4)
        p.paragraph_format.keep_together = True
        r = p.add_run("\u2013  ")
        r.font.size = Pt(7.6)
        r.font.color.rgb = LIGHT
        r = p.add_run(name + ": ")
        r.bold = True
        r.font.size = Pt(7.6)
        r = p.add_run(note)
        r.font.size = Pt(7.6)

    # ------------------------------------------------ boards
    heading("Boards to re-check every week", before=10)
    for name, note, url in PORTALS:
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(0.5)
        p.paragraph_format.keep_with_next = True
        r = p.add_run(name)
        r.bold = True
        r.font.size = Pt(8.7)
        p2 = d.add_paragraph()
        p2.paragraph_format.space_after = Pt(3.5)
        r = p2.add_run(note + "  ")
        r.font.size = Pt(8.3)
        r.font.color.rgb = GREY
        add_hyperlink(p2, url, url.split("//")[-1].split("/")[0].replace("www.", ""),
                      size=8.3)

    heading("What to send where")
    notes = [
        ("New Zealand and Australia roles", "04_CV_Australia_NZ.pdf (or the .docx if a portal asks "
         "for an editable file). No cover letter unless the ad asks for one."),
        ("Luxembourg roles", "02_CV_Luxembourg_EU.pdf with 05_Cover_Letter_Luxembourg.pdf."),
        ("Gulf roles", "01_CV_Master_International.pdf. English only; no cover letter unless asked."),
        ("United States roles", "01_CV_Master_International.pdf, and put the visa position in the "
         "first line - you would need H-1B or L-1B sponsorship. Never imply you can work without it; "
         "a US recruiter checks that before reading anything else."),
        ("Germany roles", "01_CV_Master_International.pdf, plus the Opportunity Card as the route "
         "in. A photo is conventional but optional."),
        ("Japan roles and the Konoike enquiry", "03_CV_Japan_Konoike.pdf, sent to FSNL HR first, "
         "then to the Konoike group company if HR confirms an opening."),
        ("Malta roles", "01_CV_Master_International.pdf. English only. State plainly that you would "
         "need a Single Permit and that you are ready to start the moment the labour-market test is "
         "cleared - the employer has to apply, so make the decision easy."),
        ("Italy roles", "01_CV_Master_International.pdf, plus one line on language: A1 Italian "
         "started, English working level. Do not claim Italian you do not have - the interview will "
         "be in it."),
        ("Canada or anywhere else", "01_CV_Master_International.pdf, plus the country's own "
         "immigration route before any application."),
    ]
    for role, note in notes:
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(1.4)
        p.paragraph_format.keep_together = True
        r = p.add_run("\u2013  ")
        r.font.size = Pt(8.6)
        r.font.color.rgb = LIGHT
        r = p.add_run(role + ": ")
        r.bold = True
        r.font.size = Pt(8.6)
        r = p.add_run(note)
        r.font.size = Pt(8.6)

    heading("If you only do three things this week")
    three = [
        ("NAFFCO's consumables buyer, Dubai - rank 1 on this sheet.", "Anchors, fasteners, "
         "abrasives, welding consumables, workshop tools, Oracle ERP - the advert names the same "
         "material families you handle daily, at a level you already hold. Apply with "
         "01_CV_Master_International.pdf, and apply to TECNIMONT's project buyer the same day - it "
         "is rank 2 for the same reason."),
        ("New Zealand Steel, by 17 November.", "The single closest match on the sheet: purchasing "
         "coordination inside a steel plant, closing in a fortnight. Apply with "
         "04_CV_Australia_NZ.pdf. If it works, it is the one role here that leads to residence."),
        ("The Konoike letter to FSNL HR.", "Ask, in writing, which Konoike group companies in "
         "Japan or Germany have current openings for stores or purchasing staff - and whether there "
         "is a route onto FSNL's own payroll. This costs nothing and is the only route that bypasses "
         "the visa lottery."),
    ]
    for head, text in three:
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.16)
        p.paragraph_format.first_line_indent = Inches(-0.16)
        p.paragraph_format.space_after = Pt(1.8)
        p.paragraph_format.keep_together = True
        r = p.add_run("\u2022  ")
        r.font.size = Pt(8.6)
        r.font.color.rgb = ACCENT
        r = p.add_run(head + " ")
        r.bold = True
        r.font.size = Pt(8.6)
        r = p.add_run(text)
        r.font.size = Pt(8.6)

    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(3)
    r = p.add_run("All adverts and figures were checked on " + CHECKED +
                  "; re-check the advert before applying.")
    r.font.size = Pt(7.4)
    r.italic = True
    r.font.color.rgb = LIGHT

    d.save(path)


if __name__ == "__main__":
    out = os.path.join(OUT, "06_Live_Job_Leads.docx")
    build(out)
    print("written", out)
