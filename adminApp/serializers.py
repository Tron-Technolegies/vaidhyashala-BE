from rest_framework import serializers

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


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        exclude = ("company",)

    def validate_state_code(self, value):
        value = (value or "").strip()

        if value and (
            len(value) != 2 or not value.isdigit()
        ):
            raise serializers.ValidationError(
                "State code must contain exactly 2 digits."
            )

        company = self.context.get("company")

        if company and company.gst_enabled and not value:
            raise serializers.ValidationError(
                "Customer state code is required when GST is enabled."
            )

        return value


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        exclude = ("company",)



class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(
        source="category.name",
        read_only=True
    )

    total_stock = serializers.SerializerMethodField()
    available_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        exclude = ("company",)
        read_only_fields = (
            "code",
            "created_at",
            "updated_at",
        )

    def get_total_stock(self, obj):
        return sum(
            batch.quantity
            for batch in obj.batches.all()
        )

    def get_available_stock(self, obj):
        return sum(
            batch.available_quantity
            for batch in obj.batches.all()
        )


    def validate(self, attrs):
        attrs = super().validate(attrs)

        company = self.context.get("company")
        request = self.context.get("request")

        if company is None and request is not None:
            company = getattr(request, "company", None)

        name = attrs.get(
            "name",
            self.instance.name if self.instance else ""
        )

        category = attrs.get(
            "category",
            self.instance.category if self.instance else None
        )

        size = attrs.get(
            "size",
            self.instance.size if self.instance else ""
        )

        if company and category and name:
            duplicates = Product.objects.filter(
                company=company,
                category=category,
                name__iexact=name.strip(),
                size__iexact=(size or "").strip()
            )

            if self.instance:
                duplicates = duplicates.exclude(
                    pk=self.instance.pk
                )

            if duplicates.exists():
                raise serializers.ValidationError({
                    "name": (
                        "A product with this name, category "
                        "and size already exists."
                    )
                })

        return attrs
    def validate_category(self, category):
        company = self.context.get("company")
        request = self.context.get("request")

        if company is None and request is not None:
            company = getattr(request, "company", None)

        if company and category.company_id != company.id:
            raise serializers.ValidationError(
                "Invalid category for this company."
            )

        return category

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Product name is required."
            )

        return value

    def validate_size(self, value):
        return (value or "").strip()

    def validate_selling_price(self, value):
        if value < 0:
            raise serializers.ValidationError(
                "Selling price cannot be negative."
            )

        return value

    def validate_purchase_price(self, value):
        if value < 0:
            raise serializers.ValidationError(
                "Purchase price cannot be negative."
            )

        return value


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        exclude = ("company",)
        read_only_fields = ("created_at",)


class ProductBatchSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True
    )

    class Meta:
        model = ProductBatch
        exclude = ("company",)
        read_only_fields = (
            "created_at",
            "quantity",
            "available_quantity",
        )

    def validate(self, attrs):
        product = attrs.get(
            "product",
            getattr(self.instance, "product", None)
        )

        company = self.context.get("company")

        if company and product and product.company_id != company.id:
            raise serializers.ValidationError(
                "Invalid product for this company."
            )

        quantity = attrs.get(
            "quantity",
            getattr(self.instance, "quantity", 0)
        )

        available = attrs.get(
            "available_quantity",
            getattr(self.instance, "available_quantity", 0)
        )

        if available > quantity:
            raise serializers.ValidationError(
                "Available quantity cannot exceed total quantity."
            )

        return attrs


class PurchaseItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True
    )

    batch_number = serializers.CharField(
        source="batch.batch_number",
        read_only=True
    )

    class Meta:
        model = PurchaseItem
        exclude = ("company",)
        read_only_fields = (
            "purchase",
            "line_total",
        )


class PurchaseSerializer(serializers.ModelSerializer):
    items = PurchaseItemSerializer(many=True, required=True)

    supplier_name = serializers.CharField(
        source="supplier.name",
        read_only=True
    )

    total_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True
    )

    class Meta:
        model = Purchase
        exclude = ("company",)
        read_only_fields = ("created_at", "status")

    def validate_supplier(self, supplier):
        company = self.context.get("company")

        if company and supplier.company_id != company.id:
            raise serializers.ValidationError(
                "Invalid supplier for this company."
            )

        return supplier



class SaleItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True
    )

    batch_number = serializers.CharField(
        source="batch.batch_number",
        read_only=True,
        allow_null=True
    )

    class Meta:
        model = SaleItem
        exclude = ("company",)

        read_only_fields = (
            "sale",
            "batch",
            "cost_price",
            "line_total",
            "gst_rate",
            "taxable_amount",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
        )



class SaleSerializer(serializers.ModelSerializer):
    items = SaleItemSerializer(many=True, required=True)

    customer_name = serializers.CharField(
        source="customer.name",
        read_only=True
    )

    subtotal = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True
    )

    grand_total = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True
    )

    balance_due = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True
    )

    class Meta:
        model = Sale
        exclude = ("company",)

        read_only_fields = (
            "created_at",
            "payment_status",
            "status",
            "paid_amount",
            "invoice_number",
            "taxable_amount",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
        )

    def validate_customer(self, customer):
        company = self.context.get("company")

        if customer and company and customer.company_id != company.id:
            raise serializers.ValidationError(
                "Invalid customer for this company."
            )

        return customer

    def validate(self, attrs):
        discount = attrs.get(
            "discount_amount",
            getattr(self.instance, "discount_amount", 0)
        )

        if discount < 0:
            raise serializers.ValidationError({
                "discount_amount": "Discount cannot be negative."
            })

        return attrs



class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        exclude = ("company",)

        read_only_fields = (
            "created_at",
            "sale",
            "expense_category",
            "payment_type",
            "category",
        )

    def validate(self, attrs):
        amount = attrs.get("amount")

        if amount is not None and amount <= 0:
            raise serializers.ValidationError({
                "amount": "Payment amount must be greater than zero."
            })

        company = self.context.get("company")

        sale = attrs.get("sale")
        expense_category = attrs.get("expense_category")

        if company and sale and sale.company_id != company.id:
            raise serializers.ValidationError({
                "sale": "Invalid sale for this company."
            })

        if (
            company
            and expense_category
            and expense_category.company_id != company.id
        ):
            raise serializers.ValidationError({
                "expense_category": (
                    "Invalid expense category for this company."
                )
            })

        return attrs


class ExpenseCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpenseCategory
        exclude = ("company",)
        read_only_fields = ("created_at",)


class ExpenseSerializer(serializers.ModelSerializer):
    expense_category_name = serializers.CharField(
        source="expense_category.name",
        read_only=True
    )

    class Meta:
        model = Expense
        exclude = ("company",)
        read_only_fields = ("created_at",)