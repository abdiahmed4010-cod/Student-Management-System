"""
Django Admin Configuration for Financial Models (Stages 3.7 & DEP-11).

Authoritative Specifications:
- documentation/phase-2/DJANGO_MODEL_SPECIFICATIONS.md (Section 2.6)
- Payment Ledger Immutability: Prohibits add, change, and delete on StudentPayment via Admin.
- Model-level RBAC enforced via RBACModelAdminMixin; bulk deletes disabled on ledger/invoice models.
"""

from django.contrib import admin

from apps.finances.models import (
    Expense,
    FeeStructure,
    Income,
    InvoiceItem,
    MonthlyFeeStructure,
    StudentInvoice,
    StudentPayment,
)
from config.admin_security import RBACInlineMixin, RBACModelAdminMixin


@admin.register(FeeStructure)
class FeeStructureAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "fees"
    allow_delete = False

    list_display = [
        "name",
        "code",
        "fee_category",
        "default_amount",
        "currency",
        "billing_frequency",
        "is_active",
    ]
    list_filter = ["fee_category", "billing_frequency", "is_active"]
    search_fields = ["name", "code"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(MonthlyFeeStructure)
class MonthlyFeeStructureAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "fees"
    allow_delete = False

    list_display = [
        "classroom",
        "academic_year",
        "effective_from",
        "effective_to",
        "currency",
        "is_active",
    ]
    list_filter = ["academic_year", "is_active", "currency"]
    search_fields = ["classroom__name", "academic_year"]
    readonly_fields = ["id", "created_by", "created_at"]


class InvoiceItemInline(RBACInlineMixin, admin.TabularInline):
    """
    Read-only inline view of invoice line items.
    Visible only to authorized staff with `fees.can_view` (or active ADMIN superusers);
    add, change, and delete are strictly disabled to preserve invoice financial integrity.
    """

    model = InvoiceItem
    rbac_module = "fees"
    read_only_inline = True
    allow_delete = False
    can_delete = False
    extra = 0
    readonly_fields = ["id", "fee_structure", "description", "amount", "created_at"]


@admin.register(StudentInvoice)
class StudentInvoiceAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "fees"
    allow_delete = False

    inlines = [InvoiceItemInline]
    list_display = [
        "invoice_number",
        "student",
        "month",
        "total_amount_due",
        "total_amount_paid",
        "status",
        "due_date",
    ]
    list_filter = ["status", "month"]
    search_fields = ["invoice_number", "student__admission_number", "student__full_name"]
    readonly_fields = ["id", "invoice_number", "total_amount_paid", "created_at", "updated_at"]


@admin.register(StudentPayment)
class StudentPaymentAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    """
    Admin configuration for the append-only StudentPayment ledger.
    Strictly prohibits add, change, and delete operations via Django Admin
    so financial records can only be recorded/reversed through audited service workflows.
    """

    rbac_module = "payments"
    read_only_admin = True
    allow_delete = False

    list_display = [
        "receipt_number",
        "student",
        "invoice",
        "fee_category",
        "month",
        "amount_paid",
        "payment_method",
        "payment_date",
        "transaction_type",
        "is_reversal",
    ]
    list_filter = [
        "payment_method",
        "transaction_type",
        "is_reversal",
        "month",
        "payment_date",
    ]
    search_fields = [
        "receipt_number",
        "transaction_ref",
        "student__admission_number",
        "student__full_name",
    ]
    readonly_fields = [
        "id",
        "receipt_number",
        "invoice",
        "student",
        "fee_category",
        "month",
        "amount_due",
        "amount_paid",
        "payment_method",
        "payment_date",
        "transaction_ref",
        "recorded_by",
        "transaction_type",
        "is_reversal",
        "reversed_payment",
        "reversal_reason",
        "notes",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Income)
class IncomeAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "income"
    allow_delete = True

    list_display = [
        "title",
        "category",
        "amount",
        "payment_method",
        "date",
        "reference_number",
        "recorded_by",
    ]
    list_filter = ["category", "payment_method", "date"]
    search_fields = ["title", "reference_number", "category"]
    readonly_fields = ["id", "recorded_by", "created_at", "updated_at"]


@admin.register(Expense)
class ExpenseAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "expenses"
    allow_delete = True

    list_display = [
        "title",
        "category",
        "amount",
        "payment_method",
        "date",
        "reference_number",
        "recorded_by",
    ]
    list_filter = ["category", "payment_method", "date"]
    search_fields = ["title", "reference_number", "category"]
    readonly_fields = ["id", "recorded_by", "created_at", "updated_at"]
