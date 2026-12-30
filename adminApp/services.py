
from decimal import Decimal
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta
from django.db import transaction
from django.db.models import Sum, F, Q, ExpressionWrapper, DecimalField
from django.utils import timezone
from django.core.exceptions import ValidationError

from .models import (
    Product,
    ProductBatch,
    Purchase,
    PurchaseItem,
    Sale,
    SaleItem,
    Payment,
    Expense,
    InvoiceSequence,
)


# ============================================================
# STOCK ALLOCATION - FEFO
# ============================================================

def allocate_stock_fefo(product, company, requested_quantity):
    if requested_quantity <= 0:
        raise ValidationError("Quantity must be greater than zero.")

    if not transaction.get_connection().in_atomic_block:
        raise ValidationError(
            "Stock allocation must run inside transaction.atomic()."
        )

    today = timezone.localdate()
    remaining = requested_quantity
    allocations = []

    batches = (
        ProductBatch.objects
        .select_for_update()
        .filter(
            company=company,
            product=product,
            available_quantity__gt=0,
            expiry_date__gte=today,
        )
        .order_by("expiry_date", "id")
    )

    for batch in batches:
        if remaining <= 0:
            break

        quantity_to_deduct = min(
            batch.available_quantity,
            remaining
        )

        batch.available_quantity -= quantity_to_deduct
        batch.save(update_fields=["available_quantity"])

        allocations.append({
            "batch": batch,
            "quantity": quantity_to_deduct,
        })

        remaining -= quantity_to_deduct

    if remaining > 0:
        raise ValidationError(
            f"Insufficient valid stock for {product.name}. "
            f"Shortage: {remaining}"
        )

    return allocations


# ============================================================
# PURCHASE CREATION
# ============================================================

def create_purchase(company, purchase_data, items_data):
    """
    Create a draft purchase with its purchase items.
    Stock is not increased until receive_purchase() is called.
    """

    with transaction.atomic():

        if not items_data:
            raise ValidationError(
                "Purchase must contain at least one item."
            )

        purchase_data = dict(purchase_data)

        supplier = purchase_data.get("supplier")

        if supplier and supplier.company_id != company.id:
            raise ValidationError(
                "Invalid supplier for this company."
            )

        purchase_data.pop("company", None)
        purchase_data.pop("status", None)

        purchase = Purchase.objects.create(
            company=company,
            status="DRAFT",
            **purchase_data
        )

        for item_data in items_data:

            product = item_data["product"]
            batch = item_data.get("batch")
            quantity = item_data["quantity"]
            unit_price = Decimal(
                str(item_data["unit_price"])
            )

            if product.company_id != company.id:
                raise ValidationError(
                    "Invalid product for this company."
                )

            if not product.is_active:
                raise ValidationError(
                    f"{product.name} is inactive."
                )

            if not batch:
                raise ValidationError(
                    "Every purchase item must have a product batch."
                )

            if batch.company_id != company.id:
                raise ValidationError(
                    "Invalid batch for this company."
                )

            if batch.product_id != product.id:
                raise ValidationError(
                    f"Batch does not belong to {product.name}."
                )

            if quantity <= 0:
                raise ValidationError(
                    "Purchase quantity must be greater than zero."
                )

            if unit_price < 0:
                raise ValidationError(
                    "Purchase price cannot be negative."
                )

            PurchaseItem.objects.create(
                company=company,
                purchase=purchase,
                product=product,
                batch=batch,
                quantity=quantity,
                unit_price=unit_price,
            )

        purchase.refresh_from_db()
        return purchase


# ============================================================
# PURCHASE RECEIVING
# ============================================================


def receive_purchase(purchase_id, company):

    with transaction.atomic():

        purchase = (
            Purchase.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=purchase_id)
        )

        if purchase.status != "DRAFT":
            raise ValidationError(
                "Only draft purchases can be received."
            )

        items = list(
            PurchaseItem.objects
            .select_for_update()
            .filter(
                purchase=purchase,
                company=company
            )
            .select_related("batch", "product")
        )

        if not items:
            raise ValidationError(
                "Cannot receive a purchase without items."
            )

        today = timezone.localdate()

        for item in items:

            if not item.batch_id:
                raise ValidationError(
                    f"Purchase item for {item.product.name} "
                    "has no batch."
                )

            batch = (
                ProductBatch.objects
                .select_for_update()
                .get(
                    pk=item.batch_id,
                    company=company
                )
            )

            if batch.product_id != item.product_id:
                raise ValidationError(
                    f"Batch does not belong to {item.product.name}."
                )

            if batch.expiry_date < today:
                raise ValidationError(
                    f"Cannot receive expired batch: "
                    f"{batch.batch_number}."
                )

            # Update batch purchase price
            batch.purchase_price = item.unit_price

            # Increase stock quantities
            batch.quantity += item.quantity
            batch.available_quantity += item.quantity

            if batch.available_quantity > batch.quantity:
                raise ValidationError(
                    f"Invalid stock quantity for batch "
                    f"{batch.batch_number}."
                )

            batch.save(
                update_fields=[
                    "quantity",
                    "available_quantity",
                    "purchase_price",
                ]
            )

        purchase.status = "RECEIVED"
        purchase.save(update_fields=["status"])

        return purchase



# ============================================================
# PURCHASE CANCELLATION
# ============================================================

def cancel_purchase(purchase_id, company):

    with transaction.atomic():

        purchase = (
            Purchase.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=purchase_id)
        )

        if purchase.status == "CANCELLED":
            raise ValidationError(
                "Purchase is already cancelled."
            )

        if purchase.status == "DRAFT":
            purchase.status = "CANCELLED"
            purchase.save(update_fields=["status"])
            return purchase

        if purchase.status != "RECEIVED":
            raise ValidationError(
                "Invalid purchase status."
            )

        items = list(
            PurchaseItem.objects
            .select_for_update()
            .filter(
                purchase=purchase,
                company=company
            )
        )

        if not items:
            raise ValidationError(
                "Purchase has no items."
            )

        for item in items:

            if not item.batch_id:
                raise ValidationError(
                    "Purchase item has no batch."
                )

            batch = (
                ProductBatch.objects
                .select_for_update()
                .get(
                    pk=item.batch_id,
                    company=company
                )
            )

            if batch.available_quantity < item.quantity:
                raise ValidationError(
                    f"Cannot cancel purchase. Stock from batch "
                    f"{batch.batch_number} has already been sold or used."
                )

            if batch.quantity < item.quantity:
                raise ValidationError(
                    f"Invalid quantity for batch {batch.batch_number}."
                )

            batch.quantity -= item.quantity
            batch.available_quantity -= item.quantity

            batch.save(
                update_fields=[
                    "quantity",
                    "available_quantity"
                ]
            )

        purchase.status = "CANCELLED"
        purchase.save(update_fields=["status"])

        return purchase


# ============================================================
# SALE CREATION
# ============================================================

def create_sale(company, sale_data, items_data):
    """
    Create a draft sale.
    No stock is deducted until confirm_sale() is called.
    """

    with transaction.atomic():

        if not items_data:
            raise ValidationError(
                "Sale must contain at least one item."
            )

        sale_data = dict(sale_data)

        customer = sale_data.get("customer")

        if customer and customer.company_id != company.id:
            raise ValidationError(
                "Invalid customer for this company."
            )

        sale_data.pop("company", None)
        sale_data.pop("status", None)
        sale_data.pop("paid_amount", None)
        sale_data.pop("payment_status", None)

        sale = Sale.objects.create(
            company=company,
            status="DRAFT",
            paid_amount=Decimal("0.00"),
            payment_status="UNPAID",
            **sale_data
        )

        for item_data in items_data:

            product = item_data["product"]
            quantity = item_data["quantity"]

            unit_price = Decimal(
                str(
                    item_data.get(
                        "unit_price",
                        product.selling_price
                    )
                )
            )

            if product.company_id != company.id:
                raise ValidationError(
                    "Invalid product for this company."
                )

            if not product.is_active:
                raise ValidationError(
                    f"{product.name} is inactive."
                )

            if quantity <= 0:
                raise ValidationError(
                    "Quantity must be greater than zero."
                )

            if unit_price < 0:
                raise ValidationError(
                    "Unit price cannot be negative."
                )

            SaleItem.objects.create(
                company=company,
                sale=sale,
                product=product,
                batch=None,
                quantity=quantity,
                unit_price=unit_price,
                cost_price=Decimal("0.00"),
            )

        sale.refresh_from_db()

        if sale.discount_amount > sale.subtotal:
            raise ValidationError(
                "Discount cannot exceed the sale subtotal."
            )

        return sale




def money(value):
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )


def get_financial_year(sale_date):
    if sale_date.month >= 4:
        start_year = sale_date.year
    else:
        start_year = sale_date.year - 1

    return f"{start_year}-{str(start_year + 1)[-2:]}"


def generate_invoice_number(company, sale_date):
    # Lock the company row to prevent concurrent invoice numbering.
    from accounts.models import Company

    Company.objects.select_for_update().get(pk=company.pk)

    financial_year = get_financial_year(sale_date)

    sequence, created = InvoiceSequence.objects.get_or_create(
        company=company,
        financial_year=financial_year,
        defaults={"last_number": 0}
    )

    sequence = InvoiceSequence.objects.select_for_update().get(
        pk=sequence.pk
    )

    sequence.last_number += 1
    sequence.save(update_fields=["last_number"])

    return f"INV/{financial_year}/{sequence.last_number:06d}"


def calculate_item_gst(company, customer, product, taxable_amount):
    taxable_amount = money(taxable_amount)

    if not company.gst_enabled:
        return {
            "gst_rate": Decimal("0.00"),
            "taxable_amount": taxable_amount,
            "cgst_amount": Decimal("0.00"),
            "sgst_amount": Decimal("0.00"),
            "igst_amount": Decimal("0.00"),
        }

    if not company.gst_state_code:
        raise ValidationError(
            "Company GST state code is required."
        )

    customer_state = (
        customer.state_code if customer else company.gst_state_code
    )

    if not customer_state:
        raise ValidationError(
            "Customer state code is required for GST calculation."
        )

    gst_rate = Decimal(str(product.gst_rate))

    if gst_rate < 0 or gst_rate > 100:
        raise ValidationError(
            f"Invalid GST rate for {product.name}."
        )

    total_tax = money(
        taxable_amount * gst_rate / Decimal("100")
    )

    if customer_state == company.gst_state_code:
        cgst = money(total_tax / Decimal("2"))
        sgst = total_tax - cgst
        igst = Decimal("0.00")
    else:
        cgst = Decimal("0.00")
        sgst = Decimal("0.00")
        igst = total_tax

    return {
        "gst_rate": gst_rate,
        "taxable_amount": taxable_amount,
        "cgst_amount": cgst,
        "sgst_amount": sgst,
        "igst_amount": igst,
    }

# ============================================================
# SALE CONFIRMATION - FEFO
# ============================================================


def confirm_sale(sale_id, company):
    """
    Confirm a draft sale, allocate stock using FEFO,
    calculate GST and generate a company-specific invoice.
    """

    with transaction.atomic():

        sale = (
            Sale.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=sale_id)
        )

        if sale.status != "DRAFT":
            raise ValidationError(
                "Only draft sales can be confirmed."
            )

        items = list(
            SaleItem.objects
            .select_for_update()
            .filter(
                sale=sale,
                company=company,
                batch__isnull=True
            )
            .select_related("product")
            .order_by("id")
        )

        if not items:
            raise ValidationError(
                "Draft sale has no unallocated items."
            )

        all_items = SaleItem.objects.filter(
            sale=sale,
            company=company
        ).count()

        if all_items != len(items):
            raise ValidationError(
                "Sale contains previously allocated items."
            )

        subtotal = sum(
            (item.line_total for item in items),
            Decimal("0.00")
        )

        discount = money(sale.discount_amount)

        if discount < 0 or discount > subtotal:
            raise ValidationError(
                "Invalid sale discount."
            )

        # Allocate discount proportionally to each product.
        total_taxable = Decimal("0.00")
        total_cgst = Decimal("0.00")
        total_sgst = Decimal("0.00")
        total_igst = Decimal("0.00")

        remaining_discount = discount

        for index, item in enumerate(items):

            if item.product.company_id != company.id:
                raise ValidationError(
                    "Invalid product for this company."
                )

            if index == len(items) - 1:
                item_discount = remaining_discount
            elif subtotal > 0:
                item_discount = money(
                    discount * item.line_total / subtotal
                )
                remaining_discount -= item_discount
            else:
                item_discount = Decimal("0.00")

            item_taxable = money(
                item.line_total - item_discount
            )

            allocations = allocate_stock_fefo(
                product=item.product,
                company=company,
                requested_quantity=item.quantity
            )

            allocated_discount = Decimal("0.00")

            for allocation_index, allocation in enumerate(allocations):

                batch = allocation["batch"]
                allocated_quantity = allocation["quantity"]

                if allocation_index == len(allocations) - 1:
                    piece_discount = (
                        item_discount - allocated_discount
                    )
                else:
                    piece_discount = money(
                        item_discount
                        * allocated_quantity
                        / item.quantity
                    )
                    allocated_discount += piece_discount

                piece_taxable = money(
                    allocated_quantity * item.unit_price
                    - piece_discount
                )

                gst_data = calculate_item_gst(
                    company=company,
                    customer=sale.customer,
                    product=item.product,
                    taxable_amount=piece_taxable
                )

                SaleItem.objects.create(
                    company=company,
                    sale=sale,
                    product=item.product,
                    batch=batch,
                    quantity=allocated_quantity,
                    unit_price=item.unit_price,
                    cost_price=batch.purchase_price,
                    **gst_data
                )

                total_taxable += gst_data["taxable_amount"]
                total_cgst += gst_data["cgst_amount"]
                total_sgst += gst_data["sgst_amount"]
                total_igst += gst_data["igst_amount"]

            if sum(
                allocation["quantity"] for allocation in allocations
            ) != item.quantity:
                raise ValidationError(
                    f"Stock allocation failed for {item.product.name}."
                )

            item.delete()

        # Save invoice-level tax snapshots.
        sale.taxable_amount = money(total_taxable)
        sale.cgst_amount = money(total_cgst)
        sale.sgst_amount = money(total_sgst)
        sale.igst_amount = money(total_igst)

        sale.invoice_number = generate_invoice_number(
            company,
            sale.sale_date
        )

        sale.status = "CONFIRMED"

        sale.save(
            update_fields=[
                "taxable_amount",
                "cgst_amount",
                "sgst_amount",
                "igst_amount",
                "invoice_number",
                "status",
            ]
        )

        sale.refresh_from_db()

        return sale


# ============================================================
# SALE CANCELLATION - RESTORE STOCK
# ============================================================

def cancel_sale(sale_id, company):

    with transaction.atomic():

        sale = (
            Sale.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=sale_id)
        )

        if sale.status == "CANCELLED":
            raise ValidationError(
                "This sale is already cancelled."
            )

        if sale.status != "CONFIRMED":
            raise ValidationError(
                "Only confirmed sales can be cancelled."
            )

        items = list(
            SaleItem.objects
            .select_for_update()
            .filter(
                sale=sale,
                company=company
            )
        )

        if not items:
            raise ValidationError(
                "Sale has no items to restore."
            )

        for item in items:

            if not item.batch_id:
                raise ValidationError(
                    "Cannot restore stock: sale item has no batch allocation."
                )

            batch = (
                ProductBatch.objects
                .select_for_update()
                .get(
                    pk=item.batch_id,
                    company=company
                )
            )

            batch.available_quantity += item.quantity

            if batch.available_quantity > batch.quantity:
                raise ValidationError(
                    f"Invalid stock restoration for batch "
                    f"{batch.batch_number}."
                )

            batch.save(
                update_fields=["available_quantity"]
            )

        sale.status = "CANCELLED"
        sale.save(update_fields=["status"])

        return sale


# ============================================================
# RECORD SALE PAYMENT
# ============================================================

def record_sale_payment(
    sale_id,
    company,
    amount,
    payment_method,
    transaction_reference="",
    notes=""
):

    with transaction.atomic():

        sale = (
            Sale.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=sale_id)
        )

        if sale.status != "CONFIRMED":
            raise ValidationError(
                "Payments can only be recorded for confirmed sales."
            )

        amount = Decimal(str(amount))

        if amount <= 0:
            raise ValidationError(
                "Payment amount must be greater than zero."
            )

        if payment_method not in dict(Payment.PAYMENT_METHODS):
            raise ValidationError(
                "Invalid payment method."
            )

        balance = sale.balance_due

        if amount > balance:
            raise ValidationError(
                f"Payment exceeds outstanding balance of {balance}."
            )

        Payment.objects.create(
            company=company,
            sale=sale,
            amount=amount,
            payment_method=payment_method,
            payment_type="INCOME",
            category="sale",
            transaction_reference=transaction_reference,
            notes=notes,
        )

        sale.paid_amount += amount

        if sale.paid_amount >= sale.grand_total:
            sale.payment_status = "PAID"
        elif sale.paid_amount > 0:
            sale.payment_status = "PARTIAL"
        else:
            sale.payment_status = "UNPAID"

        sale.save(
            update_fields=[
                "paid_amount",
                "payment_status"
            ]
        )

        return sale


# ============================================================
# SALE PAYMENT REFUND
# ============================================================

def refund_sale_payment(
    sale_id,
    company,
    amount,
    payment_method,
    transaction_reference="",
    notes=""
):

    with transaction.atomic():

        sale = (
            Sale.objects
            .select_for_update()
            .filter(company=company)
            .get(pk=sale_id)
        )

        if sale.status != "CANCELLED":
            raise ValidationError(
                "Only cancelled sales can be refunded."
            )

        amount = Decimal(str(amount))

        if amount <= 0:
            raise ValidationError(
                "Refund amount must be greater than zero."
            )

        if payment_method not in dict(Payment.PAYMENT_METHODS):
            raise ValidationError(
                "Invalid payment method."
            )

        previous_refunds = Payment.objects.filter(
            company=company,
            sale=sale,
            payment_type="REFUND",
        )

        total_refunded = sum(
            previous_refunds.values_list("amount", flat=True),
            Decimal("0.00")
        )

        refundable_amount = (
            sale.paid_amount - total_refunded
        )

        if amount > refundable_amount:
            raise ValidationError(
                f"Refund exceeds refundable amount: "
                f"{refundable_amount}."
            )

        Payment.objects.create(
            company=company,
            sale=sale,
            amount=amount,
            payment_method=payment_method,
            payment_type="REFUND",
            category="sale",
            transaction_reference=transaction_reference,
            notes=notes,
        )

        return {
            "sale": sale,
            "refunded_amount": total_refunded + amount,
            "remaining_refundable": refundable_amount - amount,
        }


# ============================================================
# EXPENSE CREATION
# ============================================================

def create_expense(
    company,
    expense_category,
    title,
    amount,
    expense_date,
    payment_method="CASH",
    transaction_reference="",
    notes=""
):

    with transaction.atomic():

        if expense_category.company_id != company.id:
            raise ValidationError(
                "Invalid expense category for this company."
            )

        amount = Decimal(str(amount))

        if amount <= 0:
            raise ValidationError(
                "Expense amount must be greater than zero."
            )

        if payment_method not in dict(Payment.PAYMENT_METHODS):
            raise ValidationError(
                "Invalid payment method."
            )

        expense = Expense.objects.create(
            company=company,
            expense_category=expense_category,
            title=title,
            amount=amount,
            expense_date=expense_date,
            payment_method=payment_method,
            transaction_reference=transaction_reference,
            notes=notes,
        )

        Payment.objects.create(
            company=company,
            amount=amount,
            payment_method=payment_method,
            payment_type="EXPENSE",
            category="other",
            transaction_reference=transaction_reference,
            notes=f"Expense: {title}. {notes}",
            expense_category=expense_category,
        )

        return expense


# ============================================================
# DASHBOARD SUMMARY
# ============================================================

def get_dashboard_summary(company):

    today = timezone.localdate()
    near_expiry_date = today + timedelta(days=30)

    # Sales

    confirmed_sales = Sale.objects.filter(
        company=company,
        status="CONFIRMED"
    )

    total_sales = Decimal("0.00")
    total_discounts = Decimal("0.00")

    for sale in confirmed_sales:
        total_sales += sale.grand_total
        total_discounts += sale.discount_amount

    today_sales = Decimal("0.00")

    for sale in confirmed_sales.filter(sale_date=today):
        today_sales += sale.grand_total

    # Cost of goods sold

    cogs_result = SaleItem.objects.filter(
        company=company,
        sale__status="CONFIRMED"
    ).aggregate(
        total=Sum(
            ExpressionWrapper(
                F("quantity") * F("cost_price"),
                output_field=DecimalField(
                    max_digits=14,
                    decimal_places=2
                )
            )
        )
    )

    cost_of_goods_sold = (
        cogs_result["total"] or Decimal("0.00")
    )

    # Purchases

    purchase_result = PurchaseItem.objects.filter(
        company=company,
        purchase__status="RECEIVED"
    ).aggregate(
        total=Sum("line_total")
    )

    total_purchases = (
        purchase_result["total"] or Decimal("0.00")
    )

    # Expenses

    expense_result = Expense.objects.filter(
        company=company
    ).aggregate(
        total=Sum("amount")
    )

    total_expenses = (
        expense_result["total"] or Decimal("0.00")
    )

    # Estimated profit

    gross_profit = total_sales - cost_of_goods_sold
    net_profit = gross_profit - total_expenses

    # Low stock
    # Expired batches are excluded from sellable stock.

    products = Product.objects.filter(
        company=company,
        is_active=True
    ).annotate(
        stock_quantity=Sum(
            "batches__available_quantity",
            filter=Q(batches__expiry_date__gte=today)
        )
    )

    low_stock_products = products.filter(
        stock_quantity__lte=F("reorder_level")
    )

    # Expired batches

    expired_batches = ProductBatch.objects.filter(
        company=company,
        available_quantity__gt=0,
        expiry_date__lt=today
    ).select_related("product")

    # Batches expiring within 30 days

    expiring_batches = ProductBatch.objects.filter(
        company=company,
        available_quantity__gt=0,
        expiry_date__gte=today,
        expiry_date__lte=near_expiry_date
    ).select_related("product")

    return {
        "total_sales": total_sales,
        "total_discounts": total_discounts,
        "today_sales": today_sales,
        "total_purchases": total_purchases,
        "total_expenses": total_expenses,
        "cost_of_goods_sold": cost_of_goods_sold,
        "gross_profit": gross_profit,
        "net_profit": net_profit,
        "low_stock_count": low_stock_products.count(),
        "expired_batch_count": expired_batches.count(),
        "expiring_batch_count": expiring_batches.count(),
    }
