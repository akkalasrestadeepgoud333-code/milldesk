"""The 'Database' screen (/database/): every table, searchable and filterable, for managers."""
import csv
from datetime import date

from django.contrib import admin
from django.http import HttpResponse

from . import models as m


@admin.action(description="Export selected rows to Excel (CSV)")
def export_csv(modeladmin, request, queryset):
    opts = modeladmin.model._meta
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{opts.model_name}-{date.today():%Y%m%d}.csv"'
    resp.write("﻿")
    w = csv.writer(resp)
    fields = opts.fields
    w.writerow([f.verbose_name for f in fields])
    for o in queryset:
        w.writerow([getattr(o, f"get_{f.name}_display")() if f.choices else getattr(o, f.name) for f in fields])
    return resp


class Base(admin.ModelAdmin):
    actions = [export_csv]
    list_per_page = 50
    save_on_top = True

    def get_readonly_fields(self, request, obj=None):
        auto = [f.name for f in self.model._meta.fields if not f.editable and f.name != "id"]
        return list(super().get_readonly_fields(request, obj)) + auto

    def save_model(self, request, obj, form, change):
        if not change and hasattr(obj, "created_by_id") and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(m.CompanyProfile)
class CompanyAdmin(Base):
    def has_add_permission(self, request):
        return not m.CompanyProfile.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(m.PaddyVariety)
class VarietyAdmin(Base):
    list_display = ("name", "grade", "msp_rate", "bonus_rate", "usual_rate", "active")
    list_filter = ("grade", "active")
    search_fields = ("name",)
    list_editable = ("usual_rate", "active")


@admin.register(m.Product)
class ProductAdmin(Base):
    list_display = ("name", "kind", "variety", "hsn", "gst_rate", "usual_rate", "min_stock_qtl", "active")
    list_filter = ("kind", "active")
    search_fields = ("name", "hsn")
    list_editable = ("usual_rate", "active")


@admin.register(m.DailyRate)
class DailyRateAdmin(Base):
    list_display = ("date", "variety", "product", "rate", "source", "market_date", "created_by", "updated_at")
    list_filter = ("date", "source", "variety", "product")


@admin.register(m.MarketPrice)
class MarketPriceAdmin(Base):
    list_display = ("date", "market", "district", "variety", "min_price", "modal_price", "max_price")
    list_filter = ("date", "district")
    search_fields = ("market", "variety")


@admin.register(m.Farmer)
class FarmerAdmin(Base):
    list_display = ("code", "name", "kind", "village", "mandal", "phone", "bank_name", "account_no", "ifsc", "active")
    list_filter = ("kind", "active", "district", "mandal", "village")
    search_fields = ("code", "name", "father_name", "phone", "village", "account_no", "ifsc")
    fieldsets = (
        ("Who", {"fields": ("kind", "name", "father_name", "phone", "alt_phone", "aadhaar_last4", "land_acres")}),
        ("Where", {"fields": ("village", "mandal", "district", "address")}),
        ("Bank", {"fields": ("account_holder", "bank_name", "account_no", "ifsc", "branch", "upi_id")}),
        ("Other", {"fields": ("notes", "active")}),
    )


@admin.register(m.Broker)
class BrokerAdmin(Base):
    list_display = ("name", "phone", "commission_per_qtl", "active")
    search_fields = ("name", "phone")


@admin.register(m.Buyer)
class BuyerAdmin(Base):
    list_display = ("name", "kind", "city", "gstin", "phone", "credit_days", "active")
    list_filter = ("kind", "active", "state_name")
    search_fields = ("name", "gstin", "phone", "city")


class PaymentInline(admin.TabularInline):
    model = m.FarmerPayment
    extra = 0
    fields = ("date", "amount", "mode", "from_account", "reference", "paid_to")


@admin.register(m.PaddyPurchase)
class PurchaseAdmin(Base):
    list_display = ("number", "date", "source", "farmer", "variety", "bags", "final_weight_kg", "moisture_pct",
                    "rate_per_qtl", "net_payable", "due_date", "status")
    list_filter = ("source", "status", "variety", "date", "broker")
    search_fields = ("number", "farmer__name", "farmer__phone", "vehicle_no", "weighbridge_slip")
    date_hierarchy = "date"
    autocomplete_fields = ("farmer",)
    inlines = [PaymentInline]
    list_select_related = ("farmer", "variety")


@admin.register(m.FarmerPayment)
class FarmerPaymentAdmin(Base):
    list_display = ("date", "purchase", "amount", "mode", "from_account", "paid_to", "reference")
    list_filter = ("mode", "date")
    search_fields = ("purchase__number", "purchase__farmer__name", "reference")
    date_hierarchy = "date"


@admin.register(m.MillAccount)
class MillAccountAdmin(Base):
    list_display = ("name", "holder", "bank_name", "account_no", "ifsc", "active")
    search_fields = ("name", "holder", "account_no")


@admin.register(m.FarmerAdvance)
class FarmerAdvanceAdmin(Base):
    list_display = ("date", "farmer", "amount", "used", "left", "mode", "from_account", "reference")
    list_filter = ("mode", "date")
    search_fields = ("farmer__name", "reference")
    date_hierarchy = "date"


@admin.register(m.BuyerAdvance)
class BuyerAdvanceAdmin(Base):
    list_display = ("date", "buyer", "amount", "used", "left", "mode", "to_account", "reference")
    list_filter = ("mode", "date")
    search_fields = ("buyer__name", "reference")
    date_hierarchy = "date"


class OutputInline(admin.TabularInline):
    model = m.MillingOutput
    extra = 0


@admin.register(m.MillingBatch)
class BatchAdmin(Base):
    list_display = ("number", "date", "variety", "rice_type", "paddy_qtl", "outturn_pct", "cmr_allotment")
    list_filter = ("variety", "rice_type", "date")
    search_fields = ("number", "notes")
    date_hierarchy = "date"
    inlines = [OutputInline]


class DeliveryInline(admin.TabularInline):
    model = m.CMRDelivery
    extra = 0
    fields = ("lot_no", "sent_on", "depot", "qty_qtl", "status", "ack_no", "accepted_qtl", "rejection_reason")


@admin.register(m.CMRAllotment)
class CMRAdmin(Base):
    list_display = ("order_no", "season", "agency", "rice_type", "paddy_allotted_qtl", "delivery_due", "status")
    list_filter = ("status", "season", "rice_type")
    search_fields = ("order_no", "season", "agency")
    inlines = [DeliveryInline]


@admin.register(m.CMRDelivery)
class DeliveryAdmin(Base):
    list_display = ("lot_no", "allotment", "sent_on", "depot", "qty_qtl", "status", "ack_no", "accepted_qtl", "result_on")
    list_filter = ("status", "allotment", "depot")
    search_fields = ("lot_no", "ack_no", "depot", "vehicle_no")
    date_hierarchy = "sent_on"


class ItemInline(admin.TabularInline):
    model = m.SaleItem
    extra = 0
    readonly_fields = ("amount", "tax_amount")


class ReceiptInline(admin.TabularInline):
    model = m.BuyerReceipt
    extra = 0
    fields = ("date", "amount", "mode", "to_account", "reference")


@admin.register(m.Sale)
class SaleAdmin(Base):
    list_display = ("number", "fy", "date", "buyer", "sale_type", "grand_total", "eway_bill_no", "due_date", "status")
    list_filter = ("status", "sale_type", "fy", "date")
    search_fields = ("buyer__name", "vehicle_no", "eway_bill_no")
    date_hierarchy = "date"
    inlines = [ItemInline, ReceiptInline]
    list_select_related = ("buyer",)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.recalc()


@admin.register(m.BuyerReceipt)
class ReceiptAdmin(Base):
    list_display = ("date", "sale", "amount", "mode", "reference")
    list_filter = ("mode",)
    search_fields = ("sale__buyer__name", "reference")


@admin.register(m.StockHold)
class HoldAdmin(Base):
    list_display = ("product", "qty_qtl", "held_on", "rate_today", "target_rate", "review_on", "released_on")
    list_filter = ("product", "released_on")


@admin.register(m.StockAdjustment)
class AdjustmentAdmin(Base):
    list_display = ("date", "variety", "product", "qty_qtl", "reason", "notes")
    list_filter = ("reason",)


@admin.register(m.Labourer)
class LabourerAdmin(Base):
    list_display = ("name", "gang", "pay_type", "rate", "phone", "active")
    list_filter = ("pay_type", "gang", "active")
    search_fields = ("name", "gang", "phone")


@admin.register(m.LabourWork)
class WorkAdmin(Base):
    list_display = ("date", "labourer", "work", "bags", "days", "rate", "amount")
    list_filter = ("work", "labourer", "date")
    date_hierarchy = "date"


@admin.register(m.LabourPayment)
class LabourPaymentAdmin(Base):
    list_display = ("date", "labourer", "amount", "mode")
    list_filter = ("mode", "labourer")


@admin.register(m.Expense)
class ExpenseAdmin(Base):
    list_display = ("date", "category", "description", "paid_to", "amount", "mode")
    list_filter = ("category", "mode", "date")
    search_fields = ("description", "paid_to", "reference")
    date_hierarchy = "date"


@admin.register(m.Machine)
class MachineAdmin(Base):
    list_display = ("name", "section", "make_model", "service_every_days", "active")
    search_fields = ("name", "section")


@admin.register(m.MaintenanceLog)
class MaintenanceAdmin(Base):
    list_display = ("date", "machine", "kind", "work_done", "cost", "downtime_hours")
    list_filter = ("kind", "machine")


@admin.register(m.Document)
class DocumentAdmin(Base):
    list_display = ("title", "category", "number", "issued_on", "expires_on")
    list_filter = ("category",)
    search_fields = ("title", "number")


@admin.register(m.Reminder)
class ReminderAdmin(Base):
    list_display = ("title", "due_on", "done")
    list_filter = ("done",)
