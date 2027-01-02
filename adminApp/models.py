from django.db import models
from django.core.exceptions import ValidationError
from decimal import Decimal
from django.contrib.auth.hashers import make_password, check_password
from django.db import transaction
from accounts.models import Company
from django.db.models.functions import Lower

def generate_company_code(model, company_id, prefix):
    
    codes = model.objects.filter(
        company_id=company_id,
        code__startswith=prefix,
    ).values_list("code", flat=True)

    numbers = []

    for code in codes:

        suffix = code[len(prefix):]

        if suffix.isdigit():
            numbers.append(int(suffix))

    next_number = max(numbers, default=0) + 1

    return f"{prefix}{next_number:03d}"



class CompanyOwnedModel(models.Model):
    
    company = models.ForeignKey(
        "accounts.Company",
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_records",
    )

    class Meta:
        abstract = True


class Customer(CompanyOwnedModel):
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)


    gstin = models.CharField(
    max_length=15,
    blank=True,
    default=""
    )

    state_code = models.CharField(
        max_length=2,
        blank=True,
        default=""
    )

    address = models.TextField(blank=True)
    def __str__(self):
        return f"{self.name} ({self.phone})"

    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "phone"],
            name="unique_company_customer_phone",
        ),
    ]

class Category(CompanyOwnedModel):
    name = models.CharField(max_length=100)
    prefix = models.CharField(max_length=10)

    def __str__(self):
        return f"{self.name} ({self.prefix})"
    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "name"],
            name="unique_company_category_name",
        ),

        models.UniqueConstraint(
            fields=["company", "prefix"],
            name="unique_company_category_prefix",
        ),
    ]


class Product(CompanyOwnedModel):
    name = models.CharField(max_length=255)
    size = models.CharField(
        max_length=50,
        blank=True,
        default=""
    )

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products"
    )

    description = models.TextField(blank=True)

    image = models.ImageField(
        upload_to="products/",
        blank=True,
        null=True
    )
    gst_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00")
    )
    code = models.CharField(
        max_length=30,
        blank=True
    )

    purchase_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    selling_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    reorder_level = models.PositiveIntegerField(default=5)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "code"],
                condition=~models.Q(code=""),
                name="unique_company_product_code"
            )
        ]

    def save(self, *args, **kwargs):

        if not self.company_id:
            raise ValidationError("Company is required.")

        if self.category.company_id != self.company_id:
            raise ValidationError(
                "Category does not belong to this company."
            )

        with transaction.atomic():

            if not self.code:

                Company.objects.select_for_update().get(
                    pk=self.company_id
                )

                self.code = generate_company_code(
                    Product,
                    self.company_id,
                    self.category.prefix
                )

            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"



class ExpenseCategory(CompanyOwnedModel):
    
    name = models.CharField(max_length=50)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        ordering = ["name"]

        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "company",
                name="unique_expense_category_per_company"
            )
        ]

    def __str__(self):
        return self.name

class Payment(CompanyOwnedModel):
    
    PAYMENT_METHODS = [
        ("CASH", "Cash"),
        ("UPI", "UPI"),
        ("BANK_TRANSFER", "Bank Transfer"),
        ("CARD", "Card"),
    ]

    PAYMENT_TYPES = [
        ("INCOME", "Income"),
        ("EXPENSE", "Expense"),
        ("REFUND", "Refund"),
    ]

    CATEGORY = [
        ("sale", "Product Sale"),
        ("purchase", "Product Purchase"),
        ("salary", "Salary"),
        ("rent", "Rent"),
        ("utilities", "Utilities"),
        ("other", "Other"),
    ]

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHODS
    )

    payment_type = models.CharField(
        max_length=10,
        choices=PAYMENT_TYPES,
        default="INCOME"
    )

    category = models.CharField(
        max_length=50,
        choices=CATEGORY,
        default="other"
    )

    transaction_reference = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    notes = models.TextField(
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    sale = models.ForeignKey(
        "Sale",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payments"
    )

    expense_category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="payments"
    )

    def clean(self):
        super().clean()

        if self.amount <= 0:
            raise ValidationError(
                "Payment amount must be greater than zero."
            )

        if self.sale_id and self.sale.company_id != self.company_id:
            raise ValidationError(
                "Sale must belong to the same company."
            )

        if (
            self.expense_category_id
            and self.expense_category.company_id != self.company_id
        ):
            raise ValidationError(
                "Expense category must belong to the same company."
            )

    def save(self, *args, **kwargs):

        if not self.company_id:
            raise ValidationError("Company is required.")

        if self.expense_category_id:
            if self.expense_category.company_id != self.company_id:
                raise ValidationError(
                    "Expense category does not belong to this company."
                )

        if self.sale_id:
            if self.sale.company_id != self.company_id:
                raise ValidationError(
                    "Sale does not belong to this company."
                )

        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.payment_type} - "
            f"{self.amount} ({self.payment_method})"
        )


class Expense(CompanyOwnedModel):
    
    expense_category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.PROTECT,
        related_name="expenses"
    )

    title = models.CharField(max_length=255)

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    expense_date = models.DateField()

    payment_method = models.CharField(
        max_length=20,
        choices=Payment.PAYMENT_METHODS,
        default="CASH"
    )

    transaction_reference = models.CharField(
        max_length=255,
        blank=True
    )

    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()

        if self.amount <= 0:
            raise ValidationError(
                "Expense amount must be greater than zero."
            )

        if self.expense_category.company_id != self.company_id:
            raise ValidationError(
                "Expense category must belong to the same company."
            )

    def __str__(self):
        return f"{self.title} - {self.amount}"






class SystemSettings(models.Model):
    is_password_enabled = models.BooleanField(default=False)
    password_hash = models.CharField(max_length=128, blank=True, null=True)

    def set_password(self, raw_password):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password_hash)

    @classmethod
    def get_settings(cls):
        settings, created = cls.objects.get_or_create(id=1)
        return settings



class Supplier(CompanyOwnedModel):
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)
    address = models.TextField(blank=True)
    gst_number = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "name", "phone"],
                name="unique_company_supplier"
            )
        ]




class ProductBatch(CompanyOwnedModel):

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="batches"
    )

    batch_number = models.CharField(max_length=100)

    manufacturing_date = models.DateField(
        blank=True,
        null=True
    )

    expiry_date = models.DateField()

    purchase_price = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    selling_price = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    quantity = models.PositiveIntegerField(default=0)

    available_quantity = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date"]

        constraints = [
            models.UniqueConstraint(
                fields=["company", "product", "batch_number"],
                name="unique_company_product_batch"
            )
        ]

    def clean(self):
        super().clean()

        if self.product_id and self.product.company_id != self.company_id:
            raise ValidationError("Product must belong to the same company.")

        if self.quantity < 0:
            raise ValidationError("Quantity cannot be negative.")

        if self.available_quantity < 0:
            raise ValidationError("Available quantity cannot be negative.")

        if self.available_quantity > self.quantity:
            raise ValidationError(
                "Available quantity cannot exceed total quantity."
            )

        if (
            self.manufacturing_date
            and self.expiry_date
            and self.manufacturing_date > self.expiry_date
        ):
            raise ValidationError(
                "Manufacturing date cannot be after expiry date."
            )
    def __str__(self):
        return f"{self.product.name} - {self.batch_number}"



class Purchase(CompanyOwnedModel):

    STATUS_CHOICES = [
        ("DRAFT", "Draft"),
        ("RECEIVED", "Received"),
        ("CANCELLED", "Cancelled"),
    ]

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="purchases"
    )

    invoice_number = models.CharField(
        max_length=100,
        blank=True
    )

    purchase_date = models.DateField()

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="DRAFT"
    )

    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()

        if self.supplier_id and self.supplier.company_id != self.company_id:
            raise ValidationError(
                "Supplier does not belong to this company."
            )

    @property
    def total_amount(self):
        return sum(
            (item.line_total for item in self.items.all()),
            Decimal("0.00")
        )

    def __str__(self):
        return f"Purchase #{self.pk} - {self.supplier.name}"

class PurchaseItem(CompanyOwnedModel):

    purchase = models.ForeignKey(
        Purchase,
        on_delete=models.CASCADE,
        related_name="items"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="purchase_items"
    )

    batch = models.ForeignKey(
        ProductBatch,
        on_delete=models.PROTECT,
        related_name="purchase_items"
    )

    quantity = models.PositiveIntegerField()

    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    line_total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    def clean(self):
        super().clean()
        if self.purchase.company_id != self.company_id:
            raise ValidationError("Invalid purchase company.")

        if self.product.company_id != self.company_id:
            raise ValidationError("Invalid product company.")

        if self.batch.company_id != self.company_id:
            raise ValidationError("Invalid batch company.")

        if self.batch.product_id != self.product_id:
            raise ValidationError(
                "Batch does not belong to this product."
            )

        if self.quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")

        if self.unit_price < 0:
            raise ValidationError("Unit price cannot be negative.")

    def save(self, *args, **kwargs):
        self.line_total = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} x {self.quantity}"



class Sale(CompanyOwnedModel):


    STATUS_CHOICES = [
        ("DRAFT", "Draft"),
        ("CONFIRMED", "Confirmed"),
        ("CANCELLED", "Cancelled"),
    ]

    PAYMENT_STATUS_CHOICES = [
        ("UNPAID", "Unpaid"),
        ("PARTIAL", "Partially Paid"),
        ("PAID", "Paid"),
    ]

    customer = models.ForeignKey(
        Customer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sales"
    )

    invoice_number = models.CharField(
        max_length=50,
        blank=True
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="DRAFT"
    )
    sale_date = models.DateField()

    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    paid_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default="UNPAID"
    )



    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    cgst_amount = models.DecimalField(
    max_digits=12,
    decimal_places=2,
    default=Decimal("0.00")
    )

    sgst_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    igst_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    taxable_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    @property
    def subtotal(self):
        return sum(
            (item.line_total for item in self.items.all()),
            Decimal("0.00")
        )

    @property
    def grand_total(self):
        return max(
            Decimal("0.00"),
            self.subtotal
            - self.discount_amount
            + self.cgst_amount
            + self.sgst_amount
            + self.igst_amount
        )

    @property
    def balance_due(self):
        return max(
            Decimal("0.00"),
            self.grand_total - self.paid_amount
        )

    def clean(self):
        super().clean()

        if self.customer_id and self.customer.company_id != self.company_id:
            raise ValidationError(
                "Customer must belong to the same company."
            )

        if self.discount_amount < 0:
            raise ValidationError(
                "Discount amount cannot be negative."
            )

        if self.paid_amount < 0:
            raise ValidationError(
                "Paid amount cannot be negative."
            )

        if self.paid_amount > self.grand_total:
            raise ValidationError(
                "Paid amount cannot exceed the grand total."
            )

    def __str__(self):
        return f"Sale #{self.pk}"



class InvoiceSequence(models.Model):
    company = models.ForeignKey(
        "accounts.Company",
        on_delete=models.PROTECT,
        related_name="invoice_sequences"
    )

    financial_year = models.CharField(max_length=9)

    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "financial_year"],
                name="unique_company_invoice_financial_year"
            )
        ]

    def __str__(self):
        return f"{self.company_id} - {self.financial_year}"


class SaleItem(CompanyOwnedModel):

    sale = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name="items"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="sale_items"
    )

    batch = models.ForeignKey(
        ProductBatch,
        on_delete=models.PROTECT,
        related_name="sale_items",
        null=True,
        blank=True
    )
    cost_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    quantity = models.PositiveIntegerField()

    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    line_total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    gst_rate = models.DecimalField(
    max_digits=5,
    decimal_places=2,
    default=Decimal("0.00")
    )

    taxable_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    cgst_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    sgst_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    igst_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    def clean(self):
        super().clean()

        if self.sale.company_id != self.company_id:
            raise ValidationError("Invalid sale company.")

        if self.product.company_id != self.company_id:
            raise ValidationError("Invalid product company.")

        if self.batch_id:
            if self.batch.company_id != self.company_id:
                raise ValidationError("Invalid batch company.")

            if self.batch.product_id != self.product_id:
                raise ValidationError(
                    "Batch does not belong to this product."
                )

        if self.quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")

        if self.unit_price < 0 or self.cost_price < 0:
            raise ValidationError("Prices cannot be negative.")

    def save(self, *args, **kwargs):
        self.line_total = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} x {self.quantity}"
