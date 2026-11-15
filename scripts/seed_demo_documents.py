"""Create fictional demo documents (Arabic and English) and upload them to the Document Center.

    python scripts/seed_demo_documents.py --username yazeed          (asks for the password)
    AIHQ_PASSWORD=... python scripts/seed_demo_documents.py --username yazeed

Every document is invented sample data for an aviation maintenance (MRO) and supply-chain business.
The parties match the fictional customers, vendors and projects of the Odoo demo adapter so the agents
can cross-check documents against ERP records. No real company name, person or logo is used; the
operating company is always called "the Company" / "الشركة".

Files are written to ai-hq/demo-data/documents/ and uploaded through the normal API, so they go through
the same type check, extraction, classification and embedding as any user upload. Re-running is safe:
documents already in the Document Center are reported and skipped.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo-data" / "documents"
BANNER_AR = "وثيقة تجريبية وهمية لأغراض العرض فقط — FICTIONAL DEMO DOCUMENT"
BANNER_EN = "FICTIONAL DEMO DOCUMENT, FOR DEMONSTRATION ONLY — وثيقة تجريبية وهمية"

DOCS: dict[str, str] = {}

DOCS["MRO-Service-Agreement-Najd-Aviation.docx"] = f"""{BANNER_AR}
اتفاقية خدمات الصيانة والإصلاح والعَمرة (MRO)
رقم الاتفاقية: MRO-2026-007
أبرمت هذه الاتفاقية في مدينة الرياض بتاريخ 2025-12-15 بين:
الطرف الأول: الشركة (مزوّد الخدمة).
الطرف الثاني: شركة نجد لخدمات الطيران (Najd Aviation Services)، ويشار إليها بـ"العميل".

البند 1: نطاق الخدمات
يلتزم مزوّد الخدمة بتقديم خدمات صيانة المكونات الدوارة ومعدات الهبوط وإصلاح وحدات إلكترونيات الطيران لأسطول العميل، وفق دليل صيانة الشركة المصنّعة ومتطلبات الهيئة العامة للطيران المدني.

البند 2: مدة الاتفاقية
تسري الاتفاقية من 2026-01-01 حتى 2027-12-31، وتتجدد تلقائياً لمدة سنة واحدة ما لم يُخطر أحد الطرفين الآخر كتابياً بعدم الرغبة في التجديد قبل 90 يوماً من تاريخ الانتهاء.

البند 3: القيمة والدفع
القيمة السنوية التقديرية للاتفاقية 4,800,000 ريال سعودي غير شاملة ضريبة القيمة المضافة.
يصدر مزوّد الخدمة فاتورة شهرية بالأعمال المنجزة، ويلتزم العميل بالسداد خلال 30 يوماً من تاريخ الفاتورة.
في حال التأخر عن السداد تُحتسب غرامة تأخير بنسبة 1.5% شهرياً من المبلغ المتأخر، ويحق لمزوّد الخدمة إيقاف استلام أوامر عمل جديدة إذا تجاوز التأخير 60 يوماً بعد إشعار كتابي مدته 10 أيام.

البند 4: مستوى الخدمة
مدة إنجاز إصلاح المكونات لا تتجاوز 10 أيام عمل من تاريخ الاستلام، و3 أيام عمل لأوامر العمل الحرجة (AOG).
إذا تجاوز مزوّد الخدمة مدة الإنجاز يُخصم 2% من قيمة أمر العمل عن كل يوم تأخير، بحد أقصى 10% من قيمته.

البند 5: الضمان
يضمن مزوّد الخدمة الأعمال المنفذة لمدة 12 شهراً أو 1,000 ساعة طيران أيهما أسبق.

البند 6: حدود المسؤولية
لا تتجاوز المسؤولية الإجمالية لمزوّد الخدمة عن أي مطالبة قيمة الأعمال المدفوعة خلال الاثني عشر شهراً السابقة للمطالبة، ولا يسأل أي طرف عن الأضرار غير المباشرة أو فوات الربح.

البند 7: السرية
يلتزم الطرفان بسرية المعلومات الفنية والتجارية طوال مدة الاتفاقية ولمدة خمس سنوات بعد انتهائها.

البند 8: الإنهاء
يجوز لأي طرف إنهاء الاتفاقية بإشعار كتابي مدته 90 يوماً. ويجوز الإنهاء الفوري عند الإخلال الجوهري الذي لا يُعالج خلال 30 يوماً من الإشعار.

البند 9: القانون الواجب التطبيق وتسوية النزاعات
تخضع الاتفاقية لأنظمة المملكة العربية السعودية، ويُحال أي نزاع إلى التحكيم لدى المركز السعودي للتحكيم التجاري في الرياض.

التوقيع: عن الطرف الأول ـــــــ    عن الطرف الثاني ـــــــ
"""

DOCS["Supply-Agreement-Orion-Components.docx"] = f"""{BANNER_EN}
SPARE PARTS SUPPLY AGREEMENT
Agreement no. SUP-2026-014
Dated 2026-02-01, between the Company (the "Buyer") and Orion Components Ltd (the "Supplier").

1. Scope
The Supplier shall supply rotable and consumable aircraft spare parts listed in Schedule A, each delivered with an EASA Form 1 or FAA 8130-3 release certificate.

2. Term
This Agreement runs from 2026-02-01 to 2028-01-31 and may be extended by written agreement.

3. Ordering and delivery
Parts are ordered by purchase order. Standard lead time is 21 calendar days from purchase order date, delivered DAP to the Buyer's warehouse in Dammam.
AOG (aircraft on ground) orders shall ship within 24 hours.

4. Late delivery
For each day of delay beyond the agreed delivery date the Supplier shall pay liquidated damages of 0.5% of the value of the late items, capped at 10% of the purchase order value.
If a delay exceeds 30 days the Buyer may cancel the affected purchase order without liability.

5. Prices and payment
Prices in Schedule A are fixed until 2026-12-31 and may then be revised once per year by no more than 4%.
Invoices are payable within 45 days of receipt of a correct invoice.

6. Quality and warranty
Parts carry a warranty of 12 months from installation or 24 months from delivery, whichever comes first.
Counterfeit or unapproved parts are a material breach.

7. Liability
Each party's aggregate liability is limited to the total value of purchase orders issued in the preceding 12 months, except for fraud, counterfeit parts or wilful misconduct.

8. Termination
Either party may terminate for convenience on 60 days' written notice. Either party may terminate immediately for a material breach not cured within 20 days of notice.

9. Governing law
This Agreement is governed by the laws of the Kingdom of Saudi Arabia. Disputes go to the competent courts of Riyadh.
"""

DOCS["Travel-and-Expense-Policy-AR.txt"] = f"""{BANNER_AR}
سياسة السفر والمصاريف
رقم السياسة: HR-POL-04    الإصدار: 3    تاريخ السريان: 2026-03-01
الجهة المالكة: إدارة الموارد البشرية بالتنسيق مع الإدارة المالية

1. الغرض
تنظم هذه السياسة سفر الموظفين في مهام العمل وآلية المطالبة بالمصاريف واعتمادها.

2. اعتماد السفر
يجب اعتماد طلب السفر من المدير المباشر قبل 5 أيام عمل على الأقل، ومن مدير الإدارة إذا تجاوزت التكلفة التقديرية 10,000 ريال.

3. البدلات اليومية
- الرياض وجدة والدمام والخبر: 450 ريالاً يومياً.
- تبوك وأبها وبقية المدن: 350 ريالاً يومياً.
- السكن: حد أعلى 700 ريال لليلة في المدن الرئيسية و500 ريال في بقية المدن.

4. الوقود والتنقل
يُعوَّض استخدام السيارة الخاصة لزيارات مواقع العمل بمبلغ 0.75 ريال لكل كيلومتر وفق سجل المسافات.

5. التدريب
مصاريف الدورات التدريبية تحتاج موافقة مسبقة من الموارد البشرية، ويلتزم الموظف بالبقاء في الخدمة 12 شهراً بعد أي دورة تتجاوز تكلفتها 15,000 ريال.

6. تقديم المطالبات
تُقدَّم المطالبة خلال 30 يوماً من تاريخ الصرف مع الفواتير الأصلية. المطالبات المقدمة بعد 60 يوماً تُرفض إلا باستثناء من الإدارة المالية.

7. صلاحيات الاعتماد
- حتى 5,000 ريال: المدير المباشر.
- من 5,001 إلى 20,000 ريال: مدير الإدارة.
- أكثر من 20,000 ريال: المدير المالي.
"""

DOCS["Leave-and-Attendance-Policy-EN.txt"] = f"""{BANNER_EN}
LEAVE AND ATTENDANCE POLICY
Policy no. HR-POL-02, version 5, effective 2026-01-01. Owner: Human Resources.

1. Working hours
Standard working hours are 8 hours a day, 5 days a week. Hangar and warehouse shift staff follow the published shift roster.

2. Annual leave
Employees receive 21 days of paid annual leave per year, rising to 30 days after 5 years of continuous service.
Leave requests must be submitted at least 14 days in advance through the HR system.
Up to 10 unused days may be carried into the next year; carried days expire on 31 March.

3. Sick leave
Sick leave requires a medical certificate for any absence longer than one day.

4. Contractors
Contractors are not covered by this policy; their attendance terms are set in their individual contracts.

5. Licensed technicians
Aircraft maintenance technicians must keep their licence and type ratings current. Time spent on mandatory recurrent training counts as working time.
"""

DOCS["Payment-Notice-Najd-Aviation-AR.txt"] = f"""{BANNER_AR}
إشعار مطالبة بالسداد وتأخر في الدفع
المرجع: LEG-N-2026-031    التاريخ: 2026-10-20
إلى: شركة نجد لخدمات الطيران (Najd Aviation Services) — إدارة الحسابات الدائنة

استناداً إلى اتفاقية خدمات الصيانة رقم MRO-2026-007 (البند 3)، نود إشعاركم بأن الفاتورة رقم INV/2026/0014 لم تُسدَّد بالكامل حتى تاريخه رغم مرور أكثر من 30 يوماً على تاريخ استحقاقها.

نطلب منكم سداد الرصيد المتبقي خلال 10 أيام من تاريخ هذا الإشعار.
ونحيطكم علماً بأن الاتفاقية تنص على غرامة تأخير بنسبة 1.5% شهرياً من المبلغ المتأخر، وبحق الشركة في إيقاف استلام أوامر عمل جديدة إذا تجاوز التأخير 60 يوماً.

يُعد هذا الإشعار إشعاراً كتابياً وفق البند 3 من الاتفاقية.
الإدارة القانونية — الشركة
"""

DOCS["PO260020-Summit-Industrial-Gases.txt"] = f"""{BANNER_EN}
PURCHASE ORDER PO260020
Date: 2026-08-25    Vendor: Summit Industrial Gases    Ship to: Company warehouse, Dammam
Payment terms: 45 days    Currency: SAR    Expected delivery: 2026-09-15

Line  Item                                         Qty   Unit price   Amount
1     Nitrogen cylinder, 50 L, aviation grade        40        380.00    15,200.00
2     Breathing oxygen cylinder refill, 40 cu ft     60        210.00    12,600.00
3     Tyre inflation nitrogen cart service            4      2,750.00    11,000.00
4     Cylinder hydrostatic test and certification     30        145.00     4,350.00

Subtotal 43,150.00    VAT 15% 6,472.50    Total 49,622.50 SAR

Notes: Each cylinder must be delivered with a certificate of conformity. Late delivery is handled under the vendor's general terms; partial deliveries require the buyer's written approval.
Approved by: Supply Chain — Buyer
"""

DOCS["GSE-Calibration-Technical-Spec.docx"] = f"""{BANNER_EN}
TECHNICAL SPECIFICATION TS-GSE-011
Calibration of ground support equipment and hand tools
Revision C, effective 2026-04-01. Owner: Engineering / Quality.

1. Purpose
Defines calibration intervals, tolerances and records for tools used in aircraft maintenance.

2. Calibration intervals
- Torque wrenches: every 6 months or 5,000 cycles, whichever is first.
- Pressure gauges and tyre inflation gauges: every 12 months.
- Multimeters and avionics test sets: every 12 months.
- Hydraulic test benches: every 24 months.

3. Tolerances
Torque wrenches must read within ±4% of the applied value between 20% and 100% of full scale. Tools outside tolerance are tagged UNSERVICEABLE and quarantined.

4. Calibration provider
Calibration is performed by an ISO/IEC 17025 accredited laboratory (currently Atlas Calibration Lab) or by the Company's own calibration lab once its accreditation scope covers the tool type.

5. Records
Each tool has a unique ID, a calibration label showing the due date, and a certificate stored for at least 5 years.
Any tool found out of tolerance triggers a review of all work performed with it since its last valid calibration.
"""

DOCS["Q3-2026-Financial-Summary-AR.txt"] = f"""{BANNER_AR}
الملخص المالي للربع الثالث 2026 (يوليو – سبتمبر)
أعدته: الإدارة المالية    تاريخ الإعداد: 2026-10-12    الأرقام غير مدققة

1. أبرز النتائج
- الإيرادات: 3,960,000 ريال، بنمو 8% عن الربع الثاني.
- تكلفة الخدمات والمواد: 2,870,000 ريال.
- الهامش الإجمالي: 1,090,000 ريال (27.5%).
- المصاريف التشغيلية: 610,000 ريال.

2. الإيرادات حسب النشاط
- صيانة المكونات وإصلاحها: 52%.
- توريد قطع الغيار: 31%.
- خدمات المعايرة والدعم الأرضي: 17%.

3. الذمم المدينة
بلغت الذمم المدينة القائمة في نهاية الربع 2,410,000 ريال، منها 38% متأخرة عن موعد الاستحقاق. أكبر رصيد متأخر لدى شركة نجد لخدمات الطيران.
متوسط فترة التحصيل 58 يوماً مقابل 30 يوماً في شروط الاتفاقيات.

4. المخاطر
- تأخر التحصيل يضغط على السيولة في الربع الرابع.
- مشروع ترقية عُدد الحظيرة 2 تجاوز ميزانيته، ويُتوقع أثر إضافي على التكاليف.
- مراجعة أسعار المورد Orion Components Ltd ممكنة بعد 2026-12-31 بحد أعلى 4%.

5. التوصيات
متابعة تحصيل الذمم المتأخرة أسبوعياً، وتطبيق غرامات التأخير التعاقدية عند الحاجة، ومراجعة ميزانية المشاريع المعرضة للخطر قبل نهاية السنة.
"""

DOCS["Hangar-2-Tooling-Upgrade-Status-Memo.txt"] = f"""{BANNER_EN}
INTERNAL MEMO
To: Operations Manager    From: Engineering    Date: 2026-11-02
Subject: Hangar 2 tooling upgrade — status and risk

The Hangar 2 tooling upgrade project is behind schedule. Two of five tooling packages have been installed.
Main causes:
- The hydraulic test bench from the vendor arrived 26 days late.
- Calibration of the new torque tooling (spec TS-GSE-011) is waiting for an external laboratory slot.

Budget: actual spend is above plan because of expedited freight and overtime. We expect the project to need about 12% more than its approved budget.

Requests:
1. Approve a revised completion date of 2027-01-31.
2. Decide whether to apply the late-delivery damages in the vendor agreement.
3. Prioritise in-house calibration lab expansion to reduce dependence on external slots.
"""


def write_files() -> list[Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, text in DOCS.items():
        path = OUT / name
        if name.endswith(".docx"):
            from docx import Document  # python-docx, installed with the backend
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from docx.oxml.ns import qn

            doc = Document()
            arabic = any("؀" <= c <= "ۿ" for c in text[200:400])
            for line in text.strip().splitlines():
                para = doc.add_paragraph(line)
                if arabic:
                    para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    para._p.get_or_add_pPr().append(para._p.makeelement(qn("w:bidi"), {}))
            doc.core_properties.title = text.strip().splitlines()[1]
            doc.core_properties.author = "AI HQ demo data"
            doc.save(path)
        else:
            path.write_text(text.strip() + "\n", encoding="utf-8")
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--username", required=True)
    parser.add_argument("--write-only", action="store_true", help="only write the files, do not upload")
    args = parser.parse_args()

    paths = write_files()
    print(f"[demo] wrote {len(paths)} files to {OUT}")
    if args.write_only:
        return

    password = os.environ.get("AIHQ_PASSWORD") or getpass.getpass(f"Password for {args.username}: ")
    with httpx.Client(base_url=args.api, timeout=120) as client:
        r = client.post("/api/auth/login", json={"username": args.username, "password": password})
        if r.status_code != 200:
            sys.exit(f"[demo] sign-in failed ({r.status_code}): {r.text[:200]}")
        uploaded = 0
        for path in paths:
            with path.open("rb") as fh:
                r = client.post("/api/documents", files={"file": (path.name, fh)})
            if r.status_code in (200, 201):
                uploaded += 1
                print(f"[demo] uploaded  {path.name}")
            elif r.status_code == 409:
                print(f"[demo] skipped   {path.name} (already in the Document Center)")
            else:
                print(f"[demo] FAILED    {path.name}: {r.status_code} {r.text[:200]}")

        print("[demo] waiting for processing (the local embedding model may take ~10 s to load)…")
        deadline = time.time() + 600
        while time.time() < deadline:
            rows = client.get("/api/documents").json()
            rows = rows.get("documents", rows) if isinstance(rows, dict) else rows
            mine = [d for d in rows if d.get("filename") in DOCS]
            busy = [d for d in mine if d.get("status") in ("uploaded", "processing")]
            if not busy:
                break
            time.sleep(3)
        for d in sorted(mine, key=lambda d: d["filename"]):
            print(f"[demo] {d['status']:<10} {d.get('doc_type') or '-':<18} {d.get('classification_method') or '-':<8} {d['filename']}")
        print(f"[demo] done: {uploaded} uploaded this run")


if __name__ == "__main__":
    main()
