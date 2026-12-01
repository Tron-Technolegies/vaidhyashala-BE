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
from .models import AccessoryCategory
from accounts.models import Company
from .models import ExpenseCategory

def health_check(request):
    return JsonResponse({"status": "ok"})

from django.http import JsonResponse
from .models import Material, MaterialPurchase, Product, StitchingOrder, Accessory, AccessorySale, PhysicalUnit, Payment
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


@transaction.atomic
def sync_product_units(product, stock_data):

    product = Product.objects.select_for_update().get(
        id=product.id,
        company_id=product.company_id
    )

    units = product.units.filter(
        company_id=product.company_id
    )

    # Validate stock data

    if isinstance(stock_data, str):

        try:
            stock_data = json.loads(stock_data)

        except (ValueError, TypeError):
            raise ValidationError({
                "error": "Invalid stock data."
            })

    if not isinstance(stock_data, list):
        raise ValidationError({
            "error": "Stock data must be a list."
        })

    normalized_groups = []
    seen_sizes = {}

    total_requested = 0

    for group in stock_data:

        if not isinstance(group, dict):
            raise ValidationError({
                "error": "Invalid stock group."
            })

        raw_size = group.get("size")

        size_str = (
            raw_size.strip()
            if isinstance(raw_size, str)
            else ""
        ) or "Free Size"

        if len(size_str) > 20:
            raise ValidationError({
                "error": "Size cannot exceed 20 characters."
            })

        qty = serializers.IntegerField(
            min_value=0,
            max_value=MAX_PRODUCT_STOCK
        ).run_validation(group.get("qty", 0))

        total_requested += qty

        if total_requested > MAX_PRODUCT_STOCK:
            raise ValidationError({
                "error": (
                    f"Maximum {MAX_PRODUCT_STOCK} "
                    "units are allowed per product."
                )
            })

        orig_size = group.get("original_size")

        if isinstance(orig_size, str):
            orig_size = orig_size.strip() or "Free Size"
        else:
            orig_size = None

        if size_str in seen_sizes:

            seen_sizes[size_str]["qty"] += qty

        else:

            entry = {
                "size": size_str,
                "qty": qty,
                "original_size": orig_size
            }

            seen_sizes[size_str] = entry
            normalized_groups.append(entry)

    # Lock existing units

    list(
        units.select_for_update().order_by("id")
    )

    # Protect active and future reservations

    reserved_unit_ids = set(
        RentalItem.objects.filter(
            company_id=product.company_id,
            product=product,
            booking__company_id=product.company_id,
            booking__is_returned=False,
            booking__status__in=[
                "PRE_BOOKED",
                "READY_FOR_PICKUP",
                "ACTIVE",
                "OVERDUE",
            ]
        ).exclude(
            unit_id__isnull=True
        ).values_list(
            "unit_id",
            flat=True
        )
    )

    removable_units = units.filter(
        status="available"
    ).exclude(
        id__in=reserved_unit_ids
    )

    # Handle size renaming

    def rename_size(old_size, new_size):

        affected = units.filter(size=old_size)

        if affected.exclude(
            id__in=removable_units.values("id")
        ).exists():

            raise ValidationError({
                "error": (
                    f"Cannot change size {old_size}. "
                    "Some units are reserved or unavailable."
                )
            })

        affected.update(size=new_size)

    for group in normalized_groups:

        orig = group.get("original_size")
        new_size = group["size"]

        if orig and orig != new_size:
            rename_size(orig, new_size)

    existing_sizes = list(
        units.values_list(
            "size",
            flat=True
        ).distinct()
    )

    if len(existing_sizes) == 1 and len(normalized_groups) == 1:

        old_size = existing_sizes[0]
        new_size = normalized_groups[0]["size"]

        if old_size != new_size:
            rename_size(old_size, new_size)

    # Generate next unit number

    existing_uids = list(
        units.values_list("unit_id", flat=True)
    )

    max_num = 0

    for uid in existing_uids:

        match = re.search(r"-(\d+)$", uid)

        if match:
            max_num = max(
                max_num,
                int(match.group(1))
            )

    if max_num == 0:
        max_num = units.count()

    # Add or reduce physical units

    for group in normalized_groups:

        target_size = group["size"]
        target_qty = group["qty"]

        current_count = units.filter(
            size=target_size
        ).count()

        if target_qty > current_count:

            needed = target_qty - current_count

            for _ in range(needed):

                max_num += 1

                candidate_id = (
                    f"{product.code}-{max_num:02d}"
                )

                while PhysicalUnit.objects.filter(
                    company_id=product.company_id,
                    unit_id=candidate_id
                ).exists():

                    max_num += 1

                    candidate_id = (
                        f"{product.code}-{max_num:02d}"
                    )

                PhysicalUnit.objects.create(
                    company_id=product.company_id,
                    product=product,
                    unit_id=candidate_id,
                    size=target_size,
                    status="available"
                )

        elif target_qty < current_count:

            excess = current_count - target_qty

            available_units = removable_units.filter(
                size=target_size
            ).order_by("-id")

            if available_units.count() < excess:

                raise ValidationError({
                    "error": (
                        f"Cannot reduce stock for size "
                        f"{target_size}. Some units are "
                        "reserved, rented or unavailable."
                    )
                })

            for unit in list(available_units[:excess]):
                unit.delete()

    # Protect removed sizes

    incoming_size_names = {
        group["size"]
        for group in normalized_groups
    }

    removed_size_units = units.exclude(
        size__in=incoming_size_names
    )

    if removed_size_units.exclude(
        id__in=removable_units.values("id")
    ).exists():

        raise ValidationError({
            "error": (
                "Cannot remove sizes containing reserved "
                "or unavailable units."
            )
        })

    removed_size_units.delete()

    # Save variants

    product.size_variants = [
        {
            "size": group["size"],
            "qty": group["qty"]
        }
        for group in normalized_groups
    ]

    product.save(update_fields=["size_variants"])



class CustomerDetailsSerializer(serializers.Serializer):
    
    name = serializers.CharField(
        max_length=255,
        allow_blank=False
    )

    phone = serializers.RegexField(
        regex=r"^\+?[0-9]{7,15}$",
        max_length=15,
        error_messages={
            "invalid": "Enter a valid phone number."
        }
    )

    email = serializers.EmailField(
        required=False,
        allow_blank=True,
        allow_null=True,
        default=""
    )


class AccessoryCustomerSerializer(serializers.Serializer):

    customer_name = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default=""
    )

    customer_phone = serializers.RegexField(
        regex=r"^\+?[0-9]{7,15}$",
        max_length=20,
        required=False,
        allow_blank=True,
        allow_null=True,
        default="",
        error_messages={
            "invalid": "Enter a valid phone number."
        }
    )

    customer_email = serializers.EmailField(
        required=False,
        allow_blank=True,
        allow_null=True,
        default=""
    )

    customer_address = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        default=""
    )

class RentalProductSerializer(serializers.Serializer):
    
    name = serializers.CharField(
        max_length=255
    )

    category_id = serializers.IntegerField(
        min_value=1
    )

    colour = serializers.CharField(
        max_length=50
    )

    description = serializers.CharField(
        required=False,
        allow_blank=True,
        default=""
    )

    rental_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00")
    )

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_rental_item(request):

    data = request.data

    serializer = RentalProductSerializer(
        data=data
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    validated_data = serializer.validated_data

    # Validate category

    try:

        category = Category.objects.get(
            id=validated_data["category_id"],
            company=request.company
        )

    except Category.DoesNotExist:

        return JsonResponse({
            "error": "Invalid category"
        }, status=400)

    # Validate image

    image = request.FILES.get("image")

    if image is not None:

        image = validate_and_clean_image(image)

    # Create product

    item = Product.objects.create(
        company=request.company,
        name=validated_data["name"],
        category=category,
        colour=validated_data["colour"],
        description=validated_data.get(
            "description", ""
        ),
        rental_price=validated_data["rental_price"],
        image=image
    )

    # Create physical units

    if "stock_data" in data:

        stock_data = data.get("stock_data")

    else:

        stock_data = [
            {
                "size": data.get("size") or "Free Size",
                "qty": data.get("total_stock", 1)
            }
        ]

    sync_product_units(
        item,
        stock_data
    )

    item.refresh_from_db()

    return JsonResponse({

        "message": "Item created",

        "id": item.id,

        "code": item.code,

        "total_stock": item.total_stock,

        "available_stock": item.available_stock,

        "stock_data": item.get_stock_data(),

        "image_url": (
            item.image.url
            if item.image
            else None
        )

    })

#  GET ALL
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_rental_items(request):
    if request.method == "GET":
        from .models import RentalBooking, Alteration
        items = Product.objects.filter(
                company=request.company
            ).select_related("category")

        data = []
        for item in items:
            stock_data = item.get_stock_data()
            data.append({
                "id": item.id,
                "code": item.code,
                "name": item.name,
                "category": item.category.name,
                "category_id": item.category.id,
                "size": ", ".join(dict.fromkeys(s["size"] for s in stock_data)),
                "colour": item.colour,
                "description": item.description,
                "rental_price": float(item.rental_price),
                "total_stock": item.total_stock,
                "available_stock": item.available_stock,
                "condition": "ready" if item.is_available else "out_of_stock",
                "is_available": item.is_available,
                "times_rented": item.total_rented_times,
                "image_url": item.image.url if item.image else None,
                "stock_data": stock_data,
                "has_rented": item.units.filter(company=request.company,status="rented").exists(),
                "has_prebooked": RentalBooking.objects.filter(company=request.company,items__company=request.company,items__product=item,status="PRE_BOOKED").exists(),
                "has_returned": RentalBooking.objects.filter(company=request.company,items__company=request.company,items__product=item,status="RETURNED").exists(),
                "has_alteration": Alteration.objects.filter(company=request.company,product=item,status__in=["PENDING", "IN_PROGRESS"]).exists(),
            })

        return JsonResponse(data, safe=False)

# GET SINGLE ITEM
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_rental_item(request, item_id):
    try:
        item = Product.objects.get(
            id=item_id,
            company=request.company
        )
    except Product.DoesNotExist:
        return JsonResponse({"error": "Item not found"}, status=404)

    stock_data = item.get_stock_data()
    data = {
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "category": item.category.name,
        "category_id": item.category.id,
        "size": ", ".join(dict.fromkeys(s["size"] for s in stock_data)),
        "colour": item.colour,
        "description": item.description,
        "rental_price": float(item.rental_price),
        "total_stock": item.total_stock,
        "available_stock": item.available_stock,
        "condition": "ready" if item.is_available else "out_of_stock",
        "is_available": item.is_available,
        "times_rented": item.total_rented_times,
        "image_url": item.image.url if item.image else None,
        "stock_data": stock_data,
    }

    return JsonResponse(data)

#  UPDATE
@api_view(["PUT", "PATCH", "POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_rental_item(request, item_id):

    data = request.data

    # Get company product

    try:

        item = Product.objects.select_for_update().get(
            id=item_id,
            company=request.company
        )

    except Product.DoesNotExist:

        return JsonResponse({
            "error": "Item not found"
        }, status=404)

    # Validate input fields

    serializer = RentalProductSerializer(
        data=data,
        partial=True
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    validated_data = serializer.validated_data

    # Validate category

    if "category_id" in validated_data:

        try:

            category = Category.objects.get(
                id=validated_data["category_id"],
                company=request.company
            )

        except Category.DoesNotExist:

            return JsonResponse({
                "error": "Invalid category"
            }, status=400)

        item.category = category

    # Update product details

    item.name = validated_data.get(
        "name", item.name
    )

    item.colour = validated_data.get(
        "colour", item.colour
    )

    item.description = validated_data.get(
        "description", item.description
    )

    item.rental_price = validated_data.get(
        "rental_price", item.rental_price
    )

    # Update image

    image = request.FILES.get("image")

    if image is not None:

        item.image = validate_and_clean_image(image)

    item.save()

    # Update stock configuration

    if "stock_data" in data:

        sync_product_units(
            item,
            data.get("stock_data")
        )

    elif "total_stock" in data or "size" in data:

        sync_product_units(
            item,
            [
                {
                    "size": data.get("size") or "Free Size",

                    "qty": data.get(
                        "total_stock",
                        item.total_stock
                    )
                }
            ]
        )

    item.refresh_from_db()

    stock_data_result = item.get_stock_data()

    return JsonResponse({

        "message": "Item updated successfully",

        "id": item.id,

        "code": item.code,

        "name": item.name,

        "category": item.category.name,

        "category_id": item.category.id,

        "size": ", ".join(
            dict.fromkeys(
                s["size"]
                for s in stock_data_result
            )
        ),

        "colour": item.colour,

        "description": item.description,

        "rental_price": float(item.rental_price),

        "total_stock": item.total_stock,

        "available_stock": item.available_stock,

        "condition": (
            "ready"
            if item.is_available
            else "out_of_stock"
        ),

        "is_available": item.is_available,

        "times_rented": item.total_rented_times,

        "image_url": (
            item.image.url
            if item.image
            else None
        ),

        "stock_data": stock_data_result,

    })
    
# DELETE
@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_rental_item(request, item_id):

    try:

        item = Product.objects.select_for_update().get(
            id=item_id,
            company=request.company
        )

    except Product.DoesNotExist:

        return JsonResponse({
            "error": "Item not found"
        }, status=404)

    list(
        item.units.filter(
            company=request.company
        ).select_for_update().order_by("id")
    )

    has_rental_history = RentalItem.objects.filter(
        company=request.company,
        product=item
    ).exists()

    has_alterations = Alteration.objects.filter(
        company=request.company,
        product=item
    ).exists()

    if has_rental_history or has_alterations:

        return JsonResponse({
            "error": (
                "Cannot delete this product because "
                "it has rental or alteration history."
            )
        }, status=400)

    item.delete()

    return JsonResponse({
        "message": "Item deleted successfully"
    })
    


from .models import RentalBooking, RentalItem, Product, Customer, Alteration, AlterationType
from django.http import JsonResponse
import json


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_item_by_code(request, code):
    if request.method != "GET":
        return JsonResponse({"error": "Invalid method"}, status=405)

    try:
        item = Product.objects.get(
            code=code,
            company=request.company
        )
    except Product.DoesNotExist:
        return JsonResponse({"error": "Item not found"}, status=404)

    return JsonResponse({
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "category": item.category.name,
        "available_stock": item.available_stock,
        "is_available": item.is_available  #  useful
    })


def validate_positive_id(value, field_name, required=True):
    
    if value is None or value == "":

        if not required:
            return None

        raise ValidationError({
            "error": f"{field_name} is required."
        })

    try:

        return serializers.IntegerField(
            min_value=1,
            max_value=9223372036854775807
        ).run_validation(value)

    except ValidationError:

        raise ValidationError({
            "error": f"Invalid {field_name}."
        })



def get_reserved_unit_ids(
    company,
    rental_date,
    return_date,
    exclude_booking_id=None
):

    items = RentalItem.objects.filter(
        company=company,
        product__company=company,
        unit__company=company,
        booking__company=company,
        booking__is_returned=False,

        booking__status__in=[
            "PRE_BOOKED",
            "READY_FOR_PICKUP",
            "ACTIVE",
            "OVERDUE"
        ],

        booking__rental_date__lte=return_date,
        booking__return_date__gte=rental_date,

        unit__isnull=False
    )

    if exclude_booking_id is not None:

        items = items.exclude(
            booking_id=exclude_booking_id
        )

    return items.values_list(
        "unit_id",
        flat=True
    ).distinct()


def get_available_rental_units(
    company,
    product,
    rental_date,
    return_date
):

    today = timezone.localdate()

    reserved_ids = get_reserved_unit_ids(
        company,
        rental_date,
        return_date
    )

    units = PhysicalUnit.objects.filter(
        company=company,
        product=product
    )

    eligible = Q(status="available")

    # Allow future bookings for currently rented units
    # only when their existing rental ends before
    # the requested rental date.

    if rental_date > today:

        expected_returns = RentalItem.objects.filter(
            company=company,
            product=product,
            unit__company=company,
            booking__company=company,
            booking__status="ACTIVE",
            booking__is_returned=False,
            booking__return_date__gte=today,
            booking__return_date__lt=rental_date
        ).values_list("unit_id", flat=True)

        eligible |= Q(
            status="rented",
            id__in=expected_returns
        )

    return units.filter(
        eligible
    ).exclude(
        id__in=reserved_ids
    ).order_by("id")

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_rental_order(request):

    if request.method == "POST":

        data = request.data

        # CUSTOMER VALIDATION

        customer_serializer = CustomerDetailsSerializer(
            data=data
        )

        customer_serializer.is_valid(
            raise_exception=True
        )

        customer_data = customer_serializer.validated_data

        # ITEMS VALIDATION

        items_data = data.get("items", [])

        if not items_data:

            if data.get("item_id"):

                items_data = [
                    {
                        "product_id": data.get("item_id"),
                        "unit_id": data.get("unit_id"),
                    }
                ]

            else:

                return JsonResponse(
                    {"error": "No items provided"},
                    status=400
                )

        if not isinstance(items_data, list):

            return JsonResponse(
                {"error": "Items must be a list."},
                status=400
            )

        for item_data in items_data:

            if not isinstance(item_data, dict):

                return JsonResponse(
                    {"error": "Invalid item data."},
                    status=400
                )

            item_data["product_id"] = validate_positive_id(
                item_data.get("product_id"),
                "product_id"
            )

            item_data["unit_id"] = validate_positive_id(
                item_data.get("unit_id"),
                "unit_id",
                required=False
            )

        # PRODUCT VALIDATION

        for item_data in items_data:

            try:

                Product.objects.get(
                    id=item_data.get("product_id"),
                    company=request.company
                )

            except Product.DoesNotExist:

                return JsonResponse(
                    {"error": "Product not found"},
                    status=404
                )

        try:

            # AMOUNT VALIDATION

            rental_amount = serializers.DecimalField(
                max_digits=10,
                decimal_places=2,
                min_value=Decimal("0")
            ).run_validation(
                data.get("rental_amount", 0)
            )

            security_deposit = serializers.DecimalField(
                max_digits=10,
                decimal_places=2,
                min_value=Decimal("0")
            ).run_validation(
                data.get("security_deposit", 0)
            )

            # RENTAL DATE VALIDATION

            r_date = serializers.DateField().run_validation(
                data.get("rental_date")
            )

            ret_date = serializers.DateField().run_validation(
                data.get("return_date")
            )

            today = timezone.localdate()

            if r_date < today:

                return JsonResponse(
                    {
                        "error":
                        "Rental date cannot be in the past."
                    },
                    status=400
                )

            if ret_date < r_date:

                return JsonResponse(
                    {
                        "error":
                        "Return date cannot be before rental date."
                    },
                    status=400
                )

            # GET OR CREATE CUSTOMER

            customer, _ = Customer.objects.get_or_create(
                company=request.company,
                phone=customer_data["phone"],
                defaults={
                    "name": customer_data["name"],
                    "email": customer_data.get("email") or "",
                }
            )

            # COUPON VALIDATION

            coupon_id = validate_positive_id(
                data.get("coupon_id"),
                "coupon_id",
                required=False
            )

            coupon = None

            discount_amount = Decimal("0.00")

            if coupon_id:

                try:

                    coupon = Coupon.objects.select_for_update().get(
                        id=coupon_id,
                        company=request.company
                    )

                except Coupon.DoesNotExist:

                    raise ValueError("Invalid coupon")

                is_valid, msg = coupon.is_valid(
                    rental_amount
                )

                if not is_valid:

                    raise ValueError(msg)

                discount_amount = coupon.calculate_discount(
                    rental_amount
                ).quantize(
                    Decimal("0.01")
                )

                coupon.used_count += 1

                coupon.save(
                    update_fields=["used_count"]
                )

            # BOOKING TYPE

            booking_type = serializers.ChoiceField(
                choices=RentalBooking.BOOKING_TYPE_CHOICES
            ).run_validation(
                data.get("booking_type", "IMMEDIATE")
            )

            if r_date > today:

                booking_type = "PRE_BOOKING"

            status = (
                "PRE_BOOKED"
                if booking_type == "PRE_BOOKING"
                else "ACTIVE"
            )

            # CREATE RENTAL BOOKING

            booking = RentalBooking.objects.create(
                company=request.company,
                customer=customer,
                rental_date=r_date,
                return_date=ret_date,
                booking_type=booking_type,
                status=status,
                rental_amount=rental_amount,
                discount_amount=discount_amount,
                coupon=coupon,
                security_deposit=security_deposit,
                collected_at=(
                    timezone.now()
                    if status == "ACTIVE"
                    else None
                )
            )

            # PAYMENT DETAILS

            payments_data = data.get("payments", [])

            if not payments_data and data.get("advance_paid"):

                payments_data = [
                    {
                        "amount": data.get("advance_paid"),
                        "method": data.get(
                            "payment_method",
                            "CASH"
                        ),
                        "reference": data.get(
                            "payment_reference",
                            ""
                        ),
                    }
                ]

            payable_amount = rental_amount - discount_amount

            payments_data = validate_payment_batch(
                payments_data,
                payable_amount
            )

            for p in payments_data:

                if p["amount"] > 0:

                    Payment.objects.create(
                        company=request.company,
                        amount=p["amount"],
                        payment_method=p["method"],
                        payment_type="INCOME",
                        transaction_reference=p["reference"],
                        rental_booking=booking
                    )

            # SECURITY DEPOSIT

            if booking.security_deposit > 0:

                Payment.objects.create(
                    company=request.company,
                    amount=booking.security_deposit,
                    payment_method=(
                        payments_data[0].get("method", "CASH")
                        if payments_data
                        else "CASH"
                    ),
                    payment_type="INCOME",
                    expense_category="deposit",
                    notes=(
                        f"Security deposit collected "
                        f"for Booking #{booking.id}"
                    ),
                    rental_booking=booking
                )

            # RENTAL ITEMS & DATE-BASED AVAILABILITY

            for item_data in items_data:

                product = Product.objects.get(
                    id=item_data.get("product_id"),
                    company=request.company
                )

                unit_id = item_data.get("unit_id")

                # Lock physical units to prevent concurrent bookings

                units = PhysicalUnit.objects.select_for_update().filter(
                    company=request.company,
                    product=product
                ).order_by("id")

                if unit_id is not None:

                    units = units.filter(
                        id=unit_id
                    )

                locked_ids = list(
                    units.values_list(
                        "id",
                        flat=True
                    )
                )

                # Check availability for selected rental dates

                unit = get_available_rental_units(
                    request.company,
                    product,
                    r_date,
                    ret_date
                ).filter(
                    id__in=locked_ids
                ).first()

                if unit is None:

                    raise ValueError(
                        f"No available unit for {product.name} "
                        f"during the selected rental dates."
                    )

                # CREATE RENTAL ITEM

                RentalItem.objects.create(
                    company=request.company,
                    booking=booking,
                    product=product,
                    unit=unit
                )

                # Update physical status only for active rentals

                if status == "ACTIVE":

                    unit.status = "rented"

                    unit.save(
                        update_fields=["status"]
                    )

            # ALTERATIONS

            alterations_data = data.get(
                "alterations",
                []
            )

            for alt_data in alterations_data:

                product = Product.objects.get(
                    id=alt_data["product_id"],
                    company=request.company
                )

                if not booking.items.filter(
                    company=request.company,
                    product=product
                ).exists():

                    raise ValueError(
                        "Alteration product is not in this booking"
                    )

                exp_date_str = alt_data.get(
                    "expected_completion_date"
                )

                exp_date = (
                    datetime.strptime(
                        exp_date_str,
                        "%Y-%m-%d"
                    ).date()
                    if exp_date_str
                    else None
                )

                alt_type = None

                if alt_data.get("alteration_type_id"):

                    alt_type = AlterationType.objects.get(
                        id=alt_data["alteration_type_id"],
                        company=request.company
                    )

                Alteration.objects.create(
                    company=request.company,
                    booking=booking,
                    product=product,
                    alteration_type=alt_type,
                    alteration_area=alt_data.get(
                        "alteration_area"
                    ),
                    restore_after_return=alt_data.get(
                        "restore_after_return",
                        False
                    ),
                    notes=alt_data.get("notes", ""),
                    expected_completion_date=exp_date,
                    status="PENDING"
                )

        except Exception as e:

            transaction.set_rollback(True)

            return JsonResponse(
                {"error": str(e)},
                status=400
            )

        return JsonResponse(
            {
                "message": "Order created",
                "order_id": booking.id,
            }
        )
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_rental_orders(request):
    if request.method == "GET":
        today = date.today()
        orders = RentalBooking.objects.filter(
                company=request.company,
                customer__company=request.company
            ).select_related(
                "customer",
                "coupon"
            ).order_by("-rental_date")

        data = []
        for o in orders:
            items = []
            for i in o.items.filter(
                company=request.company,
                product__company=request.company
            ).select_related("product", "unit"):

                items.append({
                    "product_id": i.product.id,
                    "product_name": i.product.name,
                    "product_code": i.product.code,

                    "unit_id": (
                        i.unit.unit_id
                        if i.unit and i.unit.company_id == request.company.id
                        else None
                    ),

                    "unit_status": (
                        i.unit.status
                        if i.unit and i.unit.company_id == request.company.id
                        else None
                    ),
                })
                        
            # Use first item for top-level display if needed (backward compatibility)
            first_item = items[0] if items else {}
            
            data.append({
                "id": o.id,
                "order_code": f"RNT-{o.id:04d}",
                "customer_name": o.customer.name,
                "customer_phone": o.customer.phone,
                "items": items,
                "item_name": first_item.get("product_name"),
                "item_code": first_item.get("product_code"),
                "unit_id": first_item.get("unit_id"),
                "unit_status": first_item.get("unit_status"),
                "rental_date": o.rental_date,
                "return_date": o.return_date,
                "rental_amount": float(o.rental_amount),
                "discount_amount": float(o.discount_amount),
                "coupon_code": (
                    o.coupon.code
                    if o.coupon and o.coupon.company_id == request.company.id
                    else None
                ),
                "advance_paid": float(o.advance_paid),
                "due_amount": float(o.due_amount),
                "security_deposit": float(o.security_deposit),
                "deposit_status": o.deposit_status,
                "refunded_amount": float(o.refunded_amount),
                "deducted_amount": float(o.deducted_amount),
                "damage_notes": o.damage_notes,
                "cancellation_reason": o.cancellation_reason,
                    "cancelled_at": (
                        o.cancelled_at.isoformat()
                        if o.cancelled_at
                        else None
                    ),
                "is_returned": o.is_returned,
                "collected_at": o.collected_at.isoformat() if o.collected_at else None,
                "returned_at": o.returned_at.isoformat() if o.returned_at else None,
                "booking_type": o.booking_type,
                "booking_date": o.booking_date.isoformat() if o.booking_date else None,
                "status": "OVERDUE" if o.status == 'ACTIVE' and not o.is_returned and o.return_date < today else o.status,
                "alterations_count": o.alterations.filter(
                    company=request.company
                ).count(),

                "payments": [
                    {
                        "id": p.id,
                        "amount": float(p.amount),
                        "payment_type": p.payment_type,
                        "expense_category": p.expense_category,
                        "notes": p.notes,
                        "method": p.payment_method,
                        "reference": p.transaction_reference,
                        "date": p.created_at.isoformat()
                    }
                    for p in o.payments.filter(
                        company=request.company
                    )
                ]
            })

        return JsonResponse(data, safe=False)

    
@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def return_rental_order(request, order_id):

    data = request.data

    try:

        order = RentalBooking.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except RentalBooking.DoesNotExist:

        return JsonResponse({
            "error": "Order not found"
        }, status=404)

    if order.is_returned:

        return JsonResponse({
            "error": "Item already returned"
        }, status=400)

    if order.status not in ["ACTIVE", "OVERDUE"]:

        return JsonResponse({
            "error": "Only active rentals can be returned"
        }, status=400)

    # Validate amounts

    amount_field = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    )

    collected = amount_field.run_validation(
        data.get("collected_amount", 0)
    )

    deducted = amount_field.run_validation(
        data.get("deducted_amount", 0)
    )

    refunded = amount_field.run_validation(
        data.get(
            "refunded_amount",
            order.security_deposit - deducted
        )
    )

    # Prevent rental overpayment

    balance = max(
        Decimal("0"),
        order.due_amount
    )

    if collected > balance:

        return JsonResponse({
            "error": "Collected amount exceeds rental balance.",
            "due_amount": float(balance)
        }, status=400)

    # Validate security deposit

    if deducted > order.security_deposit:

        return JsonResponse({
            "error": "Deduction exceeds security deposit."
        }, status=400)

    if deducted + refunded != order.security_deposit:

        return JsonResponse({
            "error": (
                "Refund and deduction must equal "
                "the security deposit."
            )
        }, status=400)

    # Validate payment methods

    method_field = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    )

    payment_method = method_field.run_validation(
        data.get("payment_method", "CASH")
    )

    refund_method = method_field.run_validation(
        data.get("refund_method", "CASH")
    )

    notes = data.get("damage_notes", "")

    # Record remaining rental payment

    if collected > 0:

        Payment.objects.create(
            company=request.company,
            amount=collected,
            payment_method=payment_method,
            payment_type="INCOME",
            expense_category="rental",
            transaction_reference=data.get(
                "payment_reference", ""
            ),
            notes="Collected upon return",
            rental_booking=order
        )

    # Record damage deduction separately

    if deducted > 0:

        Payment.objects.create(
            company=request.company,
            amount=deducted,
            payment_method="CASH",
            payment_type="INCOME",
            expense_category="damage",
            notes=(
                f"Damage deduction for Rental #{order.id}. "
                f"Notes: {notes}"
            ),
            rental_booking=order
        )

    # Record refunded deposit

    if refunded > 0:

        Payment.objects.create(
            company=request.company,
            amount=refunded,
            payment_method=refund_method,
            payment_type="REFUND",
            expense_category="deposit",
            transaction_reference=data.get(
                "refund_reference", ""
            ),
            notes="Security deposit refunded",
            rental_booking=order
        )

    # Update deposit status

    order.deducted_amount = deducted
    order.refunded_amount = refunded
    order.damage_notes = notes

    if deducted > 0 and refunded > 0:

        order.deposit_status = "partially_refunded"

    elif deducted > 0:

        order.deposit_status = "deducted"

    else:

        order.deposit_status = "refunded"

    # Update rental and physical unit status

    order.mark_as_returned()

    first_item = order.items.filter(
        company=request.company,
        product__company=request.company
    ).first()

    return JsonResponse({
        "message": "Item returned successfully",

        "available_stock": (
            first_item.product.available_stock
            if first_item else 0
        ),

        "due_amount": float(order.due_amount),

        "refunded_amount": float(refunded),

        "deducted_amount": float(deducted)
    })
    
from django.views.decorators.csrf import csrf_exempt

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def check_item_availability(request):

    data = request.data
    item_id = validate_positive_id(
        data.get("item_id"),
        "item_id"
    )
    rental_date = serializers.DateField().run_validation(
        data.get("rental_date")
    )
    return_date = serializers.DateField().run_validation(
        data.get("return_date")
    )
    if rental_date < timezone.localdate():
        return JsonResponse({
            "error": "Rental date cannot be in the past."
        }, status=400)
    if return_date < rental_date:
        return JsonResponse({
            "error": "Invalid rental or return date."
        }, status=400)
    try:
        item = Product.objects.get(
            id=item_id,
            company=request.company
        )
    except Product.DoesNotExist:

        return JsonResponse({
            "error": "Item not found"
        }, status=404)
    units = PhysicalUnit.objects.filter(
        company=request.company,
        product=item
    )
    reserved_ids = get_reserved_unit_ids(
        request.company,
        rental_date,
        return_date
    )
    booked_count = units.filter(
        id__in=reserved_ids
    ).count()
    available_quantity = get_available_rental_units(
        request.company,
        item,
        rental_date,
        return_date
    ).count()
    return JsonResponse({
        "item_id": item.id,
        "total_stock": units.count(),
        "booked": booked_count,
        "available_quantity": available_quantity,
        "available": available_quantity > 0,
        "can_book": available_quantity > 0

    })
    

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_item_history(request, item_id):
    try:
        item = Product.objects.get(
            id=item_id,
            company=request.company
        )
    except Product.DoesNotExist:
        return JsonResponse({"error": "Item not found"}, status=404)

    orders = RentalBooking.objects.filter(
                company=request.company,
                customer__company=request.company,
                items__company=request.company,
                items__product=item
            ).select_related(
                "customer"
            ).distinct().order_by("-rental_date")

    history = []
    for order in orders:
        history.append({
            "order_id": order.id,
            "customer_name": order.customer.name,
            "phone": order.customer.phone,
            "rental_date": order.rental_date,
            "return_date": order.return_date,
            "is_returned": order.is_returned,
            "status": (
                    "OVERDUE"
                    if order.status == "ACTIVE"
                    and not order.is_returned
                    and order.return_date < timezone.localdate()
                    else order.status
                ),
            "rental_amount": float(order.rental_amount),
            "advance_paid": float(order.advance_paid),
            "due_amount": float(order.due_amount)
        })

    data = {
        "item_id": item.id,
        "name": item.name,
        "total_stock": item.total_stock,
        "available_stock": item.available_stock,
        "condition": "ready" if item.is_available else "out_of_stock",
        "total_rented_times": item.total_rented_times,
        "history": history
    }

    return JsonResponse(data)



from django.core.mail import send_mail
from django.conf import settings
from django.utils.timezone import now
from datetime import timedelta
from django.http import JsonResponse

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def check_and_send_reminders(request):

    if not getattr(settings, "ENABLE_EMAIL_REMINDERS", False):
        return JsonResponse(
            {
                "error": "Email reminders are temporarily disabled. Please use WhatsApp reminders."
            },
            status=503
        )

    today = now().date()
    tomorrow = today + timedelta(days=1)

    # Get relevant orders (due soon OR overdue)
    orders = RentalBooking.objects.filter(
        company=request.company,
        customer__company=request.company,
        status__in=["ACTIVE", "OVERDUE"],
        is_returned=False,
        return_date__lte=tomorrow
    ).select_related("customer")

    reminder_list = []

    for order in orders:
        first_item = order.items.filter(
            company=request.company,
            product__company=request.company
        ).first()

        item_name = first_item.product.name if first_item else ""

        #  Skip if no email
        if not order.customer.email:
            continue
        if order.return_date < today:
            #  OVERDUE MESSAGE
            subject = "Overdue Reminder"
            message = f"""
Hi {order.customer.name},

The item {item_name} was due on {order.return_date}.

It is now overdue by {(today - order.return_date).days} day(s).

Please return it as soon as possible.

Thank you!
"""
        else:
            #  NORMAL REMINDER
            subject = "Return Reminder"
            message = f"""
Hi {order.customer.name},

This is a reminder to return the item:
"{item_name}"

Return Date: {order.return_date}

Thank you!
"""

        # SEND EMAIL
        send_mail(
            subject,
            message,
            settings.EMAIL_HOST_USER,
            [order.customer.email],
            fail_silently=False,
        )

        # Track sent reminder
        reminder_list.append({
            "order_id": order.id,
            "customer": order.customer.name,
            "email": order.customer.email,
            "type": "overdue" if order.return_date < today else "normal"
        })

        # Mark as sent (Temporarily commented out as field doesn't exist)
        # order.reminder_sent = True
        # order.save()

    return JsonResponse({
        "total_reminders_sent": len(reminder_list),
        "details": reminder_list
    })




from django.utils.timezone import now

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_overdue_items(request):
    today = now().date()
    tomorrow = today + timedelta(days=1)

    # Get overdue AND upcoming orders
    orders = RentalBooking.objects.filter(
        company=request.company,
        customer__company=request.company,
        status__in=["ACTIVE", "OVERDUE"],
        is_returned=False,
        return_date__lte=tomorrow
    ).select_related(
        "customer"
    ).order_by("return_date")

    data = []

    for order in orders:
        is_overdue = order.return_date < today
        overdue_days = (today - order.return_date).days if is_overdue else 0
        first_item = order.items.filter(
            company=request.company,
            product__company=request.company
        ).first()

        data.append({
            "order_id": order.id,
            "customer_name": order.customer.name,
            "phone": order.customer.phone,
            "email": order.customer.email,
            "item_name": first_item.product.name if first_item else "",
            "return_date": order.return_date,
            "is_overdue": is_overdue,
            "overdue_days": overdue_days,
            "status": "Overdue" if is_overdue else "Upcoming"
        })

    return JsonResponse({
        "total_overdue": len([d for d in data if d['is_overdue']]),
        "total_upcoming": len([d for d in data if not d['is_overdue']]),
        "overdue_items": data
    })


import json
@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def create_category(request):

    company = request.company

    name = request.data.get("name")
    prefix = request.data.get("prefix")

    if not isinstance(name, str) or not isinstance(prefix, str):
        return JsonResponse({
            "error": "Name and prefix are required."
        }, status=400)

    name = name.strip()
    prefix = prefix.strip().upper()

    if not name or not prefix or len(name) > 100 or len(prefix) > 10:
        return JsonResponse({
            "error": "Invalid name or prefix."
        }, status=400)

    try:
        category = Category.objects.create(
            company=company,
            name=name,
            prefix=prefix
        )
    except IntegrityError:
        return JsonResponse({
            "error": "Category name or prefix already exists."
        }, status=400)

    return JsonResponse({
        "message": "Category created",
        "id": category.id
    }, status=201)

from .models import Category
from django.http import JsonResponse

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_categories(request):

    categories = Category.objects.filter(
        company=request.company
    ).order_by("id")

    data = list(categories.values(
        "id",
        "name",
        "prefix"
    ))

    return JsonResponse(data, safe=False)

@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
def delete_category(request, category_id):

    try:
        category = Category.objects.get(
            id=category_id,
            company=request.company
        )

    except Category.DoesNotExist:
        return JsonResponse({
            "error": "Category not found"
        }, status=404)

    if Product.objects.filter(category=category).exists():
        return JsonResponse({
            "error": "Cannot delete a category containing products."
        }, status=400)

    try:
        category.delete()

    except (ProtectedError, IntegrityError):
        return JsonResponse({
            "error": "Category is currently in use."
        }, status=400)

    return JsonResponse({
        "message": "Category deleted"
    })

@api_view(["PUT"])
@permission_classes([IsActiveCompanyOwner])
def update_category(request, category_id):

    try:
        category = Category.objects.get(
            id=category_id,
            company=request.company
        )

    except Category.DoesNotExist:
        return JsonResponse({
            "error": "Category not found"
        }, status=404)

    name = request.data.get("name", category.name)
    prefix = request.data.get("prefix", category.prefix)

    if not isinstance(name, str) or not isinstance(prefix, str):
        return JsonResponse({
            "error": "Invalid name or prefix."
        }, status=400)

    category.name = name.strip()
    category.prefix = prefix.strip().upper()

    if (
        not category.name
        or not category.prefix
        or len(category.name) > 100
        or len(category.prefix) > 10
    ):
        return JsonResponse({
            "error": "Invalid name or prefix."
        }, status=400)

    try:
        category.save()

    except IntegrityError:
        return JsonResponse({
            "error": "Category name or prefix already exists."
        }, status=400)

    return JsonResponse({
        "message": "Category updated successfully",
        "id": category.id,
        "name": category.name,
        "prefix": category.prefix
    })


class MaterialSerializer(serializers.ModelSerializer):
    
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        default=""
    )

    price_per_meter = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00")
    )

    total_stock = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        default=Decimal("0.00")
    )

    available_stock = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        default=Decimal("0.00")
    )

    class Meta:
        model = Material

        fields = [
            "name",
            "description",
            "colour",
            "price_per_meter",
            "total_stock",
            "available_stock",
        ]

    def validate(self, data):

        total_stock = data.get(
            "total_stock",
            getattr(self.instance, "total_stock", Decimal("0"))
        )

        available_stock = data.get(
            "available_stock",
            getattr(self.instance, "available_stock", Decimal("0"))
        )

        if available_stock > total_stock:

            raise serializers.ValidationError({
                "available_stock":
                    "Available stock cannot exceed total stock."
            })

        return data

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_material(request):

    serializer = MaterialSerializer(
        data=request.data
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    material = serializer.save(
        company=request.company
    )

    return JsonResponse({
        "message": "Material created",
        "id": material.id,
        "code": material.code
    })

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_materials(request):
    if request.method == "GET":
        materials = Material.objects.filter(
                company=request.company
            )

        data = []
        for m in materials:
            data.append({
                "id": m.id,
                "name": m.name,
                "code": m.code,
                "description": m.description,
                "colour": m.colour,
                "price_per_meter": float(m.price_per_meter),
                "total_stock": float(m.total_stock),
                "available_stock": float(m.available_stock),
                "image_url": m.image.url if m.image else None
            })

        return JsonResponse(data, safe=False)

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_material(request, material_id):
    try:
        m = Material.objects.get(
            id=material_id,
            company=request.company
        )
    except Material.DoesNotExist:
        return JsonResponse({"error": "Material not found"}, status=404)

    return JsonResponse({
        "id": m.id,
        "name": m.name,
        "code": m.code,
        "description": m.description,
        "price_per_meter": float(m.price_per_meter),
        "colour": m.colour,
        "total_stock": float(m.total_stock),
        "available_stock": float(m.available_stock),
        "image_url": m.image.url if m.image else None
    })

@api_view(["PUT"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_material(request, material_id):

    try:

        material = Material.objects.select_for_update().get(
            id=material_id,
            company=request.company
        )

    except Material.DoesNotExist:

        return JsonResponse({
            "error": "Material not found"
        }, status=404)

    serializer = MaterialSerializer(
        material,
        data=request.data,
        partial=True
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    serializer.save()

    return JsonResponse({
        "message": "Material updated"
    })
@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_material(request, material_id):

    try:

        material = Material.objects.select_for_update().get(
            id=material_id,
            company=request.company
        )

    except Material.DoesNotExist:

        return JsonResponse({
            "error": "Material not found"
        }, status=404)

    has_purchases = MaterialPurchase.objects.filter(
        material=material
    ).exists()

    has_stitching_orders = StitchingOrder.objects.filter(
        material=material
    ).exists()

    if has_purchases or has_stitching_orders:

        return JsonResponse({
            "error": "Cannot delete material with purchase or stitching history."
        }, status=400)

    material.delete()

    return JsonResponse({
        "message": "Material deleted successfully"
    })

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_material_purchase(request):

    data = request.data
    material_id = validate_positive_id(
            data.get("material_id"),
            "material_id"
        )

    try:

        material = Material.objects.select_for_update().get(
            id=material_id,
            company=request.company
        )

    except Material.DoesNotExist:

        return JsonResponse({
            "error": "Material not found"
        }, status=404)

    except (ValueError, TypeError):

        return JsonResponse({
            "error": "Invalid material ID"
        }, status=400)

    quantity = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01")
    ).run_validation(data.get("quantity"))

    cost_per_unit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00")
    ).run_validation(data.get("cost_per_unit"))

    max_value = Decimal("99999999.99")

    if (
        quantity * cost_per_unit > max_value
        or material.total_stock + quantity > max_value
        or material.available_stock + quantity > max_value
    ):
        return JsonResponse({
            "error": "Purchase amount or stock exceeds allowed limit"
        }, status=400)

    purchase = MaterialPurchase.objects.create(
        company=request.company,
        material=material,
        quantity=quantity,
        cost_per_unit=cost_per_unit
    )

    purchase.refresh_from_db()

    # Record purchase expense

    Payment.objects.create(
        company=request.company,
        amount=purchase.total_cost,
        payment_method="CASH",
        payment_type="EXPENSE",
        expense_category="purchase",
        notes=(
            f"Material purchase: "
            f"{material.name} x {purchase.quantity}"
        )
    )

    material.refresh_from_db()

    return JsonResponse({
        "message": "Purchase recorded",
        "purchase_id": purchase.id,
        "new_available_stock": float(
            material.available_stock
        )
    })


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_purchases(request):
    if request.method == "GET":
        purchases = MaterialPurchase.objects.filter(
            company=request.company,
            material__company=request.company
        ).select_related("material")

        data = []
        for p in purchases:
            data.append({
                "id": p.id,
                "material": p.material.name,
                "quantity": float(p.quantity),
                "cost_per_unit": float(p.cost_per_unit),
                "total_cost": float(p.total_cost),
                "purchase_date": p.purchase_date
            })

        return JsonResponse(data, safe=False)


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_purchase(request, purchase_id):
    try:
        p = MaterialPurchase.objects.get(
            id=purchase_id,
            company=request.company,
            material__company=request.company
        )
    except MaterialPurchase.DoesNotExist:
        return JsonResponse({"error": "Purchase not found"}, status=404)

    return JsonResponse({
        "id": p.id,
        "material": p.material.name,
        "quantity": float(p.quantity),
        "cost_per_unit": float(p.cost_per_unit),
        "total_cost": float(p.total_cost),
        "purchase_date": p.purchase_date
    })


@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_stitching_order(request):

    data = request.data
    customer_serializer = CustomerDetailsSerializer(
        data=data
    )

    customer_serializer.is_valid(
        raise_exception=True
    )

    customer_data = customer_serializer.validated_data

    material_used = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    ).run_validation(data.get("material_used", 0))

    total_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    ).run_validation(data.get("total_amount", 0))

    order_date = serializers.DateField().run_validation(
        data.get("order_date")
    )

    delivery_date = serializers.DateField().run_validation(
        data.get("delivery_date")
    )

    if delivery_date < order_date:

        return JsonResponse({
            "error": "Invalid delivery date"
        }, status=400)

    # Material (optional)

    material = None

    material_id = validate_positive_id(
        data.get("material_id"),
        "material_id",
        required=False
    )

    if material_id is not None:
        try:

            material = Material.objects.select_for_update().get(
                id=material_id,
                company=request.company
            )

        except Material.DoesNotExist:

            return JsonResponse({
                "error": "Material not found"
            }, status=404)

        if material.available_stock < material_used:

            return JsonResponse({
                "error": "Not enough material"
            }, status=400)

    # Coupon validation

    coupon_id = validate_positive_id(
        data.get("coupon_id"),
        "coupon_id",
        required=False
    )
    coupon = None
    discount_amount = Decimal("0.00")
    if coupon_id:
        try:
          coupon = Coupon.objects.select_for_update().get(
                id=coupon_id,
                company=request.company
            )
        except Coupon.DoesNotExist:
            return JsonResponse({
                "error": "Invalid coupon"
            }, status=400)
        is_valid, msg = coupon.is_valid(total_amount)
        if not is_valid:
            return JsonResponse({
                "error": msg
            }, status=400)
        discount_amount = coupon.calculate_discount(total_amount)
    if coupon_id:
        try:
            coupon = Coupon.objects.select_for_update().get(
                id=coupon_id,
                company=request.company
            )
        except Coupon.DoesNotExist:
            return JsonResponse({
                "error": "Invalid coupon"
            }, status=400)
        is_valid, msg = coupon.is_valid(total_amount)
        if not is_valid:
            return JsonResponse({
                "error": msg
            }, status=400)
        discount_amount = coupon.calculate_discount(
            total_amount
        )

    # Get or create company customer

    customer, _ = Customer.objects.get_or_create(
        company=request.company,
        phone=customer_data["phone"],
        defaults={
            "name": customer_data["name"],
            "email": customer_data.get("email") or "",
        }
    )
    # Create stitching order

    order = StitchingOrder.objects.create(
        company=request.company,
        customer=customer,
        material=material,
        outfit_type=data.get("outfit_type"),
        material_used=material_used,
        measurements_taken=data.get(
            "measurements_taken", False
        ),
        order_date=order_date,
        delivery_date=delivery_date,
        total_amount=total_amount,
        discount_amount=discount_amount,
        coupon=coupon
    )

    if coupon:
        coupon.used_count += 1
        coupon.save(update_fields=["used_count"])

    # Payments
    payments_data = data.get("payments", [])

    if not payments_data and data.get("advance_payment"):

        payments_data = [{
            "amount": data.get("advance_payment"),
            "method": data.get("payment_method", "CASH"),
            "reference": data.get("payment_reference", "")
        }]

    payable_amount = total_amount - discount_amount

    payments_data = validate_payment_batch(
        payments_data,
        payable_amount
    )

    for p in payments_data:

        if p["amount"] > 0:

            Payment.objects.create(
                company=request.company,
                amount=p["amount"],
                payment_method=p["method"],
                payment_type="INCOME",
                expense_category="stitching",
                transaction_reference=p["reference"],
                stitching_order=order
            )
    # Reduce material stock

    if material:

        material.available_stock -= material_used

        material.save()

    return JsonResponse({
        "message": "Stitching order created",
        "order_id": order.id
    })
    


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_stitching_orders(request):
    if request.method == "GET":
        orders = StitchingOrder.objects.filter(
            company=request.company,
            customer__company=request.company
        ).select_related(
            "customer",
            "material",
            "coupon"
        )

        data = []
        for o in orders:
            data.append({
                "id": o.id,
                "customer": o.customer.name,
                "phone": o.customer.phone,
                "material": (
                        o.material.name
                        if o.material and o.material.company_id == request.company.id
                        else None
                    ),
                "outfit_type": o.outfit_type,
                "material_used": float(o.material_used),
                "status": o.status,
                "payments": [
                            {
                                "id": p.id,
                                "amount": float(p.amount),
                                "method": p.payment_method,
                                "reference": p.transaction_reference,
                                "date": p.created_at.isoformat()
                            }
                            for p in o.payments.filter(
                                company=request.company
                            )
                        ],
                "delivery_date": o.delivery_date,
                "total_amount": float(o.total_amount),
                "discount_amount": float(o.discount_amount),
                "coupon_code": (
                    o.coupon.code
                    if o.coupon and o.coupon.company_id == request.company.id
                    else None
                ),
                "due_amount": float(o.due_amount)
            })

        return JsonResponse(data, safe=False)
    
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_stitching_order(request, order_id):
    try:
        o = StitchingOrder.objects.get(
            id=order_id,
            company=request.company,
            customer__company=request.company
        )
    except StitchingOrder.DoesNotExist:
        return JsonResponse({"error": "Order not found"}, status=404)

    return JsonResponse({
        "id": o.id,
        "customer": o.customer.name,
        "phone": o.customer.phone,
        "material": (
                o.material.name
                if o.material and o.material.company_id == request.company.id
                else None
            ),
        "outfit_type": o.outfit_type,
        "material_used": float(o.material_used),
        "status": o.status,
        "payments": [
            {
                "id": p.id,
                "amount": float(p.amount),
                "method": p.payment_method,
                "reference": p.transaction_reference,
                "date": p.created_at.isoformat()
            }
            for p in o.payments.filter(
                company=request.company
            )
        ],
        "delivery_date": o.delivery_date,
        "total_amount": float(o.total_amount),
        "discount_amount": float(o.discount_amount),
        "coupon_code": (
            o.coupon.code
            if o.coupon and o.coupon.company_id == request.company.id
            else None
        ),
       "advance_payment": float(o.advance_payment),
       "due_amount": float(o.due_amount),
    })

@api_view(["PUT"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_stitching_status(request, order_id):

    try:
        order = StitchingOrder.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except StitchingOrder.DoesNotExist:
        return JsonResponse({
            "error": "Order not found"
        }, status=404)

    new_status = request.data.get("status")

    if (
        not isinstance(new_status, str)
        or new_status not in dict(StitchingOrder.STATUS_CHOICES)
    ):
        return JsonResponse({
            "error": "Invalid stitching status"
        }, status=400)

    # Allowed status transitions
    allowed_transitions = {
        "pending": "in_progress",
        "in_progress": "ready",
        "ready": "delivered",
    }

    # Handle repeated requests safely
    if order.status == new_status:
        return JsonResponse({
            "message": "Order already has this status",
            "status": order.status
        })

    # Prevent skipping or reversing statuses
    if allowed_transitions.get(order.status) != new_status:
        return JsonResponse({
            "error": (
                f"Cannot change status from "
                f"{order.status} to {new_status}"
            )
        }, status=400)

    order.status = new_status
    order.save(update_fields=["status"])

    return JsonResponse({
        "message": "Status updated successfully",
        "status": order.status
    })

@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_stitching_order(request, order_id):

    try:

        order = StitchingOrder.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except StitchingOrder.DoesNotExist:

        return JsonResponse({
            "error": "Order not found"
        }, status=404)

    # Protect payment history

    if order.payments.exists():

        return JsonResponse({
            "error": "Cannot delete an order with payment history."
        }, status=400)

    # Only pending orders can be deleted

    if order.status != "pending":

        return JsonResponse({
            "error": "Only pending stitching orders can be deleted."
        }, status=400)

    # Restore reserved material stock

    if order.material_id and order.material_used > 0:

        material = Material.objects.select_for_update().get(
            id=order.material_id,
            company=request.company
        )
        restored_stock = (
            material.available_stock + order.material_used
        )

        if restored_stock > material.total_stock:

            return JsonResponse({
                "error": "Stock inconsistency detected. Please verify material stock."
            }, status=400)

        material.available_stock = restored_stock

        material.save(
            update_fields=["available_stock"]
        )

    order.delete()

    return JsonResponse({
        "message": "Order deleted and material stock restored."
    })
@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def collect_stitching_payment(request, order_id):

    data = request.data

    try:

        order = StitchingOrder.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except StitchingOrder.DoesNotExist:

        return JsonResponse({
            "error": "Order not found"
        }, status=404)

    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01")
    ).run_validation(data.get("amount"))

    method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    ).run_validation(data.get("payment_method", "CASH"))

    if order.due_amount <= 0:
    
        return JsonResponse({
            "error": "No outstanding balance."
        }, status=400)

    if amount > order.due_amount:

        return JsonResponse({
            "error": "Payment exceeds outstanding balance.",
            "due_amount": float(order.due_amount)
        }, status=400)

    Payment.objects.create(
        company=request.company,
        amount=amount,
        payment_method=method,
        payment_type="INCOME",
        notes="Additional payment for stitching order",
        stitching_order=order
    )

    return JsonResponse({
        "message": "Payment recorded successfully",
        "due_amount": float(order.due_amount),
        "advance_payment": float(order.advance_payment)
    })
    

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_material_by_code(request, code):
    if request.method != "GET":
        return JsonResponse({"error": "Invalid method"}, status=405)

    try:
        material = Material.objects.get(
            code=code,
            company=request.company
        )
    except Material.DoesNotExist:
        return JsonResponse({"error": "Material not found"}, status=404)

    return JsonResponse({
        "id": material.id,
        "code": material.code,
        "name": material.name,
        "colour": material.colour,
        "price_per_meter": float(material.price_per_meter),
        "available_stock": float(material.available_stock),
        "total_stock": float(material.total_stock)
    })

# --- ACCESSORIES ---


class AccessorySerializer(serializers.Serializer):
    
    name = serializers.CharField(
        max_length=255
    )

    category = serializers.CharField(
        max_length=100,
        default="Formal"
    )

    description = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        default=""
    )

    price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00")
    )

    stock = serializers.IntegerField(
        min_value=0,
        max_value=2147483647,
        default=0
    )


DEFAULT_ACCESSORY_CATEGORIES = [
    "Formal",
    "Casual",
    "Jewelry",
    "Essentials",
    "Other",
]


def get_company_accessory_categories(company):

    custom_categories = AccessoryCategory.objects.filter(
        company=company
    ).values_list("name", flat=True)

    existing_categories = Accessory.objects.filter(
        company=company
    ).values_list("category", flat=True).distinct()

    categories = {}

    for name in [
        *DEFAULT_ACCESSORY_CATEGORIES,
        *custom_categories,
        *existing_categories,
    ]:

        if name and name.strip():

            normalized_name = name.strip()

            categories.setdefault(
                normalized_name.casefold(),
                normalized_name
            )

    return sorted(
        categories.values(),
        key=str.casefold
    )


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_accessory_categories(request):

    categories = get_company_accessory_categories(
        request.company
    )

    return JsonResponse(
        [{"name": name} for name in categories],
        safe=False
    )


@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_accessory_category(request):

    serializer = serializers.CharField(
        max_length=100,
        allow_blank=False,
        trim_whitespace=True
    )

    name = serializer.run_validation(
        request.data.get("name")
    )

    # Normalize extra spaces
    name = " ".join(name.split())

    # Prevent concurrent duplicate creation
    Company.objects.select_for_update().get(
        pk=request.company.pk
    )

    existing_categories = get_company_accessory_categories(
        request.company
    )

    for category in existing_categories:

        if category.casefold() == name.casefold():

            return JsonResponse({
                "message": "Category already exists",
                "name": category
            }, status=200)

    category = AccessoryCategory.objects.create(
        company=request.company,
        name=name
    )

    return JsonResponse({
        "message": "Category created successfully",
        "id": category.id,
        "name": category.name
    }, status=201)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_accessory(request):

    serializer = AccessorySerializer(
        data=request.data
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    validated_data = serializer.validated_data

    # Validate uploaded image

    image = request.FILES.get("image")

    if image is not None:

        image = validate_and_clean_image(image)

    # Create accessory

    accessory = Accessory.objects.create(
        company=request.company,
        **validated_data,
        image=image
    )

    return JsonResponse({

        "message": "Accessory created",

        "id": accessory.id,

        "code": accessory.code,

        "name": accessory.name,

        "category": accessory.category,

        "price": float(accessory.price),

        "stock": accessory.stock,

        "image_url": (
            accessory.image.url
            if accessory.image
            else None
        )

    }, status=201)


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_accessories(request):
    if request.method == "GET":
        accessories = Accessory.objects.filter(
            company=request.company
        ).order_by("-id")
        data = []
        for acc in accessories:
            data.append({
                "id": acc.id,
                "code": acc.code,
                "name": acc.name,
                "category": acc.category,
                "description": acc.description,
                "price": float(acc.price),
                "stock": acc.stock,
                "image_url": acc.image.url if acc.image else None
            })
        return JsonResponse(data, safe=False)

@api_view(["POST", "PUT"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_accessory(request, accessory_id):

    # Get company accessory

    try:

        accessory = Accessory.objects.select_for_update().get(
            id=accessory_id,
            company=request.company
        )

    except Accessory.DoesNotExist:

        return JsonResponse({
            "error": "Accessory not found"
        }, status=404)

    # Validate input

    serializer = AccessorySerializer(
        data=request.data,
        partial=True
    )

    if not serializer.is_valid():

        return JsonResponse({
            "error": str(
                next(iter(serializer.errors.values()))[0]
            )
        }, status=400)

    validated_data = serializer.validated_data

    # Update accessory details

    for field, value in validated_data.items():

        setattr(
            accessory,
            field,
            value
        )

    # Update image

    image = request.FILES.get("image")

    if image is not None:

        accessory.image = validate_and_clean_image(
            image
        )

    accessory.save()

    return JsonResponse({

        "message": "Accessory updated",

        "id": accessory.id,

        "code": accessory.code,

        "name": accessory.name,

        "category": accessory.category,

        "price": float(accessory.price),

        "stock": accessory.stock,

        "image_url": (
            accessory.image.url
            if accessory.image
            else None
        )

    })
@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_accessory(request, accessory_id):

    try:

        accessory = Accessory.objects.select_for_update().get(
            id=accessory_id,
            company=request.company
        )

    except Accessory.DoesNotExist:

        return JsonResponse({
            "error": "Accessory not found"
        }, status=404)

    if AccessorySale.objects.filter(
        accessory=accessory
    ).exists():

        return JsonResponse({
            "error": "Cannot delete accessory with existing sales history."
        }, status=400)

    accessory.delete()

    return JsonResponse({
        "message": "Accessory deleted successfully"
    })

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_accessory_sale(request):
    
    data = request.data
    customer_serializer = AccessoryCustomerSerializer(
        data=data
    )

    customer_serializer.is_valid(
        raise_exception=True
    )

    customer_data = customer_serializer.validated_data
    accessory_id = validate_positive_id(
        data.get("accessory_id"),
        "accessory_id"
    )
    try:

        accessory = Accessory.objects.select_for_update().get(
            id=accessory_id,
            company=request.company
        )

    except Accessory.DoesNotExist:

        return JsonResponse({
            "error": "Accessory not found"
        }, status=404)

    qty = serializers.IntegerField(
        min_value=1
    ).run_validation(data.get("quantity", 1))

    if accessory.stock < qty:

        return JsonResponse({
            "error": "Not enough stock available"
        }, status=400)

    discount_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    ).run_validation(data.get("discount") or 0)

    subtotal = qty * accessory.price

    # Coupon validation

    coupon_id = validate_positive_id(
            data.get("coupon_id"),
            "coupon_id",
            required=False
        )
    coupon = None

    if coupon_id:

        try:

            coupon = Coupon.objects.select_for_update().get(
                id=coupon_id,
                company=request.company
            )
        except Coupon.DoesNotExist:
            return JsonResponse({"error": "Invalid coupon"}, status=400)
        is_valid, msg = coupon.is_valid(subtotal)
        if not is_valid:
            return JsonResponse({"error": msg}, status=400)
        discount_amount += coupon.calculate_discount(subtotal)
    discount_amount = discount_amount.quantize(
        Decimal("0.01")
    )
    if discount_amount > subtotal:
        return JsonResponse({
            "error": "Discount cannot exceed the subtotal."
        }, status=400)

    total_price = subtotal - discount_amount
    sale = AccessorySale.objects.create(
        company=request.company,
        accessory=accessory,
        customer_name=(customer_data.get("customer_name")or "Walk-in Customer"),
        customer_phone=(customer_data.get("customer_phone") or ""),
        customer_email=(customer_data.get("customer_email") or ""),
        customer_address=(customer_data.get("customer_address") or ""),
        quantity=qty,discount_amount=discount_amount,coupon=coupon,total_price=total_price
    )

    if coupon:

        coupon.used_count += 1
        coupon.save()

    # Record payments
    payments_data = validate_payment_batch(
        data.get("payments", []),
        total_price
    )

    for p in payments_data:

        if p["amount"] > 0:

            Payment.objects.create(
                company=request.company,
                amount=p["amount"],
                payment_method=p["method"],
                payment_type="INCOME",
                expense_category="accessory",
                transaction_reference=p["reference"],
                accessory_sale=sale
            )

    # Existing full cash payment fallback

    accessory.refresh_from_db()

    return JsonResponse({
        "message": "Sale recorded",
        "sale_id": sale.id,
        "new_stock": accessory.stock
    })

@api_view(["POST", "PUT"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_accessory_sale(request, sale_id):

    data = request.data
    customer_serializer = AccessoryCustomerSerializer(data=data,partial=True)
    customer_serializer.is_valid(raise_exception=True)
    customer_data = customer_serializer.validated_data
    try:

        sale = AccessorySale.objects.select_for_update().get(
            id=sale_id,
            company=request.company,
            accessory__company=request.company
        )

    except AccessorySale.DoesNotExist:

        return JsonResponse({"error": "Sale record not found"}, status=404)
    try:
        # Payment history must not be replaced

        if data.get("payments"):
            raise ValueError(
                "Use the payment recording API to add payments."
            )
        # Preserve original product price

        original_subtotal = (sale.total_price + sale.discount_amount)
        original_unit_price = (original_subtotal / Decimal(sale.quantity))
        # Update customer details
        sale.customer_name = (customer_data.get("customer_name",sale.customer_name) or "Walk-in Customer")
        sale.customer_phone = customer_data.get("customer_phone",sale.customer_phone)
        sale.customer_email = customer_data.get("customer_email",sale.customer_email)
        sale.customer_address = customer_data.get("customer_address",sale.customer_address)

        # Validate quantity

        sale.quantity = serializers.IntegerField(
            min_value=1
        ).run_validation(
            data.get("quantity", sale.quantity)
        )

        # Validate discount

        sale.discount_amount = serializers.DecimalField(
            max_digits=10,
            decimal_places=2,
            min_value=Decimal("0")
        ).run_validation(
            data.get(
                "discount",
                data.get(
                    "discount_amount",
                    sale.discount_amount
                )
            )
        )

        # Calculate total on backend

        subtotal = (
            original_unit_price * sale.quantity
        ).quantize(Decimal("0.01"))

        if sale.discount_amount > subtotal:

            raise ValueError(
                "Discount cannot exceed subtotal."
            )

        sale.total_price = (
            subtotal - sale.discount_amount
        ).quantize(Decimal("0.01"))

        # Calculate existing payments

        existing_payments = sale.payments.filter(
            company=request.company
        )

        income = existing_payments.filter(
            payment_type="INCOME"
        ).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")

        refunds = existing_payments.filter(
            payment_type="REFUND"
        ).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")

        paid_amount = income - refunds

        if paid_amount > sale.total_price:

            raise ValueError(
                "Sale total cannot be less than "
                "the amount already paid."
            )

        # Save sale and update stock using model logic

        sale.save()

        return JsonResponse({
            "message": "Sale updated successfully",
            "sale_id": sale.id,
            "total_price": float(sale.total_price),
            "discount_amount": float(sale.discount_amount),
            "paid_amount": float(paid_amount),
            "due_amount": float(
                sale.total_price - paid_amount
            )
        })

    except Exception as e:

        transaction.set_rollback(True)

        return JsonResponse({
            "error": str(e)
        }, status=400)
@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_accessory_sale(request, sale_id):

    try:

        sale = AccessorySale.objects.select_for_update().get(
            id=sale_id,
            company=request.company,
            accessory__company=request.company
        )
        if sale.payments.exists():
    
            return JsonResponse({
                "error": "Cannot delete a sale with payment history."
            }, status=400)

        sale.delete()

        return JsonResponse({
            "message": "Sale record deleted and stock restored"
        })

    except AccessorySale.DoesNotExist:

        return JsonResponse({
            "error": "Sale record not found"
        }, status=404)

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_accessory_sales(request):

    sales = AccessorySale.objects.filter(
        company=request.company,
        accessory__company=request.company
    ).select_related("accessory").order_by("-id")

    data = []

    for s in sales:

        payments = list(
            s.payments.filter(company=request.company)
        )

        income = sum(
            (p.amount for p in payments
             if p.payment_type == "INCOME"),
            Decimal("0.00")
        )

        refunds = sum(
            (p.amount for p in payments
             if p.payment_type == "REFUND"),
            Decimal("0.00")
        )

        paid_amount = income - refunds

        due_amount = s.total_price - paid_amount

        data.append({
            "id": s.id,
            "accessory_id": s.accessory.id,
            "accessory_name": s.accessory.name,

            "customer_name": s.customer_name,
            "customer_phone": s.customer_phone,
            "customer_email": s.customer_email,
            "customer_address": s.customer_address,

            "quantity": s.quantity,

            "subtotal": float(
                s.total_price + s.discount_amount
            ),

            "discount": float(s.discount_amount),
            "discount_amount": float(s.discount_amount),

            "total_price": float(s.total_price),

            "paid_amount": float(paid_amount),
            "due_amount": float(due_amount),

            "payments": [
                {
                    "id": p.id,
                    "amount": float(p.amount),
                    "method": p.payment_method,
                    "payment_type": p.payment_type,
                    "reference": p.transaction_reference,
                    "date": p.created_at.isoformat()
                }
                for p in payments
            ],

            "date": (
                s.sale_date.isoformat()
                if s.sale_date else ""
            )
        })

    return JsonResponse(data, safe=False)


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_item_units(request, item_id):

    product = Product.objects.filter(
        id=item_id,
        company=request.company
    ).first()

    if not product:
        return JsonResponse({
            "error": "Item not found"
        }, status=404)

    rental_date = request.query_params.get("rental_date")
    return_date = request.query_params.get("return_date")

    if rental_date or return_date:

        rental_date = serializers.DateField().run_validation(
            rental_date
        )

        return_date = serializers.DateField().run_validation(
            return_date
        )

        if (
            rental_date < timezone.localdate()
            or return_date < rental_date
        ):
            return JsonResponse({
                "error": "Invalid rental or return date."
            }, status=400)

        units = get_available_rental_units(
            request.company,
            product,
            rental_date,
            return_date
        )

    else:

        units = PhysicalUnit.objects.filter(
            product=product,
            company=request.company
        )

    data = list(units.values(
        "id",
        "unit_id",
        "size",
        "status",
        "notes"
    ))

    return JsonResponse(data, safe=False)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_unit_status(request, unit_id):

    data = request.data

    try:

        unit = PhysicalUnit.objects.select_for_update().get(
            id=unit_id,
            company=request.company,
            product__company=request.company
        )

    except PhysicalUnit.DoesNotExist:

        return JsonResponse({
            "error": "Unit not found"
        }, status=404)

    status = data.get("status", unit.status)

    if (
        not isinstance(status, str)
        or status not in dict(PhysicalUnit.STATUS_CHOICES)
    ):

        return JsonResponse({
            "error": "Invalid unit status"
        }, status=400)

    # Prevent outdated status updates

    expected_status = data.get("expected_status")

    if (
        expected_status is not None
        and expected_status != unit.status
    ):

        return JsonResponse({
            "error": (
                "Unit status has changed. "
                "Please refresh and try again."
            )
        }, status=409)

    # Protect restoration pending units

    if unit.status == "restoration_pending":

        if status == "available":

            if data.get("restoration_confirmed") is not True:

                return JsonResponse({
                    "error": (
                        "Confirm restoration completion "
                        "before making this unit available."
                    )
                }, status=400)

        elif status != "restoration_pending":

            return JsonResponse({
                "error": (
                    "Complete restoration before changing "
                    "this unit to another status."
                )
            }, status=400)

    # Protect active rentals

    has_active_rental = RentalItem.objects.filter(
        company=request.company,
        unit=unit,
        booking__company=request.company,
        booking__is_returned=False,
        booking__status__in=[
            "ACTIVE",
            "OVERDUE"
        ]
    ).exists()

    if has_active_rental and status != "rented":

        return JsonResponse({
            "error": (
                "Cannot change the status of a unit "
                "with an active rental. "
                "Return the rental first."
            )
        }, status=400)

    size = serializers.CharField(
        max_length=20
    ).run_validation(
        data.get("size", unit.size)
    )

    notes = serializers.CharField(
        allow_blank=True
    ).run_validation(
        data.get("notes", unit.notes) or ""
    )

    unit.status = status
    unit.size = size
    unit.notes = notes

    unit.save(
        update_fields=[
            "status",
            "size",
            "notes"
        ]
    )

    return JsonResponse({
        "message": "Status updated",
        "unit_id": unit.unit_id,
        "status": unit.status
    })

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_dashboard_stats(request):

    company = request.company

    today = timezone.localdate()
    tomorrow = today + timedelta(days=1)

    # Company-wise base querysets

    rentals_qs = RentalBooking.objects.filter(
        company=company,
        customer__company=company
    )

    products_qs = Product.objects.filter(
        company=company
    )

    accessories_qs = Accessory.objects.filter(
        company=company
    )

    accessory_sales_qs = AccessorySale.objects.filter(
        company=company,
        accessory__company=company
    )

    stitching_qs = StitchingOrder.objects.filter(
        company=company,
        customer__company=company
    )

    active_rentals_qs = rentals_qs.filter(
        status__in=["ACTIVE", "OVERDUE"],
        is_returned=False
    )

    # Returns due today, tomorrow or overdue

    action_required_rentals = active_rentals_qs.filter(
        return_date__lte=tomorrow
    ).select_related(
        "customer"
    ).order_by("return_date")

    action_data = []

    for r in action_required_rentals:

        item_names = ", ".join(
            r.items.filter(
                company=company,
                product__company=company
            ).values_list(
                "product__name",
                flat=True
            )
        )

        action_data.append({
            "id": r.id,
            "customer": r.customer.name,
            "phone": r.customer.phone,
            "item": item_names,
            "due_date": r.return_date,
            "is_overdue": r.return_date < today
        })

    # Upcoming stitching deliveries

    upcoming_deliveries = stitching_qs.filter(
        delivery_date__gte=today
    ).exclude(
        status="delivered"
    ).select_related(
        "customer"
    ).order_by("delivery_date")[:5]

    deliveries_data = []

    for d in upcoming_deliveries:

        deliveries_data.append({
            "id": d.id,
            "customer": d.customer.name,
            "phone": d.customer.phone,
            "outfit_type": d.outfit_type,
            "delivery_date": d.delivery_date,
            "status": d.status
        })

    # Upcoming rental pre-bookings

    upcoming_rentals = rentals_qs.filter(
        status__in=[
            "PRE_BOOKED",
            "READY_FOR_PICKUP"
        ],
        rental_date__gte=today
    ).select_related(
        "customer"
    ).order_by("rental_date")[:5]

    upcoming_rentals_data = []

    for r in upcoming_rentals:

        item_names = ", ".join(
            r.items.filter(
                company=company,
                product__company=company
            ).values_list(
                "product__name",
                flat=True
            )
        )

        upcoming_rentals_data.append({
            "id": r.id,
            "customer": r.customer.name,
            "phone": r.customer.phone,
            "item": item_names,
            "rental_date": r.rental_date,
            "status": r.status
        })

     # Company business payments

    business_payments = Payment.objects.filter(
        company=company
    ).exclude(
        expense_category="deposit"
    ).filter(

        Q(rental_booking__company=company) |

        Q(stitching_order__company=company) |

        Q(accessory_sale__company=company)
    )

    # Revenue history - last 7 days

    revenue_history = []

    for i in range(6, -1, -1):

        day = today - timedelta(days=i)

        daily_payments = business_payments.filter(
            created_at__date=day
        )

        totals = calculate_financial_totals(
            daily_payments
        )

        revenue_history.append({

            "date": day.strftime("%d %b"),

            "amount": float(totals["income"])
        })

    # Rental statistics

    total_rental_items = products_qs.count()

    active_rentals = active_rentals_qs.count()

    overdue_rentals = active_rentals_qs.filter(
        return_date__lt=today
    ).count()

    # Rental revenue

    rental_revenue = calculate_financial_totals(

        business_payments.filter(
            rental_booking__isnull=False
        )

    )["income"]

    # Accessory revenue

    accessory_revenue = calculate_financial_totals(

        business_payments.filter(
            accessory_sale__isnull=False
        )

    )["income"]

    # Stitching revenue

    stitching_revenue = calculate_financial_totals(

        business_payments.filter(
            stitching_order__isnull=False
        )

    )["income"]

    total_revenue = float(
        rental_revenue
        + accessory_revenue
        + stitching_revenue
    )

    # Accessory statistics

    total_accessories = accessories_qs.count()

    low_stock_accessories = accessories_qs.filter(
        stock__lt=5
    ).count()

    # Stitching statistics

    pending_stitching = stitching_qs.filter(
        status="pending"
    ).count()

    ready_stitching = stitching_qs.filter(
        status="ready"
    ).count()

    return JsonResponse({
        "rentals": {
            "total_items": total_rental_items,
            "active_orders": active_rentals,
            "overdue_orders": overdue_rentals,
            "revenue": float(rental_revenue)
        },

        "accessories": {
            "total_items": total_accessories,
            "low_stock_count": low_stock_accessories,
            "revenue": float(accessory_revenue)
        },

        "stitching": {
            "pending_count": pending_stitching,
            "ready_count": ready_stitching,
            "revenue": float(stitching_revenue)
        },

        "total_revenue": total_revenue,
        "action_required": action_data,
        "upcoming_deliveries": deliveries_data,
        "upcoming_rentals": upcoming_rentals_data,
        "revenue_history": revenue_history
    })
# -- Coupons ------------------------------------------------------------------
from .models import Coupon
from django.utils import timezone


class CompanyCouponSerializer(serializers.ModelSerializer):
    
    discount_value = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    )

    min_purchase_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False
    )

    usage_limit = serializers.IntegerField(
        min_value=1,
        allow_null=True,
        required=False
    )

    class Meta:
        model = Coupon

        fields = [
            "code",
            "discount_type",
            "discount_value",
            "min_purchase_amount",
            "valid_from",
            "valid_to",
            "usage_limit",
            "active"
        ]

    def validate_code(self, value):

        value = value.strip().upper()

        if not value or len(value) > 50:
            raise serializers.ValidationError(
                "Invalid coupon code"
            )

        return value

    def validate(self, attrs):

        instance = self.instance

        discount_type = attrs.get(
            "discount_type",
            getattr(instance, "discount_type", None)
        )

        discount_value = attrs.get(
            "discount_value",
            getattr(instance, "discount_value", Decimal("0"))
        )

        valid_from = attrs.get(
            "valid_from",
            getattr(instance, "valid_from", timezone.now())
        )

        valid_to = attrs.get(
            "valid_to",
            getattr(instance, "valid_to", None)
        )

        if (
            discount_type == "percentage"
            and discount_value > 100
        ):

            raise serializers.ValidationError({
                "discount_value": (
                    "Percentage discount cannot exceed 100."
                )
            })

        if valid_to is None or valid_to <= valid_from:

            raise serializers.ValidationError({
                "valid_to": (
                    "End date must be after start date."
                )
            })

        return attrs

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_coupons(request):
    if request.method == "GET":
        coupons = Coupon.objects.filter(
            company=request.company
        ).order_by("-created_at")
        data = []
        for c in coupons:
            data.append({
                "id": c.id,
                "code": c.code,
                "discount_type": c.discount_type,
                "discount_value": float(c.discount_value),
                "min_purchase_amount": float(c.min_purchase_amount),
                "valid_from": c.valid_from.isoformat(),
                "valid_to": c.valid_to.isoformat(),
                "usage_limit": c.usage_limit,
                "used_count": c.used_count,
                "active": c.active
            })
        return JsonResponse(data, safe=False)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def create_coupon(request):

    data = request.data.copy()

    if data.get("usage_limit") in ["", 0, "0", None]:
        data["usage_limit"] = None

    serializer = CompanyCouponSerializer(data=data)

    serializer.is_valid(raise_exception=True)

    try:

        with transaction.atomic():

            coupon = serializer.save(
                company=request.company
            )

    except IntegrityError:

        return JsonResponse({
            "error": "Coupon code already exists"
        }, status=400)

    return JsonResponse({
        "message": "Coupon created",
        "id": coupon.id
    })

@api_view(["PUT"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_coupon(request, coupon_id):

    try:

        coupon = Coupon.objects.select_for_update().get(
            id=coupon_id,
            company=request.company
        )

    except Coupon.DoesNotExist:

        return JsonResponse({
            "error": "Coupon not found"
        }, status=404)

    data = request.data.copy()

    if "usage_limit" in data:
        if data.get("usage_limit") in ["", 0, "0", None]:
            data["usage_limit"] = None

    serializer = CompanyCouponSerializer(
        coupon,
        data=data,
        partial=True
    )

    serializer.is_valid(raise_exception=True)

    try:

        with transaction.atomic():

            serializer.save()

    except IntegrityError:

        return JsonResponse({
            "error": "Coupon code already exists"
        }, status=400)

    return JsonResponse({
        "message": "Coupon updated"
    })

@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_coupon(request, coupon_id):

    try:

        coupon = Coupon.objects.select_for_update().get(
            id=coupon_id,
            company=request.company
        )

    except Coupon.DoesNotExist:

        return JsonResponse({
            "error": "Coupon not found"
        }, status=404)

    coupon.delete()

    return JsonResponse({
        "message": "Coupon deleted"
    })

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def validate_coupon(request):

    data = request.data

    code = data.get("code", "")

    if not isinstance(code, str) or not code.strip():

        return JsonResponse({
            "valid": False,
            "message": "Invalid coupon code"
        })

    code = code.strip().upper()

    subtotal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0")
    ).run_validation(data.get("subtotal", 0))

    try:

        coupon = Coupon.objects.get(
            code=code,
            company=request.company
        )

    except Coupon.DoesNotExist:

        return JsonResponse({
            "valid": False,
            "message": "Invalid coupon code"
        })

    is_valid, message = coupon.is_valid(subtotal)

    if not is_valid:

        return JsonResponse({
            "valid": False,
            "message": message
        })

    discount = coupon.calculate_discount(subtotal)

    return JsonResponse({
        "valid": True,
        "coupon_id": coupon.id,
        "discount_amount": float(discount),
        "new_total": float(subtotal - discount)
    })


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def generate_invoice_pdf(request, order_type, order_id):

    company = request.company
    security_dep = 0

    try:
        # Fetch order based on type
        if order_type == "stitching":
    
            order = StitchingOrder.objects.get(
                id=order_id,
                company=company,
                customer__company=company
            )

            cust_name = order.customer.name

            order_code = f"ST-{order.id}"

            item_desc = order.outfit_type

            item_note = (
                order.material.name
                if order.material
                and order.material.company_id == company.id
                else "Custom Stitch"
            )

            subtotal = order.total_amount
            discount = order.discount_amount
            paid = order.advance_payment

            date_val = order.order_date
            due_date = order.delivery_date
            phone = order.customer.phone

        elif order_type == "rental":

            order = RentalBooking.objects.get(
                id=order_id,
                company=company,
                customer__company=company
            )

            if order.status == "CANCELLED":
    
                return JsonResponse({
                    "error": (
                        "Cannot generate a standard rental invoice "
                        "for a cancelled booking."
                    )
                }, status=400)

            cust_name = order.customer.name
            order_code = f"RN-{order.id}"

            rental_items = list(
                order.items.filter(
                    company=company,
                    product__company=company
                ).select_related("product", "unit")
            )

            item_desc = ", ".join(
                item.product.name
                for item in rental_items
                if item.product
            ) or "Rental"

            unit_codes = [
                item.unit.unit_id
                for item in rental_items
                if item.unit
                and item.unit.company_id == company.id
            ]

            item_note = (
                f"Units: {', '.join(unit_codes)}"
                if unit_codes
                else "Rental"
            )

            subtotal = order.rental_amount
            discount = order.discount_amount
            paid = order.advance_paid

            date_val = order.rental_date
            due_date = order.return_date
            phone = order.customer.phone

            security_dep = float(
                order.security_deposit
            )

        elif order_type == "accessory":

            order = AccessorySale.objects.get(
                id=order_id,
                company=company,
                accessory__company=company
            )

            cust_name = (
                order.customer_name or "Walk-in"
            )

            order_code = f"AC-{order.id}"

            item_desc = order.accessory.name
            item_note = f"Quantity: {order.quantity}"

            subtotal = (
                order.total_price
                + order.discount_amount
            )

            discount = order.discount_amount

            payments = order.payments.filter(
                company=company
            )

            income = sum(
                p.amount
                for p in payments
                if p.payment_type == "INCOME"
            )

            refunds = sum(
                p.amount
                for p in payments
                if p.payment_type == "REFUND"
            )

            paid = income - refunds

            date_val = order.sale_date
            due_date = "N/A"

            phone = (
                order.customer_phone or "N/A"
            )

        else:

            return JsonResponse({
                "error": "Invalid order type"
            }, status=400)

        # Filename: Invoice_OrderID_CustomerName.pdf
        clean_cust_name = cust_name.replace(' ', '_').replace('/', '_')
        filename = f"Invoice_{order_code}_{clean_cust_name}.pdf"
        
        # Create PDF buffer
        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=A4)
        width, height = A4

        # --- Draw Header ---

        header_x = 20 * mm

        if company.logo:
            try:
                with company.logo.open("rb") as logo_file:
                    logo = ImageReader(logo_file)

                    p.drawImage(
                        logo,
                        20 * mm,
                        height - 40 * mm,
                        width=30 * mm,
                        height=30 * mm,
                        preserveAspectRatio=True,
                        mask="auto"
                    )

                    header_x = 60 * mm

            except Exception:
                pass


        # Company name

        company_name = company.name
        font_size = 26

        max_width = width - header_x - 20 * mm

        while (
            p.stringWidth(
                company_name,
                "Helvetica-Bold",
                font_size
            ) > max_width
            and font_size > 10
        ):
            font_size -= 1

        p.setFont("Helvetica-Bold", font_size)
        p.setFillColor(colors.HexColor("#db2777"))

        p.drawString(
            header_x,
            height - 28 * mm,
            company_name
        )
        # Company contact and address

        details = [
            company.address,
            company.location,
            f"Phone: {company.phone}" if company.phone else "",
            f"Email: {company.email}" if company.email else "",
        ]

        details = [
            escape(str(value).strip()).replace("\n", "<br/>")
            for value in details
            if value and str(value).strip()
        ]

        if details:
            style = ParagraphStyle(name="CompanyDetails",fontName="Helvetica",fontSize=10,leading=12,textColor=colors.gray,)
            paragraph = Paragraph("<br/>".join(details),style,)
            details_box = KeepInFrame(maxWidth=width - header_x - 20 * mm,maxHeight=16 * mm,content=[paragraph],mode="shrink",)
            _, box_height = details_box.wrapOn(p,width - header_x - 20 * mm,16 * mm,)
            details_box.drawOn(p,header_x,height - 32 * mm - box_height,)
        
        # --- Draw Info Section ---
        p.setStrokeColor(colors.HexColor("#f3f4f6"))
        p.line(20*mm, height - 50*mm, width - 20*mm, height - 50*mm)

        p.setFont("Helvetica-Bold", 10)
        p.setFillColor(colors.gray)
        p.drawString(20*mm, height - 60*mm, "BILL TO")
        
        p.setFont("Helvetica-Bold", 14)
        p.setFillColor(colors.black)
        p.drawString(20*mm, height - 67*mm, cust_name.upper())
        
        p.setFont("Helvetica", 10)
        p.setFillColor(colors.gray)
        p.drawString(20*mm, height - 73*mm, f"Contact: {phone}")

        # Invoice Details Box
        p.drawRightString(width - 20*mm, height - 60*mm, "INVOICE DETAILS")
        p.setFont("Helvetica-Bold", 11)
        p.setFillColor(colors.black)
        p.drawRightString(width - 20*mm, height - 67*mm, f"No: {order_code}")
        
        p.setFont("Helvetica", 10)
        p.setFillColor(colors.gray)
        p.drawRightString(width - 20*mm, height - 73*mm, f"Date: {date_val}")
        p.drawRightString(width - 20*mm, height - 79*mm, f"Due: {due_date}")

        # --- Draw Table ---
        data = [
            ["DESCRIPTION", "CATEGORY", "TOTAL"]
        ]
        data.append([
            f"{item_desc.upper()}\n{item_note}",
            order_type.upper(),
            f"INR {float(subtotal):,.2f}"
        ])

        table = Table(data, colWidths=[100*mm, 40*mm, 30*mm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN', (0, 0), (0, -1), 'LEFT'),
            ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('TOPPADDING', (0, 0), (-1, 0), 12),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 20),
            ('TOPPADDING', (0, 1), (-1, -1), 20),
            ('GRID', (0, 0), (-1, -1), 0.1, colors.lightgrey),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        
        table.wrapOn(p, width, height)
        table.drawOn(p, 20*mm, height - 125*mm)

        # --- Totals Box ---
        net_rental = float(subtotal) - float(discount)
        balance = net_rental - float(paid)
        
        # Adjust box height if security deposit exists
        box_height = 55*mm if security_dep > 0 else 45*mm
        box_y = height - 135*mm - box_height

        p.setFillColor(colors.HexColor("#0f172a"))
        p.roundRect(width - 85*mm, box_y, 65*mm, box_height, 5, fill=1)
        
        curr_y = box_y + box_height - 10*mm

        p.setFillColor(colors.whitesmoke)
        p.setFont("Helvetica", 9)
        p.drawString(width - 80*mm, curr_y, "SUBTOTAL")
        p.drawRightString(width - 25*mm, curr_y, f"INR {float(subtotal):,.2f}")
        
        curr_y -= 7*mm
        p.drawString(width - 80*mm, curr_y, "DISCOUNT")
        p.drawRightString(width - 25*mm, curr_y, f"- INR {float(discount):,.2f}")

        if security_dep > 0:
            curr_y -= 7*mm
            p.drawString(width - 80*mm, curr_y, "SECURITY DEPOSIT")
            p.drawRightString(width - 25*mm, curr_y, f"INR {security_dep:,.2f}")
        
        curr_y -= 7*mm
        p.drawString(width - 80*mm, curr_y, "PAID AMOUNT")
        p.drawRightString(width - 25*mm, curr_y, f"INR {float(paid):,.2f}")
        
        p.setStrokeColor(colors.white)
        p.setLineWidth(0.1)
        p.line(width - 80*mm, curr_y - 4*mm, width - 25*mm, curr_y - 4*mm)
        
        curr_y -= 12*mm
        p.setFont("Helvetica-Bold", 12)
        p.drawString(width - 80*mm, curr_y, "BALANCE DUE")
        p.setFillColor(colors.HexColor("#db2777"))
        p.drawRightString(width - 25*mm, curr_y, f"INR {balance:,.2f}")

        # --- Footer ---
        p.setFont("Helvetica-Bold", 10)
        p.setFillColor(colors.black)
        p.drawString(20*mm, 40*mm, "TERMS & CONDITIONS")
        p.setFont("Helvetica", 8)
        p.setFillColor(colors.gray)
        p.drawString(20*mm, 35*mm, "1. Goods once sold/delivered are subject to store policies.")
        p.drawString(20*mm, 31*mm, "2. This is a computer generated invoice and requires no signature.")
        p.drawString(20*mm, 27*mm, "3. For support, contact the store.")

        p.setFont("Helvetica-BoldOblique", 12)
        p.setFillColor(colors.HexColor("#db2777"))
        p.drawRightString(
                width - 20*mm,
                35*mm,
                "Thank You"
            )
        p.setFont("Helvetica-Bold", 8)
        p.setFillColor(colors.gray)
        p.drawRightString(
                width - 20*mm,
                30*mm,
                "Thank you for your business"
            )

        p.showPage()
        p.save()
        
        buffer.seek(0)
        return FileResponse(buffer, as_attachment=True, filename=filename)
    except (
        RentalBooking.DoesNotExist,
        StitchingOrder.DoesNotExist,
        AccessorySale.DoesNotExist,
    ):
        return JsonResponse(
            {"error": "Invoice order not found"},
            status=404,
        )

    except Exception as e:
        return JsonResponse(
            {"error": str(e)},
            status=500,
        )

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

    default_categories = dict(
        DEFAULT_EXPENSE_CATEGORIES
    )

    # VALIDATE DEFAULT OR COMPANY CUSTOM CATEGORY

    if category not in default_categories:

        custom_category = ExpenseCategory.objects.filter(
            company=company,
            name__iexact=category
        ).first()

        if not custom_category:

            return JsonResponse({
                "error": "Invalid expense category"
            }, status=400)

        category = custom_category.name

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
        expense_category=category,
        notes=description
    )

    return JsonResponse({
        "message": "Expense added successfully"
    })

from django.utils import timezone
from datetime import timedelta
import calendar

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_financial_dashboard_data(request):


    if request.method == "GET":
        now = timezone.localtime()
        payments = Payment.objects.filter(
            company=request.company
        ).exclude(
            expense_category="deposit"
        )
                
        # 1. Chart Data

        range_type = request.GET.get(
            "range", "6m"
        )

        chart_data = []

        if range_type == "1m":

            for i in range(29, -1, -1):

                day = now - timedelta(days=i)

                daily_payments = payments.filter(
                    created_at__date=day.date()
                )

                totals = calculate_financial_totals(
                    daily_payments
                )

                chart_data.append({
                    "name": day.strftime("%d %b"),
                    "income": float(totals["income"]),
                    "expense": float(totals["expense"])
                })

        else:

            num_months = (
                12 if range_type == "1y"
                else 3 if range_type == "3m"
                else 6
            )

            for i in range(num_months - 1, -1, -1):

                y = now.year
                m = now.month - i

                while m <= 0:
                    m += 12
                    y -= 1

                month_name = calendar.month_abbr[m]

                monthly_payments = payments.filter(
                    created_at__year=y,
                    created_at__month=m
                )

                totals = calculate_financial_totals(
                    monthly_payments
                )

                chart_data.append({

                    "name": (
                        month_name
                        if range_type != "1y"
                        else f"{month_name} {str(y)[2:]}"
                    ),

                    "income": float(totals["income"]),

                    "expense": float(totals["expense"])
                })

        # 2. Distribution Data (This Month Expenses by Category)

        category_map = {
                **dict(Payment.CATEGORY),
                **dict(DEFAULT_EXPENSE_CATEGORIES),
            }
        
        distribution = []
        this_month_expenses = payments.filter(
            payment_type__iexact='expense',
            created_at__year=now.year,
            created_at__month=now.month
        )
        total_expense_this_month = this_month_expenses.aggregate(total=Sum('amount'))['total'] or 0
        total_expense_val = float(total_expense_this_month)

        categories = this_month_expenses.values('expense_category').annotate(total=Sum('amount'))
        for c in categories:
            val = float(c['total'])
            percent = round((val / total_expense_val) * 100) if total_expense_val > 0 else 0
            distribution.append({
                "name": category_map.get(c['expense_category'], c['expense_category']),
                "percent": percent,
                "amount": val
            })

        distribution = sorted(distribution, key=lambda x: x['amount'], reverse=True)

        # 3. Recent Expenses
        recent_txs = payments.filter(payment_type__iexact='expense').order_by('-created_at')[:5]
        recent_expenses = []
        for tx in recent_txs:
            recent_expenses.append({
                "date": tx.created_at.strftime("%b %d, %Y"),
                "category": category_map.get(tx.expense_category, tx.expense_category),
                "desc": tx.notes or f"{category_map.get(tx.expense_category, tx.expense_category)} Expense",
                "amount": float(tx.amount),
                "status": "Paid" 
            })

        return JsonResponse({
            "chartData": chart_data,
            "distribution": distribution,
            "recentExpenses": recent_expenses
        })
import csv
from django.http import HttpResponse

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def export_monthly_data(request):

    now = timezone.localtime()

    transactions = Payment.objects.filter(
        company=request.company,
        created_at__year=now.year,
        created_at__month=now.month
    ).order_by("-created_at")

    response = HttpResponse(
        content_type="text/csv"
    )

    response["Content-Disposition"] = (
        f'attachment; filename="financial_data_'
        f'{now.strftime("%Y_%b")}.csv"'
    )

    writer = csv.writer(response)

    writer.writerow([
        "Date",
        "Type",
        "Category",
        "Amount",
        "Description"
    ])

    category_map = {
            **dict(Payment.CATEGORY),
            **dict(DEFAULT_EXPENSE_CATEGORIES),
        }

    def safe_csv_text(value):

        value = str(value or "")

        if value.lstrip().startswith(
            ("=", "+", "-", "@")
        ):
            return "'" + value

        return value

    for t in transactions:

        writer.writerow([
            timezone.localtime(
                t.created_at
            ).strftime("%Y-%m-%d %H:%M:%S"),

            t.get_payment_type_display(),

            safe_csv_text(
                category_map.get(
                    t.expense_category,
                    t.expense_category
                )
            ),

            str(t.amount),

            safe_csv_text(t.notes)
        ])

    return response

from django.conf import settings




# -- Alterations ---------------------------------------------------------------
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_alteration_types(request):

    types = AlterationType.objects.filter(
        company=request.company
    ).values(
        "id",
        "name",
        "description",
        "is_active"
    )

    return JsonResponse(list(types), safe=False)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
def create_alteration_type(request):

    data = request.data

    name = data.get("name")

    if not isinstance(name, str) or not name.strip():
        return JsonResponse({
            "error": "Alteration type name is required"
        }, status=400)

    name = name.strip()

    if len(name) > 100:
        return JsonResponse({
            "error": "Alteration type name is too long"
        }, status=400)

    try:

        obj = AlterationType.objects.create(
            company=request.company,
            name=name,
            description=data.get("description", ""),
            is_active=data.get("is_active", True)
        )

    except IntegrityError:

        return JsonResponse({
            "error": "Alteration type already exists"
        }, status=400)

    return JsonResponse({
        "message": "Alteration type created",
        "id": obj.id
    })

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_all_alterations(request):

    booking_id = request.GET.get("booking_id")

    qs = Alteration.objects.filter(
        company=request.company,
        booking__company=request.company,
        booking__customer__company=request.company,
        product__company=request.company
    ).select_related(
        "alteration_type",
        "product",
        "booking__customer"
    ).order_by("-created_at")

    if booking_id:

        try:
            qs = qs.filter(booking_id=int(booking_id))
        except (ValueError, TypeError):
            return JsonResponse({
                "error": "Invalid booking ID"
            }, status=400)

    data = []

    for a in qs:

        alteration_type = (
            a.alteration_type
            if a.alteration_type
            and a.alteration_type.company_id == request.company.id
            else None
        )

        data.append({
            "id": a.id,
            "booking_id": a.booking_id,
            "customer_name": a.booking.customer.name,
            "product_name": a.product.name,

            "alteration_type": (
                alteration_type.name
                if alteration_type else None
            ),

            "alteration_type_id": (
                alteration_type.id
                if alteration_type else None
            ),

            "alteration_area": a.alteration_area,
            "restore_after_return": a.restore_after_return,
            "notes": a.notes,

            "expected_completion_date": (
                a.expected_completion_date.isoformat()
                if a.expected_completion_date else None
            ),

            "completed_date": (
                a.completed_date.isoformat()
                if a.completed_date else None
            ),

            "status": a.status,
            "created_at": a.created_at.isoformat(),
        })

    return JsonResponse(data, safe=False)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def create_alteration(request):

    data = request.data

    try:

        booking = RentalBooking.objects.select_for_update().get(
            id=data.get("booking_id"),
            company=request.company
        )

        if booking.is_returned or booking.status in [
            "RETURNED",
            "CANCELLED"
        ]:
            return JsonResponse({
                "error": "Cannot add alterations to a closed booking."
            }, status=400)

            return JsonResponse({
                "error": (
                    "Cannot add alterations "
                    "to a cancelled booking."
                )
            }, status=400)

        product = Product.objects.get(
            id=data.get("product_id"),
            company=request.company
        )

        # Product must belong to the selected booking

        if not RentalItem.objects.filter(
            company=request.company,
            booking=booking,
            product=product
        ).exists():

            return JsonResponse({
                "error": "Product does not belong to this booking"
            }, status=400)

        alt_type = None

        if data.get("alteration_type_id"):

            alt_type = AlterationType.objects.get(
                id=data.get("alteration_type_id"),
                company=request.company
            )

        exp_date = datetime.strptime(
            data.get("expected_completion_date", ""),
            "%Y-%m-%d"
        ).date()

        status = data.get("status", "PENDING")

        if status not in dict(Alteration.STATUS_CHOICES):

            return JsonResponse({
                "error": "Invalid alteration status"
            }, status=400)

        alt = Alteration.objects.create(
            company=request.company,
            booking=booking,
            product=product,
            alteration_type=alt_type,

            alteration_area=data.get(
                "alteration_area"
            ),

            restore_after_return=data.get(
                "restore_after_return", False
            ),

            notes=data.get("notes", ""),
            expected_completion_date=exp_date,
            status=status
        )

        return JsonResponse({
            "message": "Alteration created",
            "id": alt.id
        })

    except (
        RentalBooking.DoesNotExist,
        Product.DoesNotExist,
        AlterationType.DoesNotExist
    ):

        return JsonResponse({
            "error": "Booking, product or alteration type not found"
        }, status=404)

    except (ValueError, TypeError):

        return JsonResponse({
            "error": "Invalid ID or expected completion date"
        }, status=400)

@api_view(["PUT", "POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_alteration(request, alteration_id):

    data = request.data

    try:

        alt = Alteration.objects.select_for_update().get(
            id=alteration_id,
            company=request.company
        )

    except Alteration.DoesNotExist:

        return JsonResponse({
            "error": "Alteration not found"
        }, status=404)

    if "status" in data:

        status = data["status"]

        if not isinstance(status, str) or status not in dict(
            Alteration.STATUS_CHOICES
        ):

            return JsonResponse({
                "error": "Invalid alteration status"
            }, status=400)

        alt.status = status

        if alt.status in [
            "COMPLETED",
            "DELIVERED"
        ] and not alt.completed_date:

            alt.completed_date = timezone.localdate()

    if "notes" in data:
        alt.notes = data["notes"]

    if "alteration_area" in data:
        alt.alteration_area = data["alteration_area"]

    if "restore_after_return" in data:

        alt.restore_after_return = data[
            "restore_after_return"
        ]

    alt.save()

    return JsonResponse({
        "message": "Alteration updated"
    })

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def update_alteration(request, alteration_id):

    data = request.data

    try:

        booking_id = Alteration.objects.filter(
            company=request.company,
            booking__company=request.company
        ).values_list(
            "booking_id", flat=True
        ).get(id=alteration_id)

        booking = RentalBooking.objects.select_for_update().get(
            id=booking_id,
            company=request.company
        )

        alt = Alteration.objects.select_for_update().get(
            id=alteration_id,
            company=request.company,
            booking=booking
        )

    except (
        Alteration.DoesNotExist,
        RentalBooking.DoesNotExist
    ):

        return JsonResponse({
            "error": "Alteration not found"
        }, status=404)

    if booking.is_returned or booking.status in [
        "RETURNED",
        "CANCELLED"
    ]:

        return JsonResponse({
            "error": "Cannot update alterations for a closed booking."
        }, status=400)

    if "status" in data:

        status = data["status"]

        if not isinstance(status, str) or status not in dict(
            Alteration.STATUS_CHOICES
        ):

            return JsonResponse({
                "error": "Invalid alteration status"
            }, status=400)

        alt.status = status

        if alt.status in [
            "COMPLETED",
            "DELIVERED"
        ] and not alt.completed_date:

            alt.completed_date = timezone.localdate()

    if "notes" in data:
        alt.notes = data["notes"]

    if "alteration_area" in data:
        alt.alteration_area = data["alteration_area"]

    if "restore_after_return" in data:

        if not isinstance(data["restore_after_return"], bool):

            return JsonResponse({
                "error": "Invalid restoration value."
            }, status=400)

        alt.restore_after_return = data["restore_after_return"]

    alt.save()

    return JsonResponse({
        "message": "Alteration updated"
    })
@permission_classes([IsActiveCompanyOwner])
def get_urgent_alerts(request):

    company = request.company

    today = timezone.localdate()
    tomorrow = today + timedelta(days=1)

    # Company-wise alterations

    alterations_qs = Alteration.objects.filter(
        company=company,
        booking__company=company,
        booking__customer__company=company,
        product__company=company
    ).select_related(
        "booking__customer",
        "product",
        "alteration_type"
    )

    # Company-wise rentals

    rentals_qs = RentalBooking.objects.filter(
        company=company,
        customer__company=company
    ).select_related("customer")

    # Overdue alterations

    overdue_alts = alterations_qs.filter(
        status__in=[
            "PENDING",
            "IN_PROGRESS"
        ],
        expected_completion_date__lt=today
    )

    # Alterations due today or tomorrow

    soon_alts = alterations_qs.filter(
        status__in=[
            "PENDING",
            "IN_PROGRESS"
        ],
        expected_completion_date__in=[
            today,
            tomorrow
        ]
    )

    # Pickups tomorrow

    pickups = rentals_qs.filter(
        status__in=[
            "PRE_BOOKED",
            "READY_FOR_PICKUP"
        ],
        is_returned=False,
        rental_date=tomorrow
    )

    # Returns tomorrow

    returns = rentals_qs.filter(
        status__in=[
            "ACTIVE",
            "OVERDUE"
        ],
        is_returned=False,
        return_date=tomorrow
    )

    def serialize_alteration(a):

        alteration_type = (
            a.alteration_type.name
            if a.alteration_type
            and a.alteration_type.company_id == company.id
            else a.alteration_area or "Alteration"
        )

        return {
            "id": a.id,
            "booking_id": a.booking.id,
            "customer_name": a.booking.customer.name,
            "product_name": a.product.name,
            "type": alteration_type,

            "expected_date": (
                a.expected_completion_date.isoformat()
                if a.expected_completion_date else None
            )
        }

    def serialize_booking(r):

        return {
            "id": r.id,
            "customer_name": r.customer.name,
            "customer_phone": r.customer.phone
        }

    return JsonResponse({

        "overdue_alterations": [
            serialize_alteration(a)
            for a in overdue_alts
        ],

        "soon_alterations": [
            serialize_alteration(a)
            for a in soon_alts
        ],

        "pickups_tomorrow": [
            serialize_booking(r)
            for r in pickups
        ],

        "returns_tomorrow": [
            serialize_booking(r)
            for r in returns
        ]
    })

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def pickup_rental_order(request, order_id):

    try:

        booking = RentalBooking.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except RentalBooking.DoesNotExist:

        return JsonResponse({
            "error": "Rental booking not found"
        }, status=404)

    if booking.is_returned or booking.status not in [
        "PRE_BOOKED",
        "READY_FOR_PICKUP"
    ]:

        return JsonResponse({
            "error": "Order is not ready for pickup."
        }, status=400)

    # Validate pickup date

    today = timezone.localdate()

    if today < booking.rental_date:

        return JsonResponse({
            "error": (
                "Pickup is only allowed from "
                f"{booking.rental_date}."
            )
        }, status=400)

    if today > booking.return_date:

        return JsonResponse({
            "error": "The booking period has already ended."
        }, status=400)

    items = RentalItem.objects.filter(
        company=request.company,
        booking=booking,
        product__company=request.company
    ).order_by("unit_id")

    if not items.exists():

        return JsonResponse({
            "error": "No rental items found."
        }, status=400)

    units = []

    for item in items:

        try:

            unit = PhysicalUnit.objects.select_for_update().get(
                id=item.unit_id,
                company=request.company,
                product_id=item.product_id
            )

        except PhysicalUnit.DoesNotExist:

            return JsonResponse({
                "error": "Physical unit not found."
            }, status=404)

        if unit.status != "available":

            return JsonResponse({
                "error": (
                    f"Unit {unit.unit_id} is not available."
                )
            }, status=400)

        reserved_ids = get_reserved_unit_ids(
            request.company,
            today,
            booking.return_date,
            exclude_booking_id=booking.id
        )

        if reserved_ids.filter(
            unit_id=unit.id
        ).exists():

            return JsonResponse({
                "error": (
                    f"Unit {unit.unit_id} has another "
                    "conflicting booking."
                )
            }, status=400)

        units.append(unit)

    for unit in units:

        unit.status = "rented"

        unit.save(
            update_fields=["status"]
        )

    booking.status = "ACTIVE"
    booking.collected_at = timezone.now()

    booking.save()

    return JsonResponse({

        "message": "Order marked as picked up",

        "status": booking.status

    })

@api_view(["DELETE"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def delete_rental_order(request, order_id):

    try:

        booking = RentalBooking.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )
        if booking.payments.exists():
            
            return JsonResponse({
                "error": "Cannot delete a booking with payment history."
            }, status=400)

        if booking.status in [
            "ACTIVE",
            "OVERDUE",
            "RETURNED",
            "CANCELLED"
        ]:

            return JsonResponse({
                "error": (
                    "Cannot delete an active, completed "
                    "or cancelled rental booking."
                )
            }, status=400)

        if booking.status in ["ACTIVE", "OVERDUE"]:

            items = RentalItem.objects.filter(
                booking=booking,
                company=request.company,
                product__company=request.company
            ).order_by("unit_id")

            for item in items:

                if item.unit_id:

                    unit = PhysicalUnit.objects.select_for_update().get(
                        id=item.unit_id,
                        company=request.company,
                        product_id=item.product_id
                    )

                    if unit.status == "rented":
                        unit.status = "available"
                        unit.save()

        booking.delete()

        return JsonResponse({
            "message": "Booking deleted successfully."
        })

    except RentalBooking.DoesNotExist:

        return JsonResponse({
            "error": "Rental booking not found."
        }, status=404)

    except Exception as e:

        transaction.set_rollback(True)

        return JsonResponse({
            "error": str(e)
        }, status=400)



@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def cancel_rental_order(request, order_id):

    data = request.data

    # GET BOOKING

    try:

        booking = RentalBooking.objects.select_for_update().get(
            id=order_id,
            company=request.company
        )

    except RentalBooking.DoesNotExist:

        return JsonResponse({
            "error": "Rental booking not found."
        }, status=404)

    # PREVENT DUPLICATE CANCELLATION

    if booking.status == "CANCELLED":

        return JsonResponse({
            "error": "This booking is already cancelled."
        }, status=400)

    # ALLOW ONLY UNCOLLECTED PRE-BOOKINGS

    if (
        booking.status not in [
            "PRE_BOOKED",
            "READY_FOR_PICKUP"
        ]
        or booking.is_returned
        or booking.collected_at
    ):

        return JsonResponse({
            "error": (
                "Only uncollected pre-bookings "
                "can be cancelled."
            )
        }, status=400)

    # PROTECT ALTERED GARMENTS

    if booking.alterations.filter(
        company=request.company
    ).exists():

        return JsonResponse({
            "error": (
                "This booking contains alterations. "
                "Resolve the alterations before cancellation."
            )
        }, status=400)

    # VALIDATE REFUND AMOUNTS

    amount_field = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00")
    )

    rental_refund = amount_field.run_validation(
        data.get("rental_refund_amount", 0)
    )

    deposit_refund = amount_field.run_validation(
        data.get("deposit_refund_amount", 0)
    )

    expected_advance = amount_field.run_validation(
        data.get("expected_advance_paid")
    )

    # VALIDATE CANCELLATION REASON

    reason = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    ).run_validation(
        data.get("reason", "")
    )

    # VALIDATE REFUND METHOD

    refund_method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    ).run_validation(
        data.get("refund_method", "CASH")
    )

    refund_reference = serializers.CharField(
        max_length=255,
        allow_blank=True
    ).run_validation(
        data.get("refund_reference") or ""
    )

    # CURRENT PAYMENT DETAILS

    advance_paid = booking.advance_paid

    if advance_paid != expected_advance:

        return JsonResponse({
            "error": (
                "Payment details have changed. "
                "Refresh the booking and try again."
            )
        }, status=400)

    # SECURITY DEPOSIT PAYMENT HISTORY

    deposit_payments = Payment.objects.filter(
        company=request.company,
        rental_booking=booking,
        expense_category="deposit"
    )

    deposit_received = deposit_payments.filter(
        payment_type="INCOME"
    ).aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")

    deposit_already_refunded = deposit_payments.filter(
        payment_type="REFUND"
    ).aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")

    deposit_held = (
        deposit_received - deposit_already_refunded
    )

    # VALIDATE AVAILABLE REFUND BALANCE

    if rental_refund > advance_paid:

        return JsonResponse({
            "error": (
                "Rental refund cannot exceed "
                "the advance paid."
            )
        }, status=400)

    if (
        deposit_held < 0
        or deposit_held != booking.security_deposit
    ):

        return JsonResponse({
            "error": (
                "Security deposit records are inconsistent. "
                "Please review the payment history."
            )
        }, status=400)

    if deposit_refund != deposit_held:

        return JsonResponse({
            "error": (
                "The full held security deposit "
                "must be refunded."
            )
        }, status=400)

    # RECORD RENTAL REFUND

    if rental_refund > 0:

        Payment.objects.create(
            company=request.company,
            rental_booking=booking,
            amount=rental_refund,
            payment_method=refund_method,
            payment_type="REFUND",
            expense_category="rental",
            transaction_reference=refund_reference,
            notes=f"Booking cancellation refund: {reason}"
        )

    # RECORD SECURITY DEPOSIT REFUND

    if deposit_refund > 0:

        Payment.objects.create(
            company=request.company,
            rental_booking=booking,
            amount=deposit_refund,
            payment_method=refund_method,
            payment_type="REFUND",
            expense_category="deposit",
            transaction_reference=refund_reference,
            notes=(
                f"Security deposit refunded "
                f"on cancellation: {reason}"
            )
        )

    # UPDATE BOOKING

    booking.status = "CANCELLED"
    booking.cancelled_at = timezone.now()
    booking.cancellation_reason = reason

    booking.refunded_amount = deposit_refund
    booking.deducted_amount = Decimal("0.00")
    booking.deposit_status = "refunded"

    booking.save(
        update_fields=[
            "status",
            "cancelled_at",
            "cancellation_reason",
            "refunded_amount",
            "deducted_amount",
            "deposit_status"
        ]
    )

    # DO NOT CHANGE PHYSICAL UNIT STATUS
    # The same unit may have another active rental.
    # CANCELLED status releases this booking's reservation.

    total_refund = rental_refund + deposit_refund

    return JsonResponse({

        "message": "Booking cancelled successfully.",

        "order_id": booking.id,

        "status": booking.status,

        "rental_refund": float(rental_refund),

        "deposit_refund": float(deposit_refund),

        "total_refund": float(total_refund),

        "retained_amount": float(
            advance_paid - rental_refund
        ),

        "due_amount": 0

    })




# BARCODE ENDPOINTS
@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_unit_by_barcode(request, barcode):
    if request.method == "GET":
        try:
            unit = PhysicalUnit.objects.select_related("product","product__category").get(
                barcode=barcode,
                company=request.company,
                product__company=request.company
            )
            data = {
                "unit": {
                    "id": unit.id,
                    "unit_id": unit.unit_id,
                    "barcode": unit.barcode,
                    "size": unit.size,
                    "status": unit.status,
                },
                "product": {
                    "id": unit.product.id,
                    "code": unit.product.code,
                    "name": unit.product.name,
                    "category": unit.product.category.name,
                    "rental_price": float(unit.product.rental_price),
                    "is_available": unit.product.is_available,
                }
            }
            return JsonResponse(data)
        except PhysicalUnit.DoesNotExist:
            return JsonResponse({"error": "Barcode not found"}, status=404)

@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def get_order_by_barcode(request, barcode):
    if request.method == "GET":
        today = date.today()
        from .models import RentalBooking, RentalItem
        orders = RentalBooking.objects.filter(
            company=request.company,
            customer__company=request.company,
            status__in=["ACTIVE", "OVERDUE"],
            is_returned=False,
            items__company=request.company,
            items__unit__company=request.company,
            items__unit__barcode=barcode
        ).distinct()
        
        if not orders.exists():
            return JsonResponse({"error": "No active rental found for this barcode"}, status=404)
        
        o = orders.first()
        items = []
        for i in o.items.filter(
            company=request.company,
            product__company=request.company
        ).select_related("product", "unit"):

            items.append({
                "product_id": i.product.id,
                "product_name": i.product.name,
                "product_code": i.product.code,

                "unit_id": (
                    i.unit.unit_id
                    if i.unit
                    and i.unit.company_id == request.company.id
                    else None
                ),

                "unit_status": (
                    i.unit.status
                    if i.unit
                    and i.unit.company_id == request.company.id
                    else None
                ),
            })
        
        first_item = items[0] if items else {}

        data = {
            "id": o.id,
            "order_code": f"RNT-{o.id:04d}",
            "customer_name": o.customer.name,
            "customer_phone": o.customer.phone,
            "items": items,
            "item_name": first_item.get("product_name"),
            "item_code": first_item.get("product_code"),
            "unit_id": first_item.get("unit_id"),
            "unit_status": first_item.get("unit_status"),
            "rental_date": o.rental_date,
            "return_date": o.return_date,
            "rental_amount": float(o.rental_amount),
            "discount_amount": float(o.discount_amount),
            "coupon_code": (
                o.coupon.code
                if o.coupon
                and o.coupon.company_id == request.company.id
                else None),
            "advance_paid": float(o.advance_paid),
            "due_amount": float(o.due_amount),
            "security_deposit": float(o.security_deposit),
            "deposit_status": o.deposit_status,
            "refunded_amount": float(o.refunded_amount),
            "deducted_amount": float(o.deducted_amount),
            "damage_notes": o.damage_notes,
            "is_returned": o.is_returned,
            "collected_at": o.collected_at.isoformat() if o.collected_at else None,
            "returned_at": o.returned_at.isoformat() if o.returned_at else None,
            "booking_type": o.booking_type,
            "booking_date": o.booking_date.isoformat() if o.booking_date else None,
            "status": "OVERDUE" if o.status == 'ACTIVE' and not o.is_returned and o.return_date < today else o.status,
            "alterations_count": o.alterations.filter(
                company=request.company
            ).count(),
            "payments": [
                    {
                        "id": p.id,
                        "amount": float(p.amount),
                        "method": p.payment_method,
                        "reference": p.transaction_reference,
                        "date": p.created_at.isoformat()
                    }
                    for p in o.payments.filter(
                        company=request.company
                    )
                ]
        }
        return JsonResponse(data)

@api_view(["POST"])
@permission_classes([IsActiveCompanyOwner])
@transaction.atomic
def record_payment(request):

    data = request.data

    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01")
    ).run_validation(
        data.get("amount")
    )

    method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHODS
    ).run_validation(
        data.get("method", "CASH")
    )

    reference = serializers.CharField(
        max_length=255,
        allow_blank=True
    ).run_validation(
        data.get("reference") or ""
    )

    # This endpoint handles additional payments only

    if data.get("payment_type", "INCOME") != "INCOME":

        return JsonResponse({
            "error": "Only income payments are allowed here."
        }, status=400)

    module = data.get("module")
    module_id = data.get("module_id")

    kwargs = {
        "company": request.company,
        "amount": amount,
        "payment_method": method,
        "payment_type": "INCOME",
        "transaction_reference": reference,
    }

    try:

        if module == "RENTAL":

            order = RentalBooking.objects.select_for_update().get(
                id=module_id,
                company=request.company
            )

            if order.status == "CANCELLED":

                return JsonResponse({
                    "error": "Cannot pay a cancelled order."
                }, status=400)

            due_amount = order.due_amount

            kwargs["rental_booking"] = order
            kwargs["expense_category"] = "rental"
            kwargs["notes"] = "Additional rental payment"

        elif module == "STITCHING":

            order = StitchingOrder.objects.select_for_update().get(
                id=module_id,
                company=request.company
            )

            due_amount = order.due_amount

            kwargs["stitching_order"] = order
            kwargs["expense_category"] = "stitching"
            kwargs["notes"] = "Additional stitching payment"

        elif module == "SALE":

            sale = AccessorySale.objects.select_for_update().get(
                id=module_id,
                company=request.company
            )

            payments = sale.payments.filter(
                company=request.company
            )

            income = payments.filter(
                payment_type="INCOME"
            ).aggregate(
                total=Sum("amount")
            )["total"] or Decimal("0")

            refunds = payments.filter(
                payment_type="REFUND"
            ).aggregate(
                total=Sum("amount")
            )["total"] or Decimal("0")

            paid_amount = income - refunds

            due_amount = sale.total_price - paid_amount

            kwargs["accessory_sale"] = sale
            kwargs["expense_category"] = "accessory"
            kwargs["notes"] = "Additional accessory payment"

        else:

            return JsonResponse({
                "error": "Invalid payment module"
            }, status=400)

    except (
        RentalBooking.DoesNotExist,
        StitchingOrder.DoesNotExist,
        AccessorySale.DoesNotExist
    ):

        return JsonResponse({
            "error": "Order or sale not found"
        }, status=404)

    except (ValueError, TypeError):

        return JsonResponse({
            "error": "Invalid module ID"
        }, status=400)

    # Overpayment validation

    if due_amount <= 0:

        return JsonResponse({
            "error": "No outstanding balance."
        }, status=400)

    if amount > due_amount:

        return JsonResponse({
            "error": "Payment exceeds outstanding balance.",
            "due_amount": float(due_amount)
        }, status=400)

    payment = Payment.objects.create(**kwargs)

    return JsonResponse({
        "message": "Payment recorded successfully",
        "payment_id": payment.id,
        "paid_amount": float(amount),
        "due_amount": float(due_amount - amount)
    })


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
        expense_category="deposit"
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
        expense_category="deposit"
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

    category_map = {
        **dict(Payment.CATEGORY),
        **dict(DEFAULT_EXPENSE_CATEGORIES),
    }

    results = []

    for expense in page.object_list:

        category_name = category_map.get(
            expense.expense_category,
            expense.expense_category or "Other Expense"
        )

        results.append({
            "id": expense.id,

            "date": timezone.localtime(
                expense.created_at
            ).strftime("%d-%m-%Y"),

            "category": category_name,

            "category_value": expense.expense_category,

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