from django.db.models import Sum
from django.urls import path

from . import forms as f
from . import models as m
from . import views as v
from .crud import Crud
from .roles import manager_view, staff_view


def total_of(field, kind="money", div=1):
    def fn(qs):
        val = (qs.aggregate(s=Sum(field))["s"] or 0) / div
        from .crud import fmt
        return fmt(val, kind)
    return fn


farmers = Crud(
    m.Farmer, f.FarmerForm, "farmers", "Farmers & traders",
    [("Code", "code"), ("Name", "name"), ("Village", "village"), ("Phone", "phone"),
     ("Bank", lambda o: f"{o.bank_name} ·{o.account_no[-4:]}" if o.account_no else "Missing"),
     ("Type", "get_kind_display")],
    search=("name", "code", "phone", "village", "account_no", "father_name"), filters=("kind", "active", "village"),
    icon="users", detail="farmer_detail", new_label="Add farmer",
    subtitle="Everyone who brings paddy to the mill, with bank details for payment.",
)
purchases = Crud(
    m.PaddyPurchase, f.PurchaseForm, "purchases", "Paddy inward",
    [("Slip", "number"), ("Date", "date", "date"),
     ("From", lambda o: o.farmer.name if o.farmer else f"CMR · {o.cmr_allotment.order_no}"),
     ("Net qtl", "final_qtl", "qtl"), ("Payable", "net_payable", "money"),
     ("Paid", lambda o: o.paid_amount or None, "money"), ("Balance", lambda o: o.balance or None, "money"),
     ("Status", "status", "badge"), ("Due", "due_date", "date"), ("Variety", "variety.name"), ("Bags", "bags"),
     ("Moist. %", "moisture_pct"), ("Out-turn %", "outturn_pct")],
    search=("number", "farmer__name", "farmer__village", "vehicle_no", "weighbridge_slip"),
    filters=("source", "status", "variety"), select=("farmer", "variety", "cmr_allotment"),
    icon="truck", detail="purchase_detail", new_label="New inward", date_field="date",
    total=("Total net weight", total_of("final_weight_kg", "qtl", 100)),
    csv_extra=(("Paid", "paid_amount"), ("Balance", "balance")),
    subtitle="Every truck of paddy that comes in — weighment, deductions and what the farmer is owed.",
)
payments = Crud(
    m.FarmerPayment, f.FarmerPaymentForm, "payments", "Farmer payments",
    [("Date", "date", "date"), ("Farmer", "purchase.farmer.name"), ("Slip", "purchase.number"),
     ("Amount", "amount", "money"), ("Mode", "get_mode_display"), ("From account", "paid_from_text"),
     ("To account", "paid_to"), ("UTR / cheque", "reference")],
    search=("purchase__farmer__name", "purchase__number", "reference", "paid_to"), filters=("mode", "from_account"),
    select=("purchase__farmer", "from_account"), icon="wallet", can_add=False, date_field="date",
    total=("Total paid", total_of("amount")), exclude={"mode": m.ADV},
    subtitle="Payments made to farmers. To pay someone, open their slip or use Payment run. Advances have their own list.",
)
ADVANCE_TABS = (("Given to farmers", "advances"), ("Taken from buyers", "buyer-advances"))
farmer_advances = Crud(
    m.FarmerAdvance, f.FarmerAdvanceForm, "advances", "Advances",
    [("Date", "date", "date"), ("Farmer", "farmer.name"), ("Given", "amount", "money"),
     ("Adjusted", lambda o: o.used or None, "money"), ("Advance left", lambda o: o.left or None, "money"),
     ("Mode", "get_mode_display"), ("From account", "from_account"), ("To account", "paid_to"),
     ("UTR / cheque", "reference")],
    search=("farmer__name", "farmer__phone", "farmer__village", "reference"), filters=("mode", "from_account"),
    select=("farmer", "from_account"), icon="wallet", date_field="date", new_label="Give advance", tabs=ADVANCE_TABS,
    total=("Total given", total_of("amount")), csv_extra=(("Adjusted", "used"), ("Advance left", "left")),
    subtitle="Money given to farmers before their paddy comes. It is cut from their slips by itself.",
)
buyer_advances = Crud(
    m.BuyerAdvance, f.BuyerAdvanceForm, "buyer-advances", "Advances",
    [("Date", "date", "date"), ("Buyer", "buyer.name"), ("Received", "amount", "money"),
     ("Adjusted", lambda o: o.used or None, "money"), ("Advance left", lambda o: o.left or None, "money"),
     ("Mode", "get_mode_display"), ("In account", "to_account"), ("UTR / cheque", "reference")],
    search=("buyer__name", "reference"), filters=("mode", "to_account"), select=("buyer", "to_account"),
    icon="wallet", date_field="date", new_label="Take advance", tabs=ADVANCE_TABS,
    total=("Total received", total_of("amount")), csv_extra=(("Adjusted", "used"), ("Advance left", "left")),
    subtitle="Money taken from buyers before their invoice. It is cut from their invoices by itself.",
)
accounts = Crud(
    m.MillAccount, f.MillAccountForm, "accounts", "Bank accounts",
    [("Name", "name"), ("Holder", "holder"), ("Bank", "bank_name"), ("Account no.", "account_no"), ("IFSC", "ifsc"),
     ("Paid to farmers", "paid_out", "money"), ("Received from buyers", "received", "money"), ("Active", "active", "bool")],
    search=("name", "holder", "bank_name", "account_no"), icon="banknote", new_label="Add account", manager_add=True,
    subtitle="Accounts the mill pays from and receives into. Staff choose one with every bank payment.",
)
sales = Crud(
    m.Sale, f.SaleForm, "sales", "Sales & invoices",
    [("Invoice", "number"), ("Date", "date", "date"), ("Buyer", "buyer.name"), ("Qtl", "total_qtl", "qtl"),
     ("Amount", "grand_total", "money"), ("e-Way Bill", "eway_bill_no"), ("Due", "due_date", "date"),
     ("Status", "status", "badge")],
    search=("buyer__name", "vehicle_no", "eway_bill_no", "items__description"),
    filters=("status", "sale_type", "fy", "buyer"), select=("buyer",), icon="receipt", detail="sale_detail",
    new_label="New invoice", date_field="date", total=("Total billed", total_of("grand_total")),
    subtitle="Rice, broken rice, bran and husk sales — domestic and export.",
)
buyers = Crud(
    m.Buyer, f.BuyerForm, "buyers", "Buyers",
    [("Name", "name"), ("Type", "get_kind_display"), ("City", "city"), ("GSTIN", "gstin"), ("Phone", "phone"),
     ("Credit days", "credit_days")],
    search=("name", "gstin", "city", "phone", "contact_person"), filters=("kind", "active"),
    icon="store", detail="buyer_detail", new_label="Add buyer",
)
batches = Crud(
    m.MillingBatch, f.MillingBatchForm, "milling", "Milling",
    [("Batch", "number"), ("Date", "date", "date"), ("Variety", "variety.name"), ("Type", "get_rice_type_display"),
     ("Paddy qtl", "paddy_qtl", "qtl"), ("Rice %", "outturn_pct"), ("Broken %", lambda o: o.kind_pct("BROKEN")),
     ("Bran %", lambda o: o.kind_pct("BRAN")), ("Husk %", lambda o: o.kind_pct("HUSK")),
     ("For", lambda o: f"CMR {o.cmr_allotment.order_no}" if o.cmr_allotment else "Own")],
    search=("number", "variety__name", "notes"), filters=("variety", "rice_type"), select=("variety", "cmr_allotment"),
    icon="factory", detail="batch_detail", new_label="New milling batch", date_field="date",
    total=("Paddy milled", total_of("paddy_qtl", "qtl")),
    subtitle="Paddy going into the mill and the rice, broken rice, bran and husk that come out.",
)
cmr = Crud(
    m.CMRAllotment, f.CMRAllotmentForm, "cmr", "Govt CMR",
    [("Order", "order_no"), ("Season", "season"), ("Agency", "agency"), ("Paddy allotted", "paddy_allotted_qtl", "qtl"),
     ("Rice due", "rice_due_qtl", "qtl"), ("Accepted", "rice_accepted_qtl", "qtl"),
     ("Balance", "rice_balance_qtl", "qtl"), ("Deadline", "delivery_due", "date"), ("Status", "status", "badge")],
    search=("order_no", "season", "agency"), filters=("status", "season", "rice_type"),
    icon="shield", detail="cmr_detail", new_label="New CMR allotment",
    subtitle="Govt paddy given for custom milling, rice owed back, and every lot's FCI quality result.",
)
deliveries = Crud(
    m.CMRDelivery, f.CMRDeliveryForm, "deliveries", "Quality checks",
    [("Lot", "lot_no"), ("Sent", "sent_on", "date"), ("Allotment", "allotment.order_no"), ("Depot", "depot"),
     ("Qtl", "qty_qtl", "qtl"), ("Waiting (days)", "days_waiting"), ("ACK", "ack_no"), ("Result", "status", "badge")],
    search=("lot_no", "depot", "ack_no", "vehicle_no", "allotment__order_no"), filters=("status", "allotment"),
    select=("allotment",), icon="shield", can_add=False, date_field="sent_on",
    subtitle="Every lot sent to FCI / Civil Supplies and whether it was accepted or rejected.",
)
deliveries.url_for = lambda o: f"/cmr/delivery/{o.pk}/"
expenses = Crud(
    m.Expense, f.ExpenseForm, "expenses", "Expenses",
    [("Date", "date", "date"), ("Category", "get_category_display"), ("Description", "description"),
     ("Paid to", "paid_to"), ("Amount", "amount", "money"), ("Mode", "get_mode_display")],
    search=("description", "paid_to", "reference"), filters=("category", "mode"), icon="banknote",
    new_label="Add expense", date_field="date", total=("Total", total_of("amount")),
)
documents = Crud(
    m.Document, f.DocumentForm, "documents", "Documents",
    [("Title", "title"), ("Category", "get_category_display"), ("Number", "number"),
     ("Expires", "expires_on", "date"), ("For", lambda o: o.farmer or o.buyer or "Mill")],
    search=("title", "number", "notes"), filters=("category",), icon="file", new_label="Upload document",
    subtitle="Licences, agreements, bank guarantees and acceptance notes — with expiry reminders.",
)
labourers = Crud(
    m.Labourer, f.LabourerForm, "labourers", "Labourers",
    [("Name", "name"), ("Gang", "gang"), ("Pay", "get_pay_type_display"), ("Rate", "rate", "money"),
     ("Balance owed", "balance", "money")],
    search=("name", "gang", "phone"), filters=("pay_type", "active"), icon="hard-hat", detail="labourer_detail",
    new_label="Add labourer",
)
works = Crud(
    m.LabourWork, f.LabourWorkForm, "labour-work", "Labour work",
    [("Date", "date", "date"), ("Labourer", "labourer.name"), ("Work", "get_work_display"), ("Bags", "bags"),
     ("Days", "days"), ("Amount", "amount", "money")],
    search=("labourer__name", "notes"), filters=("work", "labourer"), select=("labourer",), icon="hard-hat",
    can_add=False, date_field="date", total=("Total", total_of("amount")),
)
machines = Crud(
    m.Machine, f.MachineForm, "machines", "Machines",
    [("Machine", "name"), ("Section", "section"), ("Make", "make_model"), ("Next service", "next_due", "date")],
    search=("name", "section"), icon="wrench", new_label="Add machine",
)
maint_logs = Crud(
    m.MaintenanceLog, f.MaintenanceForm, "maintenance-log", "Maintenance records",
    [("Date", "date", "date"), ("Machine", "machine.name"), ("Type", "get_kind_display"), ("Work", "work_done"),
     ("Cost", "cost", "money")],
    search=("work_done", "machine__name", "done_by"), filters=("kind", "machine"), select=("machine",),
    icon="wrench", can_add=False, date_field="date",
)
varieties = Crud(
    m.PaddyVariety, f.VarietyForm, "varieties", "Paddy varieties",
    [("Name", "name"), ("Grade", "get_grade_display"), ("MSP", "msp_rate", "money"), ("Bonus", "bonus_rate", "money"),
     ("Usual rate", "usual_rate", "money"), ("Active", "active", "bool")],
    search=("name",), icon="wheat", new_label="Add variety", manager_add=True,
)
products = Crud(
    m.Product, f.ProductForm, "products", "Products",
    [("Name", "name"), ("Kind", "get_kind_display"), ("HSN", "hsn"), ("GST %", "gst_rate"),
     ("Usual rate", "usual_rate", "money"), ("Active", "active", "bool")],
    search=("name", "hsn"), filters=("kind",), icon="boxes", new_label="Add product", manager_add=True,
)
brokers = Crud(
    m.Broker, f.BrokerForm, "brokers", "Brokers",
    [("Name", "name"), ("Phone", "phone"), ("Commission / qtl", "commission_per_qtl", "money")],
    search=("name", "phone"), icon="users", new_label="Add broker", manager_add=True,
)

urlpatterns = [
    path("", v.home, name="home"),
    path("dashboard/", v.dashboard, name="dashboard"),
    path("rates/", v.rates, name="rates"),
    path("rates/market/", v.rates_market, name="rates_market"),
    path("rates/board/", v.rates_board, name="rates_board"),
    path("reminders/", v.reminders, name="reminders"),
    path("reminders/new/", v.reminder_new, name="reminder_new"),
    path("reminders/<int:pk>/done/", v.reminder_done, name="reminder_done"),
    path("farmers/<int:pk>/", v.farmer_detail, name="farmer_detail"),
    path("lookup/<str:kind>/", v.lookup, name="lookup"),
    path("suggest/<str:kind>/", v.suggest, name="suggest"),
    path("search/", v.search, name="search"),
    path("purchases/new/", v.purchase_form, name="purchases_new"),
    path("purchases/<int:pk>/edit/", v.purchase_form, name="purchases_edit"),
    path("purchases/<int:pk>/", v.purchase_detail, name="purchase_detail"),
    path("purchases/<int:pk>/slip/", v.purchase_slip, name="purchase_slip"),
    path("purchases/<int:pk>/pay/", v.purchase_pay, name="purchase_pay"),
    path("payments/run/", v.payment_run, name="payment_run"),
    path("farmers/<int:pk>/pay/", v.farmer_pay, name="farmer_pay"),
    path("advances/new/", v.advance_new, {"kind": "farmer"}, name="advances_new"),
    path("buyer-advances/new/", v.advance_new, {"kind": "buyer"}, name="buyer-advances_new"),
    path("sales-report/", v.sales_report, name="sales_report"),
    path("sales/new/", v.sale_form, name="sales_new"),
    path("sales/<int:pk>/edit/", v.sale_form, name="sales_edit"),
    path("sales/<int:pk>/", v.sale_detail, name="sale_detail"),
    path("sales/<int:pk>/print/", v.sale_print, name="sale_print"),
    path("sales/<int:pk>/receive/", v.sale_receive, name="sale_receive"),
    path("buyers/<int:pk>/", v.buyer_detail, name="buyer_detail"),
    path("milling/new/", v.batch_form, name="milling_new"),
    path("milling/<int:pk>/edit/", v.batch_form, name="milling_edit"),
    path("milling/<int:pk>/", v.batch_detail, name="batch_detail"),
    path("cmr/<int:pk>/", v.cmr_detail, name="cmr_detail"),
    path("cmr/<int:allotment_pk>/deliver/", v.delivery_form, name="delivery_new"),
    path("cmr/delivery/<int:pk>/", v.delivery_form, name="delivery_edit"),
    path("stock/", v.stock, name="stock"),
    path("stock/hold/", v.hold_new, name="hold_new"),
    path("stock/hold/<int:pk>/release/", v.hold_release, name="hold_release"),
    path("stock/adjust/", v.adjust_new, name="adjust_new"),
    path("labour/", v.labour, name="labour"),
    path("labour/work/", v.work_new, name="work_new"),
    path("labour/pay/", v.labour_pay, name="labour_pay"),
    path("labourers/<int:pk>/", v.labourer_detail, name="labourer_detail"),
    path("maintenance/", v.maintenance, name="maintenance"),
    path("maintenance/new/", v.maintenance_new, name="maintenance_new"),
    path("reports/", v.reports, name="reports"),
    path("daybook/", v.daybook, name="daybook"),
    path("settings/", v.settings_view, name="settings"),
    path("settings/users/new/", v.user_form, name="user_new"),
    path("settings/users/<int:pk>/", v.user_form, name="user_edit"),
    path("settings/backup/", v.backup_now, name="backup_now"),
    path("settings/backup/<str:name>/", v.backup_download, name="backup_download"),
]

# Generic list/edit/delete screens (specific views above take priority for the same URL).
for crud in (farmers, purchases, payments, farmer_advances, buyer_advances, accounts, sales, buyers, batches, cmr, deliveries, expenses, documents, labourers,
             works, machines, maint_logs, varieties, products, brokers):
    urlpatterns += crud.urls()
