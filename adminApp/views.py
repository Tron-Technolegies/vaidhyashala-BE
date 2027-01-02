from decimal import Decimal
from datetime import datetime, date, timedelta
from django.utils import timezone
from reportlab.lib.utils import ImageReader
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
import io
import os
from django.conf import settings
from django.http import FileResponse, JsonResponse, request
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import Table, TableStyle
from accounts.permissions import IsPlatformAdmin
from accounts.permissions import IsActiveCompanyOwner
from django.db import IntegrityError
from django.db.models.deletion import ProtectedError
from rest_framework import serializers
from reportlab.lib.utils import ImageReader
from django.db.models import Sum, Q
# ── Health check ──────────────────────────────────────────────────────────────
from django.http import JsonResponse
from reportlab.platypus import Paragraph, KeepInFrame
from reportlab.lib.styles import ParagraphStyle
from xml.sax.saxutils import escape
from accounts.models import Company
from .models import ExpenseCategory
from accounts.models import Company
import re

from django.http import JsonResponse
import json

from openpyxl import load_workbook
from django.db import transaction


from django.db import transaction
from django.db.models import Sum, F, Q
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import ValidationError

from .models import (
    Customer,
    Category,
    Product,
    Supplier,
    ProductBatch,
    Purchase,
    PurchaseItem,
    Sale,
    SaleItem,
    Payment,
    ExpenseCategory,
    Expense,
)

from .serializers import (
    CustomerSerializer,
    CategorySerializer,
    ProductSerializer,
    SupplierSerializer,
    ProductBatchSerializer,
    PurchaseSerializer,
    SaleSerializer,
)

from .services import (
    create_purchase,
    receive_purchase,
    cancel_purchase,
    create_sale,
    confirm_sale,
    cancel_sale,
    record_sale_payment,
    refund_sale_payment,
)


from accounts.permissions import IsActiveCompanyOwner


def health_check(request):
    return JsonResponse({"status": "ok"})

from django.http import JsonResponse
import json
from django.views.decorators.csrf import csrf_exempt

from .models import Category

#  CREATE

from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from .models import Product, Category
import json

import re
from django.http.multipartparser import MultiPartParser
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import (
    IsAuthenticated,
    IsAdminUser,
)

from accounts.image_utils import validate_and_clean_image
from django.core.paginator import Paginator

MAX_PRODUCT_STOCK = 500



# ============================================================
# COMMON HELPERS
# ============================================================

def get_company(request):
    """
    Company is assigned by IsActiveCompanyOwner permission.
    """
    company = getattr(request, "company", None)

    if company is None:
        raise ValidationError(
            {"detail": "Company access is not available for this user."}
        )

    return company


def handle_django_validation_error(error):
    if hasattr(error, "message_dict"):
        return error.message_dict

    return {"detail": error.messages if hasattr(error, "messages") else str(error)}


def save_serializer(serializer, **kwargs):
    try:
        serializer.save(**kwargs)
        return None
    except DjangoValidationError as error:
        return handle_django_validation_error(error)


# ============================================================
# CUSTOMER APIs
# ============================================================

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def customers(request):

    company = get_company(request)

    if request.method == "GET":
        customers = Customer.objects.filter(
            company=company
        ).order_by("-id")

        serializer = CustomerSerializer(customers, many=True)

        return Response(serializer.data)

    serializer = CustomerSerializer(
        data=request.data,
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        error = save_serializer(
            serializer,
            company=company
        )

        if error:
            return Response(error, status=status.HTTP_400_BAD_REQUEST)

        customer = Customer.objects.get(
            pk=serializer.instance.pk,
            company=company
        )

        return Response(
            CustomerSerializer(customer).data,
            status=status.HTTP_201_CREATED
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def customer_detail(request, customer_id):

    company = get_company(request)

    customer = Customer.objects.filter(
        company=company,
        id=customer_id
    ).first()

    if not customer:
        return Response(
            {"detail": "Customer not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    if request.method == "GET":
        return Response(CustomerSerializer(customer).data)

    if request.method == "DELETE":
        customer.delete()

        return Response(
            {"message": "Customer deleted successfully."},
            status=status.HTTP_200_OK
        )

    serializer = CustomerSerializer(
        customer,
        data=request.data,
        partial=(request.method == "PATCH"),
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        error = save_serializer(serializer)

        if error:
            return Response(error, status=status.HTTP_400_BAD_REQUEST)

        return Response(CustomerSerializer(customer).data)

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


# ============================================================
# CATEGORY APIs
# ============================================================

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def categories(request):

    company = get_company(request)

    if request.method == "GET":
        queryset = Category.objects.filter(
            company=company
        ).order_by("name")

        return Response(
            CategorySerializer(queryset, many=True).data
        )

    serializer = CategorySerializer(
        data=request.data,
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        category = serializer.save(company=company)

        return Response(
            CategorySerializer(category).data,
            status=status.HTTP_201_CREATED
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def category_detail(request, category_id):

    company = get_company(request)

    category = Category.objects.filter(
        company=company,
        id=category_id
    ).first()

    if not category:
        return Response(
            {"detail": "Category not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    if request.method == "GET":
        return Response(CategorySerializer(category).data)

    if request.method == "DELETE":
        if Product.objects.filter(
            company=company,
            category=category
        ).exists():
            return Response(
                {
                    "detail": (
                        "This category has products. "
                        "Move or remove those products first."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        category.delete()

        return Response(
            {"message": "Category deleted successfully."}
        )

    serializer = CategorySerializer(
        category,
        data=request.data,
        partial=(request.method == "PATCH"),
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        category = serializer.save()

        return Response(CategorySerializer(category).data)

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


# ============================================================
# PRODUCT APIs
# ============================================================

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def products(request):

    company = get_company(request)

    if request.method == "GET":
        queryset = Product.objects.filter(
            company=company
        ).select_related("category").order_by("-id")

        search = request.query_params.get("search")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=search)
            )

        category_id = request.query_params.get("category")

        if category_id:
            queryset = queryset.filter(category_id=category_id)

        active = request.query_params.get("is_active")

        if active in ("true", "false"):
            queryset = queryset.filter(
                is_active=(active == "true")
            )

        serializer = ProductSerializer(queryset, many=True)

        return Response(serializer.data)

    serializer = ProductSerializer(
        data=request.data,
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        product = serializer.save(company=company)

        return Response(
            ProductSerializer(product).data,
            status=status.HTTP_201_CREATED
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def product_detail(request, product_id):

    company = get_company(request)

    product = Product.objects.filter(
        company=company,
        id=product_id
    ).select_related("category").first()

    if not product:
        return Response(
            {"detail": "Product not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    if request.method == "GET":
        return Response(ProductSerializer(product).data)

    if request.method == "DELETE":

        if (
            ProductBatch.objects.filter(product=product).exists()
            or PurchaseItem.objects.filter(product=product).exists()
            or SaleItem.objects.filter(product=product).exists()
        ):
            return Response(
                {
                    "detail": (
                        "This product has stock or transaction history. "
                        "Deactivate it instead of deleting it."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        product.delete()

        return Response(
            {"message": "Product deleted successfully."}
        )

    serializer = ProductSerializer(
        product,
        data=request.data,
        partial=(request.method == "PATCH"),
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        product = serializer.save()

        return Response(ProductSerializer(product).data)

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


# ============================================================
# SUPPLIER APIs
# ============================================================

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def suppliers(request):

    company = get_company(request)

    if request.method == "GET":
        queryset = Supplier.objects.filter(
            company=company
        ).order_by("name")

        search = request.query_params.get("search")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(phone__icontains=search)
            )

        return Response(
            SupplierSerializer(queryset, many=True).data
        )

    serializer = SupplierSerializer(
        data=request.data,
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        supplier = serializer.save(company=company)

        return Response(
            SupplierSerializer(supplier).data,
            status=status.HTTP_201_CREATED
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def supplier_detail(request, supplier_id):

    company = get_company(request)

    supplier = Supplier.objects.filter(
        company=company,
        id=supplier_id
    ).first()

    if not supplier:
        return Response(
            {"detail": "Supplier not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    if request.method == "GET":
        return Response(SupplierSerializer(supplier).data)

    if request.method == "DELETE":

        if Purchase.objects.filter(supplier=supplier).exists():
            return Response(
                {
                    "detail": (
                        "This supplier has purchase history. "
                        "Deactivate the supplier instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        supplier.delete()

        return Response(
            {"message": "Supplier deleted successfully."}
        )

    serializer = SupplierSerializer(
        supplier,
        data=request.data,
        partial=(request.method == "PATCH"),
        context={"request": request, "company": company}
    )

    if serializer.is_valid():
        supplier = serializer.save()

        return Response(SupplierSerializer(supplier).data)

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )

    
from django.views.decorators.csrf import csrf_exempt

    



from django.core.mail import send_mail
from django.conf import settings
from django.utils.timezone import now
from datetime import timedelta
from django.http import JsonResponse


import json

from .models import Category
from django.http import JsonResponse
from django.db.models import Sum

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_profit(request):

    payments = Payment.objects.filter(
        company=request.company
    )

    totals = calculate_financial_totals(
        payments
    )

    return JsonResponse({

        "income": float(totals["income"]),

        "expense": float(totals["expense"]),

        "profit": float(totals["profit"]),

        "gross_income": float(
            totals["gross_income"]
        ),

        "refunds": float(
            totals["refunds"]
        )
    })


DEFAULT_EXPENSE_CATEGORIES = [
    ("salary", "Salary"),
    ("rent", "Shop Rent"),
    ("purchase", "Material Purchase"),
    ("utilities", "Utilities"),
    ("other", "Other Expense"),
]


@api_view(["GET", "POST"])
@permission_classes([IsActiveCompanyOwner])
def expense_categories(request):

    company = request.company

    # GET ALL EXPENSE CATEGORIES

    if request.method == "GET":

        categories = [
            {
                "value": value,
                "name": name,
                "is_default": True,
            }
            for value, name in DEFAULT_EXPENSE_CATEGORIES
        ]

        custom_categories = ExpenseCategory.objects.filter(
            company=company
        ).order_by("name")

        for category in custom_categories:

            categories.append({
                "id": category.id,
                "value": category.name,
                "name": category.name,
                "is_default": False,
            })

        return JsonResponse(categories, safe=False)

    # CREATE CUSTOM CATEGORY

    name = serializers.CharField(
        max_length=50,
        allow_blank=False,
        trim_whitespace=True
    ).run_validation(request.data.get("name"))

    name = " ".join(name.split())

    if not name:

        return JsonResponse({
            "error": "Category name is required"
        }, status=400)

    # PREVENT DUPLICATING DEFAULT OR RESERVED CATEGORIES

    reserved_names = {
        value.casefold()
        for value, label in Payment.CATEGORY
    }

    reserved_names.update(
        label.casefold()
        for value, label in Payment.CATEGORY
    )

    reserved_names.update(
        label.casefold()
        for value, label in DEFAULT_EXPENSE_CATEGORIES
    )

    if name.casefold() in reserved_names:

        return JsonResponse({
            "error": "This category already exists or is reserved"
        }, status=400)

    category, created = ExpenseCategory.objects.get_or_create(
        company=company,
        name__iexact=name,
        defaults={
            "name": name
        }
    )

    return JsonResponse({
        "message": (
            "Category created successfully"
            if created
            else "Category already exists"
        ),
        "id": category.id,
        "value": category.name,
        "name": category.name,
        "is_default": False,
    }, status=201 if created else 200)




@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def add_expense(request):

    company = request.company
    data = request.data

    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01")
    ).run_validation(data.get("amount"))

    method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    ).run_validation(
        data.get("method", "CASH")
    )

    category = serializers.CharField(
        max_length=50,
        allow_blank=False
    ).run_validation(
        data.get("category", "other")
    )

    default_categories = dict(DEFAULT_EXPENSE_CATEGORIES)

    # Resolve category to an ExpenseCategory object
    expense_category, created = ExpenseCategory.objects.get_or_create(
        company=company,
        name__iexact=category,
        defaults={"name": category}
    )

    description = serializers.CharField(
        allow_blank=True,
        max_length=2000
    ).run_validation(
        data.get("description", "")
    )

    Payment.objects.create(
        company=company,
        amount=amount,
        payment_method=method,
        payment_type="EXPENSE",
        expense_category=expense_category,
        notes=description
    )

    return JsonResponse({
        "message": "Expense added successfully"
    })

from django.utils import timezone
from datetime import timedelta
import calendar




def get_financial_period_dates(period):
    today = timezone.localdate()

    if period == "Daily":
        start_date = today
        end_date = today

    elif period == "Weekly":
        start_date = today - timedelta(days=today.weekday())
        end_date = start_date + timedelta(days=6)

    elif period == "Monthly":
        start_date = today.replace(day=1)

        last_day = calendar.monthrange(
            today.year,
            today.month
        )[1]

        end_date = today.replace(day=last_day)

    elif period == "Yearly":
        start_date = today.replace(
            month=1,
            day=1
        )
        end_date = today.replace(
            month=12,
            day=31
        )

    else:
        raise ValueError("Invalid financial report period.")

    return start_date, end_date



@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_financial_dashboard_data(request):

    period = request.GET.get(
        "period", "Monthly"
    ).capitalize()

    allowed_periods = [
        "Daily",
        "Weekly",
        "Monthly",
        "Yearly"
    ]

    if period not in allowed_periods:
        return JsonResponse({
            "success": False,
            "message": "Invalid period. Use Daily, Weekly, Monthly or Yearly."
        }, status=400)

    start_date, end_date = get_financial_period_dates(
        period
    )

    payments = Payment.objects.filter(
        company=request.company,
        created_at__date__range=(
            start_date,
            end_date
        )
    ).exclude(
        expense_category__name__iexact="deposit"
    )

    # 1. Financial Summary

    summary = calculate_financial_totals(
        payments
    )

    # 2. Chart Data

    chart_data = []

    if period == "Daily":

        totals = calculate_financial_totals(
            payments
        )

        chart_data.append({
            "name": start_date.strftime("%d %b"),
            "income": float(totals["income"]),
            "expense": float(totals["expense"])
        })

    elif period == "Weekly":

        for i in range(7):

            day = start_date + timedelta(days=i)

            daily_payments = payments.filter(
                created_at__date=day
            )

            totals = calculate_financial_totals(
                daily_payments
            )

            chart_data.append({
                "name": day.strftime("%a"),
                "income": float(totals["income"]),
                "expense": float(totals["expense"])
            })

    elif period == "Monthly":

        total_days = calendar.monthrange(
            start_date.year,
            start_date.month
        )[1]

        for i in range(total_days):

            day = start_date + timedelta(days=i)

            daily_payments = payments.filter(
                created_at__date=day
            )

            totals = calculate_financial_totals(
                daily_payments
            )

            chart_data.append({
                "name": day.strftime("%d"),
                "income": float(totals["income"]),
                "expense": float(totals["expense"])
            })

    elif period == "Yearly":

        for month in range(1, 13):

            monthly_payments = payments.filter(
                created_at__year=start_date.year,
                created_at__month=month
            )

            totals = calculate_financial_totals(
                monthly_payments
            )

            chart_data.append({
                "name": calendar.month_abbr[month],
                "income": float(totals["income"]),
                "expense": float(totals["expense"])
            })

    # 3. Expense Distribution

    expense_payments = payments.filter(
        payment_type__iexact="EXPENSE"
    )

    total_expense = expense_payments.aggregate(
        total=Sum("amount")
    )["total"] or 0

    total_expense_value = float(total_expense)

    categories = (
        expense_payments
            .values("expense_category__name")
            .annotate(total=Sum("amount"))
    )

    distribution = []

    for category in categories:

        amount = float(category["total"])

        percentage = (
            round(
                (amount / total_expense_value) * 100
            )
            if total_expense_value > 0
            else 0
        )

        category_value = category["expense_category__name"]

        distribution.append({
            "name": category_value or "Other Expense",
            "percent": percentage,
            "amount": amount
        })

    distribution = sorted(
        distribution,
        key=lambda x: x["amount"],
        reverse=True
    )

    # 4. Recent Expenses (Selected Period)

    recent_txs = expense_payments.order_by(
        "-created_at"
    )[:5]

    recent_expenses = []

    for tx in recent_txs:

        category_name = (
            tx.expense_category.name
            if tx.expense_category
            else "Other Expense"
        )

        recent_expenses.append({
            "date": timezone.localtime(
                tx.created_at
            ).strftime("%b %d, %Y"),

            "category": category_name,

            "desc": tx.notes or f"{category_name} Expense",

            "amount": float(tx.amount),

            "status": "Paid"
        })

    return JsonResponse({

        "success": True,

        "period": period,

        "from_date": start_date.isoformat(),

        "to_date": end_date.isoformat(),

        "summary": {
            "total_income": float(summary["income"]),
            "gross_income": float(summary["gross_income"]),
            "refunds": float(summary["refunds"]),
            "total_expenses": float(summary["expense"]),
            "net_profit": float(summary["profit"])
        },

        "chartData": chart_data,

        "distribution": distribution,

        "recentExpenses": recent_expenses
    })

import csv
from django.http import HttpResponse


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def export_monthly_data(request):

    period = request.GET.get(
        "period", "Monthly"
    ).capitalize()

    allowed_periods = [
        "Daily",
        "Weekly",
        "Monthly",
        "Yearly"
    ]

    if period not in allowed_periods:
        return JsonResponse({
            "success": False,
            "message": "Invalid export period."
        }, status=400)

    start_date, end_date = get_financial_period_dates(
        period
    )

    transactions = Payment.objects.filter(
        company=request.company,
        created_at__date__range=(
            start_date,
            end_date
        )
    ).exclude(expense_category__name__iexact="deposit"
              ).order_by("-created_at")

    response = HttpResponse(
        content_type="text/csv"
    )

    filename = (
        f"financial_data_{period}_"
        f"{start_date}_{end_date}.csv"
    )

    response["Content-Disposition"] = (
        f'attachment; filename="{filename}"'
    )

    writer = csv.writer(response)

    writer.writerow([
        "Date",
        "Type",
        "Category",
        "Amount",
        "Description"
    ])


    def safe_csv_text(value):

        value = str(value or "")

        if value.lstrip().startswith(
            ("=", "+", "-", "@")
        ):
            return "'" + value

        return value

    for transaction in transactions:

        writer.writerow([

            timezone.localtime(
                transaction.created_at
            ).strftime("%Y-%m-%d %H:%M:%S"),

            transaction.get_payment_type_display(),

            safe_csv_text(
                transaction.expense_category.name
                if transaction.expense_category
                else ""
            ),

            str(transaction.amount),

            safe_csv_text(transaction.notes)
        ])

    return response


from django.conf import settings

def validate_payment_batch(payments_data, payable_amount):
    
    if not isinstance(payments_data, list):

        raise ValidationError({
            "error": "Payments must be a list."
        })

    validated_payments = []
    total_paid = Decimal("0")

    for payment in payments_data:

        if not isinstance(payment, dict):

            raise ValidationError({
                "error": "Invalid payment data."
            })

        amount = serializers.DecimalField(
            max_digits=10,
            decimal_places=2,
            min_value=Decimal("0")
        ).run_validation(
            payment.get("amount", 0)
        )

        method = serializers.ChoiceField(
            choices=Payment.PAYMENT_METHODS
        ).run_validation(
            payment.get("method", "CASH")
        )

        reference = serializers.CharField(
            max_length=255,
            allow_blank=True
        ).run_validation(
            payment.get("reference") or ""
        )

        total_paid += amount

        validated_payments.append({
            "amount": amount,
            "method": method,
            "reference": reference
        })

    if total_paid > payable_amount:

        raise ValidationError({
            "error": "Payment exceeds the total payable amount."
        })

    return validated_payments


def calculate_financial_totals(payments):
    
    business_payments = payments.exclude(
        expense_category__name__iexact="deposit"
    )

    totals = business_payments.aggregate(

        income=Sum(
            "amount",
            filter=Q(payment_type="INCOME")
        ),

        refunds=Sum(
            "amount",
            filter=Q(payment_type="REFUND")
        ),

        expense=Sum(
            "amount",
            filter=Q(payment_type="EXPENSE")
        )
    )

    gross_income = totals["income"] or Decimal("0")

    refunds = totals["refunds"] or Decimal("0")

    expense = totals["expense"] or Decimal("0")

    income = gross_income - refunds

    return {
        "income": income,
        "gross_income": gross_income,
        "refunds": refunds,
        "expense": expense,
        "profit": income - expense
    }

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_expenses(request):

    company = request.company

    # COMPANY-WISE EXPENSE RECORDS

    expenses = Payment.objects.filter(
        company=company,
        payment_type__iexact="EXPENSE"
    ).exclude(
        expense_category__name__iexact="deposit"
    )

    # DATE FILTERS

    from_date = request.GET.get("from_date")
    to_date = request.GET.get("to_date")

    if from_date:
        from_date = serializers.DateField().run_validation(
            from_date
        )

    if to_date:
        to_date = serializers.DateField().run_validation(
            to_date
        )

    if from_date and to_date and from_date > to_date:

        return JsonResponse({
            "error": "From date cannot be after to date"
        }, status=400)

    if from_date:

        expenses = expenses.filter(
            created_at__date__gte=from_date
        )

    if to_date:

        expenses = expenses.filter(
            created_at__date__lte=to_date
        )

    # CATEGORY FILTER

    category = request.GET.get(
        "category", ""
    ).strip()

    if category:

        expenses = expenses.filter(
            expense_category=category
        )

    # FILTERED TOTAL AMOUNT

    total_amount = expenses.aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0")

    # PAGINATION

    expenses = expenses.order_by(
        "-created_at",
        "-id"
    )

    page_number = serializers.IntegerField(
        min_value=1
    ).run_validation(
        request.GET.get("page", 1)
    )

    paginator = Paginator(expenses, 10)

    page = paginator.get_page(page_number)

    results = []

    for expense in page.object_list:

        category_name = (
            expense.expense_category.name
            if expense.expense_category
            else "Other Expense"
        )

        results.append({
            "id": expense.id,

            "date": timezone.localtime(
                expense.created_at
            ).strftime("%d-%m-%Y"),

            "category": category_name,

            "category_value": (
                    expense.expense_category.name
                    if expense.expense_category
                    else ""
                ),

            "description": expense.notes or "",

            "amount": str(expense.amount),

            "payment_method": expense.get_payment_method_display(),

            "status": "Paid",
        })

    return JsonResponse({

        "results": results,

        "total_amount": str(total_amount),

        "total_records": paginator.count,

        "current_page": page.number,

        "total_pages": paginator.num_pages,

        "has_next": page.has_next(),

        "has_previous": page.has_previous(),

    })



# ============================================================
# PRODUCT BATCH APIs
# ============================================================

@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def get_all_batches(request):
    company = get_company(request)

    batches = (
        ProductBatch.objects
        .filter(company=company)
        .select_related("product")
        .order_by("expiry_date")
    )

    serializer = ProductBatchSerializer(batches, many=True)

    return Response(serializer.data)


@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def create_batch(request):
    company = get_company(request)

    serializer = ProductBatchSerializer(
        data=request.data,
        context={
            "request": request,
            "company": company,
        }
    )

    if serializer.is_valid():
        try:
            batch = serializer.save(
                company=company,
                quantity=0,
                available_quantity=0,
            )

            return Response(
                ProductBatchSerializer(batch).data,
                status=status.HTTP_201_CREATED
            )

        except DjangoValidationError as error:
            return Response(
                handle_django_validation_error(error),
                status=status.HTTP_400_BAD_REQUEST
            )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def get_batch(request, batch_id):
    company = get_company(request)

    try:
        batch = ProductBatch.objects.select_related(
            "product"
        ).get(
            id=batch_id,
            company=company
        )

    except ProductBatch.DoesNotExist:
        return Response(
            {"detail": "Batch not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = ProductBatchSerializer(batch)

    return Response(serializer.data)



@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def get_all_purchases(request):
    company = get_company(request)

    purchases = (
        Purchase.objects
        .filter(company=company)
        .select_related("supplier")
        .prefetch_related(
            "items__product",
            "items__batch"
        )
        .order_by("-created_at", "-id")
    )

    serializer = PurchaseSerializer(
        purchases,
        many=True
    )

    return Response(serializer.data)



@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def get_purchase_detail(request, purchase_id):
    company = get_company(request)

    try:
        purchase = (
            Purchase.objects
            .filter(company=company)
            .select_related("supplier")
            .prefetch_related(
                "items__product",
                "items__batch"
            )
            .get(id=purchase_id)
        )
    except Purchase.DoesNotExist:
        return Response(
            {"error": "Purchase not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = PurchaseSerializer(purchase)
    return Response(serializer.data)




@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def create_purchase_view(request):
    company = get_company(request)

    serializer = PurchaseSerializer(
        data=request.data,
        context={
            "request": request,
            "company": company,
        }
    )

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        purchase_data = dict(serializer.validated_data)
        items_data = purchase_data.pop("items")

        purchase = create_purchase(
            company=company,
            purchase_data=purchase_data,
            items_data=items_data,
        )

        purchase = (
            Purchase.objects
            .filter(company=company, id=purchase.id)
            .select_related("supplier")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            PurchaseSerializer(purchase).data,
            status=status.HTTP_201_CREATED
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def receive_purchase_view(request, purchase_id):
    company = get_company(request)

    try:
        purchase = receive_purchase(
            purchase_id=purchase_id,
            company=company
        )

        purchase = (
            Purchase.objects
            .filter(company=company, id=purchase.id)
            .select_related("supplier")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            {
                "message": "Purchase received successfully. Stock updated.",
                "purchase": PurchaseSerializer(purchase).data,
            },
            status=status.HTTP_200_OK
        )

    except Purchase.DoesNotExist:
        return Response(
            {"detail": "Purchase not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def cancel_purchase_view(request, purchase_id):
    company = get_company(request)

    try:
        purchase = cancel_purchase(
            purchase_id=purchase_id,
            company=company
        )

        purchase = (
            Purchase.objects
            .filter(company=company, id=purchase.id)
            .select_related("supplier")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            {
                "message": "Purchase cancelled successfully.",
                "purchase": PurchaseSerializer(purchase).data,
            },
            status=status.HTTP_200_OK
        )

    except Purchase.DoesNotExist:
        return Response(
            {"detail": "Purchase not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )



# ============================================================
# SALES APIs
# ============================================================

@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def sales(request):
    company = get_company(request)

    # LIST SALES
    if request.method == "GET":
        queryset = (
            Sale.objects
            .filter(company=company)
            .select_related("customer")
            .prefetch_related("items__product", "items__batch")
            .order_by("-sale_date", "-id")
        )

        status_filter = request.query_params.get("status")
        payment_status = request.query_params.get("payment_status")
        customer_id = request.query_params.get("customer_id")
        from_date = request.query_params.get("from_date")
        to_date = request.query_params.get("to_date")

        if status_filter:
            queryset = queryset.filter(status=status_filter.upper())

        if payment_status:
            queryset = queryset.filter(
                payment_status=payment_status.upper()
            )

        if customer_id:
            try:
                customer_id = serializers.IntegerField(
                    min_value=1
                ).run_validation(customer_id)
            except ValidationError as error:
                return Response(
                    error.detail,
                    status=status.HTTP_400_BAD_REQUEST
                )

            queryset = queryset.filter(customer_id=customer_id)

        try:
            if from_date:
                from_date = serializers.DateField().run_validation(
                    from_date
                )
                queryset = queryset.filter(sale_date__gte=from_date)

            if to_date:
                to_date = serializers.DateField().run_validation(
                    to_date
                )
                queryset = queryset.filter(sale_date__lte=to_date)

        except ValidationError as error:
            return Response(
                error.detail,
                status=status.HTTP_400_BAD_REQUEST
            )

        if from_date and to_date and from_date > to_date:
            return Response(
                {"detail": "From date cannot be after to date."},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            SaleSerializer(queryset, many=True).data
        )

    # CREATE DRAFT SALE
    serializer = SaleSerializer(
        data=request.data,
        context={
            "request": request,
            "company": company,
        }
    )

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        sale_data = dict(serializer.validated_data)
        items_data = sale_data.pop("items")

        sale = create_sale(
            company=company,
            sale_data=sale_data,
            items_data=items_data,
        )

        sale = (
            Sale.objects
            .filter(company=company, id=sale.id)
            .select_related("customer")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            SaleSerializer(sale).data,
            status=status.HTTP_201_CREATED
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


# ============================================================
# SALE DETAIL
# ============================================================

@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def sale_detail(request, sale_id):
    company = get_company(request)

    try:
        sale = (
            Sale.objects
            .filter(company=company, id=sale_id)
            .select_related("customer")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    return Response(SaleSerializer(sale).data)


# ============================================================
# CONFIRM SALE
# ============================================================

@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def confirm_sale_view(request, sale_id):
    company = get_company(request)

    try:
        sale = confirm_sale(
            sale_id=sale_id,
            company=company
        )

        sale = (
            Sale.objects
            .filter(company=company, id=sale.id)
            .select_related("customer")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            {
                "message": "Sale confirmed successfully. Stock updated.",
                "sale": SaleSerializer(sale).data,
            },
            status=status.HTTP_200_OK
        )

    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


# ============================================================
# CANCEL SALE
# ============================================================

@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def cancel_sale_view(request, sale_id):
    company = get_company(request)

    try:
        sale = cancel_sale(
            sale_id=sale_id,
            company=company
        )

        sale = (
            Sale.objects
            .filter(company=company, id=sale.id)
            .select_related("customer")
            .prefetch_related("items__product", "items__batch")
            .get()
        )

        return Response(
            {
                "message": "Sale cancelled successfully. Stock restored.",
                "sale": SaleSerializer(sale).data,
            },
            status=status.HTTP_200_OK
        )

    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


# ============================================================
# SALE PAYMENT HISTORY
# ============================================================

@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def sale_payment_history(request, sale_id):
    company = get_company(request)

    try:
        sale = Sale.objects.get(
            id=sale_id,
            company=company
        )
    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    payments = Payment.objects.filter(
        company=company,
        sale=sale
    ).order_by("created_at", "id")

    results = []

    for payment in payments:
        results.append({
            "id": payment.id,
            "amount": str(payment.amount),
            "payment_method": payment.payment_method,
            "payment_type": payment.payment_type,
            "transaction_reference": payment.transaction_reference,
            "notes": payment.notes,
            "created_at": payment.created_at,
        })

    total_paid = sum(
        (
            payment.amount
            for payment in payments
            if payment.payment_type == "INCOME"
        ),
        Decimal("0.00")
    )

    total_refunded = sum(
        (
            payment.amount
            for payment in payments
            if payment.payment_type == "REFUND"
        ),
        Decimal("0.00")
    )
    net_collected = total_paid - total_refunded

    return Response({
        "sale_id": sale.id,
        "sale_total": str(sale.grand_total),
        "paid_amount": str(total_paid),
        "refunded_amount": str(total_refunded),
        "net_collected": str(net_collected),
        "balance_due": str(sale.balance_due),
        "payments": results,
    })


# ============================================================
# RECORD SALE PAYMENT
# ============================================================

@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def record_sale_payment_view(request, sale_id):
    company = get_company(request)

    amount_field = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01")
    )

    method_field = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    )

    reference_field = serializers.CharField(
        max_length=255,
        allow_blank=True,
        required=False
    )

    notes_field = serializers.CharField(
        allow_blank=True,
        required=False
    )

    try:
        amount = amount_field.run_validation(
            request.data.get("amount")
        )

        payment_method = method_field.run_validation(
            request.data.get("payment_method", "CASH")
        )

        transaction_reference = reference_field.run_validation(
            request.data.get("transaction_reference", "")
        )

        notes = notes_field.run_validation(
            request.data.get("notes", "")
        )

    except ValidationError as error:
        return Response(
            error.detail,
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        sale = record_sale_payment(
            sale_id=sale_id,
            company=company,
            amount=amount,
            payment_method=payment_method,
            transaction_reference=transaction_reference,
            notes=notes,
        )

        return Response(
            {
                "message": "Payment recorded successfully.",
                "sale": SaleSerializer(
                    sale,
                    context={"company": company}
                ).data,
            },
            status=status.HTTP_200_OK
        )

    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )


# ============================================================
# REFUND SALE PAYMENT
# ============================================================

@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def refund_sale_payment_view(request, sale_id):
    company = get_company(request)

    amount_field = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01")
    )

    method_field = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    )

    try:
        amount = amount_field.run_validation(
            request.data.get("amount")
        )

        payment_method = method_field.run_validation(
            request.data.get("payment_method", "CASH")
        )

        transaction_reference = serializers.CharField(
            max_length=255,
            allow_blank=True,
            required=False
        ).run_validation(
            request.data.get("transaction_reference", "")
        )

        notes = serializers.CharField(
            allow_blank=True,
            required=False
        ).run_validation(
            request.data.get("notes", "")
        )

    except ValidationError as error:
        return Response(
            error.detail,
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        result = refund_sale_payment(
            sale_id=sale_id,
            company=company,
            amount=amount,
            payment_method=payment_method,
            transaction_reference=transaction_reference,
            notes=notes,
        )

        return Response(
            {
                "message": "Refund recorded successfully.",
                "sale_id": result["sale"].id,
                "refunded_amount": str(
                    result["refunded_amount"]
                ),
                "remaining_refundable": str(
                    result["remaining_refundable"]
                ),
            },
            status=status.HTTP_200_OK
        )

    except Sale.DoesNotExist:
        return Response(
            {"detail": "Sale not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    except DjangoValidationError as error:
        return Response(
            handle_django_validation_error(error),
            status=status.HTTP_400_BAD_REQUEST
        )
# ---------------------------------------------------------------------------
# Company GST Settings
# ---------------------------------------------------------------------------

@api_view(["GET", "PATCH"])
@permission_classes([IsActiveCompanyOwner])
def company_gst_settings(request):
    company = request.company

    if request.method == "GET":
        return Response({
            "gst_enabled": company.gst_enabled,
            "gstin": company.gstin,
            "gst_state_code": company.gst_state_code,
        })

    data = request.data
    updated_fields = []

    gst_enabled = data.get("gst_enabled", company.gst_enabled)
    gstin = data.get("gstin", company.gstin)
    state_code = data.get("gst_state_code", company.gst_state_code)

    # Validate GST enabled
    if not isinstance(gst_enabled, bool):
        return Response(
            {"message": "gst_enabled must be true or false."},
            status=400
        )

    # Normalize values
    gstin = str(gstin or "").strip().upper()
    state_code = str(state_code or "").strip()

    # Validate GSTIN
    if gstin and not re.fullmatch(
        r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]",
        gstin
    ):
        return Response(
            {"message": "Please enter a valid 15-character GSTIN."},
            status=400
        )

    # Validate state code
    if state_code and not re.fullmatch(r"\d{2}", state_code):
        return Response(
            {"message": "GST state code must contain exactly 2 digits."},
            status=400
        )

    # Require registration details when enabling GST
    if gst_enabled and (not gstin or not state_code):
        return Response(
            {
                "message": (
                    "GSTIN and GST state code are required "
                    "to enable GST."
                )
            },
            status=400
        )

    if "gst_enabled" in data:
        company.gst_enabled = gst_enabled
        updated_fields.append("gst_enabled")

    if "gstin" in data:
        company.gstin = gstin
        updated_fields.append("gstin")

    if "gst_state_code" in data:
        company.gst_state_code = state_code
        updated_fields.append("gst_state_code")

    if updated_fields:
        company.save(update_fields=updated_fields + ["updated_at"])

    return Response({
        "message": "GST settings updated successfully.",
        "gst_enabled": company.gst_enabled,
        "gstin": company.gstin,
        "gst_state_code": company.gst_state_code,
    })


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def generate_sale_invoice(request, sale_id):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from django.http import HttpResponse

    sale = get_object_or_404(
        _company_queryset(Sale, request.company)
        .select_related("company", "customer")
        .prefetch_related("items__product", "items__batch"),
        pk=sale_id,
    )

    # Invoice is available only after sale confirmation.
    if sale.status != "CONFIRMED":
        return Response(
            {"message": "Confirm the sale before generating the invoice."},
            status=400,
        )

    company = sale.company
    customer = sale.customer

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="invoice-{sale.invoice_number}.pdf"'
    )

    document = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )

    styles = getSampleStyleSheet()
    story = []

    # COMPANY DETAILS
    company_name = (
        getattr(company, "name", "")
        or getattr(company, "company_name", "")
        or "Company"
    )

    story.append(Paragraph(
        f"<b>{company_name}</b>",
        styles["Title"],
    ))

    company_address = getattr(company, "address", "")
    if company_address:
        story.append(Paragraph(str(company_address), styles["Normal"]))

    if company.gst_enabled:
        story.append(Paragraph(
            f"<b>GSTIN:</b> {company.gstin}",
            styles["Normal"],
        ))

    story.append(Spacer(1, 12))

    # INVOICE DETAILS
    story.append(Paragraph("<b>TAX INVOICE</b>", styles["Heading2"]))

    story.append(Paragraph(
        f"<b>Invoice Number:</b> {sale.invoice_number}",
        styles["Normal"],
    ))

    story.append(Paragraph(
        f"<b>Invoice Date:</b> {sale.sale_date}",
        styles["Normal"],
    ))

    story.append(Spacer(1, 10))

    # CUSTOMER DETAILS
    story.append(Paragraph("<b>Bill To:</b>", styles["Heading3"]))

    story.append(Paragraph(
        customer.name if customer else "Walk-in Customer",
        styles["Normal"],
    ))

    if customer:
        if customer.address:
            story.append(Paragraph(customer.address, styles["Normal"]))

        if customer.phone:
            story.append(Paragraph(
                f"Phone: {customer.phone}",
                styles["Normal"],
            ))

        if customer.gstin:
            story.append(Paragraph(
                f"GSTIN: {customer.gstin}",
                styles["Normal"],
            ))

    story.append(Spacer(1, 12))

    # PRODUCT AND GST DETAILS
    if company.gst_enabled:
        table_data = [[
            "Product",
            "Qty",
            "Rate",
            "Taxable",
            "GST %",
            "CGST",
            "SGST",
            "IGST",
            "Total",
        ]]

        for item in sale.items.all():
            table_data.append([
                Paragraph(item.product.name, styles["Normal"]),
                str(item.quantity),
                f"{item.unit_price:.2f}",
                f"{item.taxable_amount:.2f}",
                f"{item.gst_rate:.2f}%",
                f"{item.cgst_amount:.2f}",
                f"{item.sgst_amount:.2f}",
                f"{item.igst_amount:.2f}",
                f"{item.taxable_amount + item.cgst_amount + item.sgst_amount + item.igst_amount:.2f}",
            ])

        column_widths = [
            36 * mm, 10 * mm, 18 * mm, 21 * mm,
            13 * mm, 18 * mm, 18 * mm, 18 * mm, 21 * mm,
        ]

    else:
        table_data = [[
            "Product",
            "Qty",
            "Rate",
            "Total",
        ]]

        for item in sale.items.all():
            table_data.append([
                Paragraph(item.product.name, styles["Normal"]),
                str(item.quantity),
                f"{item.unit_price:.2f}",
                f"{item.line_total:.2f}",
            ])

        column_widths = [
            90 * mm, 20 * mm, 35 * mm, 35 * mm,
        ]

    invoice_table = Table(
        table_data,
        colWidths=column_widths,
        repeatRows=1,
    )

    invoice_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#263B55")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    story.append(invoice_table)
    story.append(Spacer(1, 15))

    # TOTALS
    totals_data = [
        ["Subtotal", f"Rs. {sale.subtotal:.2f}"],
        ["Discount", f"Rs. {sale.discount_amount:.2f}"],
    ]

    if company.gst_enabled:
        totals_data.extend([
            ["Taxable Amount", f"Rs. {sale.taxable_amount:.2f}"],
            ["CGST", f"Rs. {sale.cgst_amount:.2f}"],
            ["SGST", f"Rs. {sale.sgst_amount:.2f}"],
            ["IGST", f"Rs. {sale.igst_amount:.2f}"],
        ])

    totals_data.extend([
        ["Grand Total", f"Rs. {sale.grand_total:.2f}"],
        ["Paid Amount", f"Rs. {sale.paid_amount:.2f}"],
        ["Balance Due", f"Rs. {sale.balance_due:.2f}"],
    ])

    totals_table = Table(
        totals_data,
        colWidths=[45 * mm, 40 * mm],
        hAlign="RIGHT",
    )

    totals_table.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEABOVE", (0, -3), (-1, -3), 1, colors.black),
        ("FONTNAME", (0, -3), (-1, -3), "Helvetica-Bold"),
    ]))

    story.append(totals_table)
    story.append(Spacer(1, 20))

    story.append(Paragraph(
        "Thank you for your business!",
        styles["Normal"],
    ))

    document.build(story)

    return response






@api_view(["POST"])
@permission_classes([IsAuthenticated, IsActiveCompanyOwner])
def bulk_upload_products(request):
    import re
    from decimal import Decimal, InvalidOperation
    from openpyxl import load_workbook
    from django.db import transaction
    from rest_framework import serializers

    company = get_company(request)
    excel_file = request.FILES.get("file")

    if not excel_file:
        return Response(
            {"error": "Please upload an Excel file."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not excel_file.name.lower().endswith(".xlsx"):
        return Response(
            {"error": "Only .xlsx files are supported."},
            status=status.HTTP_400_BAD_REQUEST
        )

    workbook = None

    def normalize(value):
        if value is None:
            return ""
        return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())

    def get_size(value):
        if value is None:
            return None

        value = str(value).strip().lower()

        if re.fullmatch(r"\d+(\.\d+)?\s*(ml|g|kg|l)", value):
            return value.replace(" ", "")

        return None

    try:
        workbook = load_workbook(
            excel_file,
            read_only=True,
            data_only=True
        )

        sheet = workbook.active
        rows = sheet.iter_rows(values_only=True)

        header_rows = []

        for _ in range(15):
            row = next(rows, None)
            if row is None:
                break
            header_rows.append(row)

        name_col = None
        category_col = None
        size_col = None
        selling_col = None
        purchase_col = None
        name_header_row = None
        size_columns = {}

        for row_index, row in enumerate(header_rows):
            for col_index, value in enumerate(row):
                header = normalize(value)

                if header in (
                    "name", "productname", "itemname", "product"
                ):
                    name_col = col_index
                    name_header_row = row_index

                elif header in ("category", "categoryname"):
                    category_col = col_index

                elif header == "size":
                    size_col = col_index

                elif header in (
                    "sellingprice", "saleprice", "mrp",
                    "maximumretailprice", "price"
                ):
                    selling_col = col_index

                elif header in (
                    "purchaseprice", "costprice", "buyingprice"
                ):
                    purchase_col = col_index

                detected_size = get_size(value)

                if detected_size:
                    size_columns[col_index] = detected_size

        if name_col is None:
            return Response(
                {"error": "Product name column not found."},
                status=status.HTTP_400_BAD_REQUEST
            )

        long_format = size_col is not None and selling_col is not None
        wide_format = bool(size_columns)

        if not long_format and not wide_format:
            return Response(
                {
                    "error": (
                        "Could not detect product size and price columns."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Correctly continue after detected header rows.
        start_row = max(
            name_header_row or 0,
            max(
                (
                    i for i, row in enumerate(header_rows)
                    if any(get_size(v) for v in row)
                ),
                default=0
            )
        ) + 1

        remaining_skip = max(0, start_row - len(header_rows))

        for _ in range(remaining_skip):
            next(rows, None)

        # --------------------------------------------------
        # FETCH EXISTING DATA ONCE
        # --------------------------------------------------

        categories = list(
            Category.objects.filter(company=company)
        )

        category_map = {
            category.name.strip().casefold(): category
            for category in categories
        }

        used_prefixes = {
            category.prefix for category in categories
        }

        existing_products = list(
            Product.objects.filter(company=company).only(
                "id", "name", "size", "category_id", "code"
            )
        )

        existing_product_keys = {
            (
                product.category_id,
                product.name.strip().casefold(),
                (product.size or "").strip().casefold()
            )
            for product in existing_products
        }

        # Track next product code per category.
        next_code_numbers = {}

        for category in categories:
            prefix = category.prefix

            numbers = []

            for product in existing_products:
                code = product.code or ""

                if code.startswith(prefix):
                    suffix = code[len(prefix):]

                    if suffix.isdigit():
                        numbers.append(int(suffix))

            next_code_numbers[category.id] = (
                max(numbers, default=0) + 1
            )

        created_count = 0
        skipped_count = 0
        errors = []

        pending_products = []

        # Track Excel duplicates also.
        seen_excel_keys = set()

        # --------------------------------------------------
        # PROCESS EXCEL DATA
        # --------------------------------------------------

        from itertools import chain

        data_rows = chain(header_rows[start_row:], rows)

        with transaction.atomic():

            for row_number, row in enumerate(
                data_rows,
                start=start_row + 1
            ):

                name = (
                    row[name_col]
                    if name_col < len(row)
                    else None
                )

                if not name or not str(name).strip():
                    continue

                name = str(name).strip()

                category_name = (
                    row[category_col]
                    if category_col is not None
                    and category_col < len(row)
                    and row[category_col]
                    else request.data.get("category_name", "General")
                )

                category_name = (
                    str(category_name).strip() or "General"
                )

                category_key = category_name.casefold()

                # --------------------------------------------------
                # CATEGORY MAPPING
                # --------------------------------------------------

                category = category_map.get(category_key)

                if category is None:

                    prefix_base = re.sub(
                        r"[^A-Z]",
                        "",
                        category_name.upper()
                    )[:3] or "CAT"

                    prefix = prefix_base
                    counter = 1

                    while prefix in used_prefixes:
                        counter += 1
                        prefix = f"{prefix_base}{counter}"

                    category = Category.objects.create(
                        company=company,
                        name=category_name,
                        prefix=prefix
                    )

                    category_map[category_key] = category
                    used_prefixes.add(prefix)
                    next_code_numbers[category.id] = 1

                # --------------------------------------------------
                # SIZE AND PRICE ENTRIES
                # --------------------------------------------------

                if long_format:

                    entries = [(
                        row[size_col]
                        if size_col < len(row)
                        else None,

                        row[selling_col]
                        if selling_col < len(row)
                        else None,

                        row[purchase_col]
                        if purchase_col is not None
                        and purchase_col < len(row)
                        else 0
                    )]

                else:

                    entries = [
                        (
                            size,
                            row[column],
                            0
                        )
                        for column, size in size_columns.items()
                        if column < len(row)
                        and row[column] is not None
                        and row[column] != ""
                    ]

                for size, price, purchase_price in entries:

                    try:
                        size = str(size or "").strip()

                        if not size:
                            raise ValueError("Size is required.")

                        if price is None or str(price).strip() == "":
                            raise ValueError(
                                "Selling price is required."
                            )

                        price = Decimal(str(price))
                        purchase_price = Decimal(
                            str(purchase_price or 0)
                        )

                        if not price.is_finite() or not purchase_price.is_finite():
                            raise ValueError("Invalid price value.")

                        if price < 0 or purchase_price < 0:
                            raise ValueError(
                                "Prices cannot be negative."
                            )

                        if (
                            price.as_tuple().exponent < -2
                            or purchase_price.as_tuple().exponent < -2
                        ):
                            raise ValueError(
                                "Prices cannot have more than 2 decimal places."
                            )

                        if price > Decimal("9999999999.99"):
                            raise ValueError("Selling price is too large.")

                        if purchase_price > Decimal("9999999999.99"):
                            raise ValueError("Purchase price is too large.")

                        product_key = (
                            category.id,
                            name.casefold(),
                            size.casefold()
                        )

                        # Existing or repeated Excel product.
                        if (
                            product_key in existing_product_keys
                            or product_key in seen_excel_keys
                        ):
                            skipped_count += 1
                            continue

                        # --------------------------------------------------
                        # SERIALIZER VALIDATION
                        # --------------------------------------------------

                        serializer = ProductSerializer(
                            data={
                                "name": name,
                                "category": category.id,
                                "size": size,
                                "selling_price": price,
                                "purchase_price": purchase_price
                            },
                            context={
                                "request": request,
                                "company": company
                            }
                        )

                        if not serializer.is_valid():

                            errors.append({
                                "row": row_number,
                                "product": name,
                                "size": size,
                                "error": serializer.errors
                            })

                            continue

                        # --------------------------------------------------
                        # PRODUCT CODE GENERATION
                        # --------------------------------------------------

                        prefix = category.prefix

                        next_number = next_code_numbers.get(
                            category.id,
                            1
                        )

                        product_code = (
                            f"{prefix}{next_number:03d}"
                        )

                        next_code_numbers[category.id] = (
                            next_number + 1
                        )

                        product = Product(
                            company=company,
                            category=category,
                            name=name,
                            size=size,
                            selling_price=price,
                            purchase_price=purchase_price,
                            code=product_code
                        )

                        # Explicit company/category validation.
                        if product.category.company_id != company.id:
                            raise ValueError(
                                "Invalid category for this company."
                            )

                        pending_products.append(product)

                        existing_product_keys.add(product_key)
                        seen_excel_keys.add(product_key)

                    except (
                        ValueError,
                        InvalidOperation,
                        TypeError
                    ) as error:

                        errors.append({
                            "row": row_number,
                            "product": name,
                            "size": str(size),
                            "error": str(error)
                        })

            # --------------------------------------------------
            # BATCH INSERT
            # --------------------------------------------------

            batch_size = 50

            for index in range(
                0,
                len(pending_products),
                batch_size
            ):

                batch = pending_products[
                    index:index + batch_size
                ]

                Product.objects.bulk_create(
                    batch,
                    batch_size=batch_size
                )

                created_count += len(batch)

        return Response({
            "message": "Bulk upload completed.",
            "created": created_count,
            "skipped": skipped_count,
            "failed": len(errors),
            "errors": errors
        }, status=status.HTTP_200_OK)

    except Exception as error:

        return Response(
            {"error": str(error)},
            status=status.HTTP_400_BAD_REQUEST
        )

    finally:

        if workbook:
            workbook.close()
