from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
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

class Coupon(CompanyOwnedModel):
    DISCOUNT_CHOICES = [
        ('percentage', 'Percentage'),
        ('fixed', 'Fixed Amount'),
    ]

    code = models.CharField(max_length=50)
    discount_type = models.CharField(max_length=20, choices=DISCOUNT_CHOICES)
    discount_value = models.DecimalField(max_digits=10, decimal_places=2)
    min_purchase_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    valid_from = models.DateTimeField(default=timezone.now)
    valid_to = models.DateTimeField()
    
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    used_count = models.PositiveIntegerField(default=0)
    
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def is_valid(self, subtotal=0):
        now = timezone.now()
        if not self.active:
            return False, "Coupon is inactive"
        if now < self.valid_from:
            return False, "Coupon is not yet valid"
        if now > self.valid_to:
            return False, "Coupon has expired"
        if self.usage_limit and self.used_count >= self.usage_limit:
            return False, "Coupon usage limit reached"
        if Decimal(str(subtotal)) < self.min_purchase_amount:
            return False, f"Minimum purchase of ₹{self.min_purchase_amount} required"
        return True, ""

    def calculate_discount(self, subtotal):
        
        subtotal = Decimal(str(subtotal))

        if self.discount_type == "percentage":

            discount = (
                subtotal * self.discount_value
            ) / Decimal("100")

        else:

            discount = self.discount_value

        discount = min(discount, subtotal)

        return discount.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

    def __str__(self):
        return f"{self.code} ({self.discount_value}{'%' if self.discount_type == 'percentage' else ' off'})"


    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "code"],
            name="unique_company_coupon_code",
        ),
    ]

class Customer(CompanyOwnedModel):
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)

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
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    colour = models.CharField(max_length=50)
    description = models.TextField()
    image = models.ImageField(upload_to='rental_items/', blank=True, null=True)
    rental_price = models.DecimalField(max_digits=10, decimal_places=2)
    code = models.CharField(max_length=20,blank=True)
    size_variants = models.JSONField(default=list, blank=True, null=True)

    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "code"],
            name="unique_company_product_code",
        ),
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
                    self.category.prefix,
                )

            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"

    @property
    def total_stock(self):
        return self.units.filter(
            company_id=self.company_id
        ).count()

    @property
    def available_stock(self):
        return self.units.filter(
            company_id=self.company_id,
            status="available"
        ).count()

    @property
    def is_available(self):
        return self.available_stock > 0

    @property
    def total_rented_times(self):
        return self.rentalitem_set.filter(
            company_id=self.company_id
        ).count()

    def get_stock_data(self):
        units = list(
            self.units.filter(
                company_id=self.company_id
            )
        )
        unit_sizes = {}
        for u in units:
            s = u.size or "Free Size"
            if s not in unit_sizes:
                unit_sizes[s] = {"total": 0, "available": 0}
            unit_sizes[s]["total"] += 1
            if u.status == "available":
                unit_sizes[s]["available"] += 1

        result = []
        seen_sizes = set()

        if self.size_variants and isinstance(self.size_variants, list):
            for variant in self.size_variants:
                if not isinstance(variant, dict):
                    continue
                size_name = (variant.get("size") or "").strip() or "Free Size"
                if size_name in seen_sizes:
                    continue
                seen_sizes.add(size_name)

                if size_name in unit_sizes:
                    total_qty = unit_sizes[size_name]["total"]
                    avail_qty = unit_sizes[size_name]["available"]
                else:
                    total_qty = max(0, int(variant.get("qty", 0)))
                    avail_qty = 0

                result.append({
                    "size": size_name,
                    "qty": total_qty,
                    "available_qty": avail_qty,
                    "stock_status": "In Stock" if avail_qty > 0 else "Out of Stock",
                    "is_in_stock": avail_qty > 0,
                })

        for size_name, counts in unit_sizes.items():
            if size_name not in seen_sizes:
                seen_sizes.add(size_name)
                avail_qty = counts["available"]
                result.append({
                    "size": size_name,
                    "qty": counts["total"],
                    "available_qty": avail_qty,
                    "stock_status": "In Stock" if avail_qty > 0 else "Out of Stock",
                    "is_in_stock": avail_qty > 0,
                })

        if not result:
            result.append({
                "size": "Free Size",
                "qty": 0,
                "available_qty": 0,
                "stock_status": "Out of Stock",
                "is_in_stock": False,
            })

        return result

class PhysicalUnit(CompanyOwnedModel):
    STATUS_CHOICES = [
        ('available', 'Available'),
        ('rented', 'Rented'),
        ('washing', 'In Washing'),
        ('repair', 'Under Repair'),
        ('restoration_pending', 'Restoration Pending'),
        ('damaged', 'Damaged'),
        ('retired', 'Retired'),
    ]
    
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='units')
    unit_id = models.CharField(max_length=50)

    barcode = models.CharField(
        max_length=50,
        null=True,
        blank=True,
    )
    barcode_generated_at = models.DateTimeField(null=True, blank=True)
    size = models.CharField(max_length=20, default='Free Size')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available', db_index=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "unit_id"],
            name="unique_company_unit_id",
        ),

        models.UniqueConstraint(
            fields=["company", "barcode"],
            name="unique_company_barcode",
        ),
    ]

    def save(self, *args, **kwargs):
        from django.utils import timezone
        if not self.barcode:
            self.barcode = self.unit_id
            self.barcode_generated_at = timezone.now()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} - {self.unit_id} ({self.size})"


class AlterationType(CompanyOwnedModel):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name
    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "name"],
            name="unique_company_alteration_type",
        ),
    ]

class Alteration(CompanyOwnedModel):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('IN_PROGRESS', 'In Progress'),
        ('COMPLETED', 'Completed'),
        ('DELIVERED', 'Delivered'),
    ]

    booking = models.ForeignKey('RentalBooking', on_delete=models.CASCADE, related_name='alterations')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    alteration_type = models.ForeignKey(AlterationType, on_delete=models.PROTECT, null=True, blank=True)
    alteration_area = models.CharField(max_length=50, blank=True, null=True)
    restore_after_return = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    expected_completion_date = models.DateField()
    completed_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.alteration_type.name} for {self.product.name} (Booking #{self.booking.id})"

class Payment(CompanyOwnedModel):
    PAYMENT_METHODS = [
        ('CASH', 'Cash'),
        ('UPI', 'UPI'),
        ('BANK_TRANSFER', 'Bank Transfer'),
    ]
    
    PAYMENT_TYPES = [
        ('INCOME', 'Income'),
        ('EXPENSE', 'Expense'),
        ('REFUND', 'Refund'),
    ]

    CATEGORY = [
        ('rental', 'Rental'),
        ('purchase', 'Material Purchase'),
        ('stitching', 'Stitching'),
        ('accessory', 'Accessory Sale'),
        ('deposit', 'Security Deposit'),
        ('salary', 'Salary'),
        ('rent', 'Rent'),
        ('utilities', 'Utilities'),
        ('other', 'Other'),
        ('damage', 'Damage Deduction'),
    ]

    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS)
    payment_type = models.CharField(max_length=10, choices=PAYMENT_TYPES, default='INCOME')
    transaction_reference = models.CharField(max_length=255, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    rental_booking = models.ForeignKey('RentalBooking', on_delete=models.CASCADE, null=True, blank=True, related_name='payments')
    stitching_order = models.ForeignKey('StitchingOrder', on_delete=models.CASCADE, null=True, blank=True, related_name='payments')
    accessory_sale = models.ForeignKey('AccessorySale', on_delete=models.CASCADE, null=True, blank=True, related_name='payments')
    
    expense_category = models.CharField(max_length=50, blank=True, null=True)

    def save(self, *args, **kwargs):
    
        if not self.company_id:

            raise ValidationError(
                "Company is required."
            )

        if (
            self.rental_booking_id
            and self.rental_booking.company_id != self.company_id
        ):

            raise ValidationError(
                "Rental booking does not belong to this company."
            )

        if (
            self.stitching_order_id
            and self.stitching_order.company_id != self.company_id
        ):

            raise ValidationError(
                "Stitching order does not belong to this company."
            )

        if (
            self.accessory_sale_id
            and self.accessory_sale.company_id != self.company_id
        ):

            raise ValidationError(
                "Accessory sale does not belong to this company."
            )

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.payment_type} - {self.amount} ({self.payment_method})"


class RentalBooking(CompanyOwnedModel):

    BOOKING_TYPE_CHOICES = [
        ('IMMEDIATE', 'Immediate'),
        ('PRE_BOOKING', 'Pre-Booking'),
    ]
    STATUS_CHOICES = [
        ('PRE_BOOKED', 'Pre-Booked'),
        ('READY_FOR_PICKUP', 'Ready for Pickup'),
        ('ACTIVE', 'Active'),
        ('RETURNED', 'Returned'),
        ('CANCELLED', 'Cancelled'),
    ]

    booking_type = models.CharField(max_length=20, choices=BOOKING_TYPE_CHOICES, default='IMMEDIATE')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ACTIVE')
    booking_date = models.DateTimeField(default=timezone.now)
    last_reminder_sent_on = models.DateField(null=True,blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)

    rental_date = models.DateField(db_index=True)
    return_date = models.DateField(db_index=True)
    number_of_days = models.PositiveIntegerField(blank=True, null=True)

    rental_amount = models.DecimalField(max_digits=10, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, null=True, blank=True)
    

    is_returned = models.BooleanField(default=False, db_index=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    # Cancellation details

    cancelled_at = models.DateTimeField(
        null=True,
        blank=True
    )

    cancellation_reason = models.CharField(
        max_length=500,
        blank=True,
        default=""
    )

    # Security Deposit Logic
    security_deposit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    deposit_status = models.CharField(
        max_length=20, 
        choices=[
            ('held', 'Held'), 
            ('refunded', 'Refunded'), 
            ('deducted', 'Deducted'), 
            ('partially_refunded', 'Partially Refunded')
        ],
        default='held'
    )
    refunded_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    deducted_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    damage_notes = models.TextField(blank=True, null=True)

    def save(self, *args, **kwargs):
        if self.rental_date and self.return_date:
            self.number_of_days = (self.return_date - self.rental_date).days
        super().save(*args, **kwargs)

    @transaction.atomic
    def mark_as_returned(self, next_status="available"):

        if self.is_returned:
            return

        restoration_product_ids = set(
            self.alterations.filter(
                company_id=self.company_id,
                product__company_id=self.company_id,
                restore_after_return=True
            ).values_list("product_id", flat=True)
        )

        self.is_returned = True
        self.status = "RETURNED"
        self.returned_at = timezone.now()

        items = self.items.filter(
            company_id=self.company_id,
            product__company_id=self.company_id
        )

        for item in items:

            if not item.unit_id:
                continue

            unit_status = next_status

            if item.product_id in restoration_product_ids:
                unit_status = "restoration_pending"

            PhysicalUnit.objects.filter(
                id=item.unit_id,
                company_id=self.company_id,
                product_id=item.product_id
            ).update(
                status=unit_status
            )

        self.save()

    @property
    def advance_paid(self):

        payments = self.payments.filter(
            company_id=self.company_id
        ).exclude(
            expense_category__in=[
                "deposit",
                "damage"
            ]
        ).exclude(
            expense_category="rental",
            notes__startswith="Damage deduction for Rental #"
        )

        income = sum(
            (
                p.amount
                for p in payments
                if p.payment_type == "INCOME"
            ),
            Decimal("0")
        )

        refunds = sum(
            (
                p.amount
                for p in payments
                if p.payment_type == "REFUND"
            ),
            Decimal("0")
        )

        return income - refunds

    @property
    def due_amount(self):

        if self.status == "CANCELLED":
            return Decimal("0")

        return (
            self.rental_amount - self.discount_amount
        ) - self.advance_paid


class Material(CompanyOwnedModel):
    code = models.CharField(max_length=20,blank=True)
    name = models.CharField(max_length=255)
    description = models.TextField()
    image = models.ImageField(upload_to='materials/', blank=True, null=True)
    price_per_meter = models.DecimalField(max_digits=10, decimal_places=2)
    colour = models.CharField(max_length=50)
    total_stock = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    available_stock = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "code"],
            name="unique_company_material_code",
        ),
    ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        
        if not self.company_id:
            raise ValidationError("Company is required.")

        with transaction.atomic():

            if not self.code:

                Company.objects.select_for_update().get(
                    pk=self.company_id
                )

                self.code = generate_company_code(
                    Material,
                    self.company_id,
                    "MAT",
                )

            super().save(*args, **kwargs)

class MaterialPurchase(CompanyOwnedModel):
    material = models.ForeignKey(Material, on_delete=models.CASCADE)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    cost_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    total_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True)
    purchase_date = models.DateField(auto_now_add=True)

    def save(self, *args, **kwargs):
    
        if self.company_id != self.material.company_id:
            raise ValidationError(
                "Material does not belong to this company."
            )

        self.total_cost = self.quantity * self.cost_per_unit

        is_new = self.pk is None

        super().save(*args, **kwargs)

        if is_new:

            self.material.total_stock += self.quantity
            self.material.available_stock += self.quantity

            self.material.save()

    def __str__(self):
        return f"{self.material.name} - {self.quantity}"

class StitchingOrder(CompanyOwnedModel):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_progress', 'In Progress'),
        ('ready', 'Ready'),
        ('delivered', 'Delivered'),
    ]

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)
    material = models.ForeignKey(Material, on_delete=models.SET_NULL, null=True)
    outfit_type = models.CharField(max_length=100)
    material_used = models.DecimalField(max_digits=10, decimal_places=2, help_text="in meters", default=0)
    measurements_taken = models.BooleanField(default=False)
    order_date = models.DateField()
    delivery_date = models.DateField()
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, null=True, blank=True)
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')

    def __str__(self):
        return f"{self.customer.name} - {self.outfit_type}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    @property
    def advance_payment(self):

        payments = self.payments.filter(
            company_id=self.company_id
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

        return income - refunds

    @property
    def due_amount(self):

        return (
            self.total_amount - self.discount_amount
        ) - self.advance_payment



from django.db.models.functions import Lower


class AccessoryCategory(CompanyOwnedModel):

    name = models.CharField(max_length=100)

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = ["name"]

        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "company",
                name="unique_company_accessory_category"
            )
        ]

    def __str__(self):
        return self.name

class Accessory(CompanyOwnedModel):
    code = models.CharField(max_length=20,blank=True)
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=100) 
    description = models.TextField(blank=True, null=True)
    image = models.ImageField(upload_to='accessories/', blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    class Meta:
        constraints = [
        models.UniqueConstraint(
            fields=["company", "code"],
            name="unique_company_accessory_code",
        ),
    ]

    def save(self, *args, **kwargs):
        
        if not self.company_id:
            raise ValidationError("Company is required.")

        with transaction.atomic():

            if not self.code:

                Company.objects.select_for_update().get(
                    pk=self.company_id
                )

                self.code = generate_company_code(
                    Accessory,
                    self.company_id,
                    "ACC",
                )

            super().save(*args, **kwargs)

    def __str__(self):
        return self.name

class AccessorySale(CompanyOwnedModel):
    accessory = models.ForeignKey(Accessory, on_delete=models.CASCADE)
    customer_name = models.CharField(max_length=255)
    customer_phone = models.CharField(max_length=20, blank=True, null=True)
    customer_email = models.EmailField(blank=True, null=True)
    customer_address = models.TextField(blank=True, null=True)
    quantity = models.PositiveIntegerField()
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, null=True, blank=True)
    
    total_price = models.DecimalField(max_digits=10, decimal_places=2)
    sale_date = models.DateField(auto_now_add=True)

    @transaction.atomic
    def save(self, *args, **kwargs):

        if not self.company_id:
            raise ValidationError("Company is required.")

        if self.quantity <= 0:
            raise ValidationError(
                "Quantity must be greater than zero."
            )

        if (
            self.coupon_id
            and self.coupon.company_id != self.company_id
        ):
            raise ValidationError(
                "Coupon does not belong to this company."
            )

        if self.pk:

            old_sale = AccessorySale.objects.select_for_update().get(
                pk=self.pk,
                company_id=self.company_id,
                accessory_id=self.accessory_id
            )

            stock_diff = self.quantity - old_sale.quantity

        else:
            stock_diff = self.quantity

        accessory = Accessory.objects.select_for_update().get(
            pk=self.accessory_id,
            company_id=self.company_id
        )

        if accessory.stock < stock_diff:

            raise ValidationError(
                "Not enough stock available"
            )

        accessory.stock -= stock_diff
        accessory.save()

        self.accessory = accessory

        super().save(*args, **kwargs)

    @transaction.atomic
    def delete(self, *args, **kwargs):

        sale = AccessorySale.objects.select_for_update().get(
            pk=self.pk,
            company_id=self.company_id
        )

        accessory = Accessory.objects.select_for_update().get(
            pk=sale.accessory_id,
            company_id=self.company_id
        )

        accessory.stock += sale.quantity

        accessory.save()

        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.customer_name} - {self.accessory.name}"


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

class RentalItem(CompanyOwnedModel):
    booking = models.ForeignKey(RentalBooking, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    unit = models.ForeignKey(PhysicalUnit, on_delete=models.SET_NULL, null=True, blank=True)

    def clean(self):
        if self.unit and self.unit.status != 'available' and not self.pk and getattr(self, 'booking', None) and self.booking.status == 'ACTIVE':
            raise ValidationError(f"Unit {self.unit.unit_id} is not available for active booking")

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and self.unit and self.booking.status == 'ACTIVE':
            self.unit.status = 'rented'
            self.unit.save()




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