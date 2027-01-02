
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Company
from adminApp.models import Category, Product
from openpyxl import load_workbook


class Command(BaseCommand):
    help = "Import products from a wide-format Excel price list."

    def add_arguments(self, parser):
        parser.add_argument("excel_file", type=str)
        parser.add_argument("--category", required=True, type=str)
        parser.add_argument("--company-id", required=True, type=int)

    def handle(self, *args, **options):
        file_path = Path(options["excel_file"])
        category_name = options["category"].strip()
        company_id = options["company_id"]

        if not file_path.is_file():
            raise CommandError(f"Excel file not found: {file_path}")

        if file_path.suffix.lower() != ".xlsx":
            raise CommandError("Only .xlsx files are supported.")

        if not category_name:
            raise CommandError("Category name cannot be empty.")

        try:
            company = Company.objects.get(pk=company_id)
        except Company.DoesNotExist:
            raise CommandError(f"Company ID {company_id} does not exist.")

        workbook = load_workbook(
            file_path,
            read_only=True,
            data_only=True,
        )

        created = 0
        skipped = 0
        failed = 0

        try:
            sheet = workbook.active

            # Find the product name header and size header row.
            header_rows = list(
                sheet.iter_rows(min_row=1, max_row=15, values_only=True)
            )

            name_col = None
            name_header_row = None
            size_columns = {}

            def normalize(value):
                return re.sub(
                    r"[^a-z0-9]",
                    "",
                    str(value or "").strip().lower(),
                )

            def get_size(value):
                if value is None:
                    return None

                value = str(value).strip().lower()

                if re.fullmatch(
                    r"\d+(\.\d+)?\s*(ml|g|kg|l)",
                    value,
                ):
                    return re.sub(r"\s+", "", value)

                return None

            for row_index, row in enumerate(header_rows):
                for col_index, value in enumerate(row):
                    if normalize(value) in (
                        "name",
                        "productname",
                        "itemname",
                        "product",
                    ):
                        name_col = col_index
                        name_header_row = row_index

                    size = get_size(value)
                    if size:
                        size_columns[col_index] = size

            if name_col is None:
                raise CommandError("Product Name column was not found.")

            if not size_columns:
                raise CommandError(
                    "Size columns such as 450ml, 200ml, 100ml were not found."
                )

            size_header_row = max(
                row_index
                for row_index, row in enumerate(header_rows)
                if any(get_size(value) for value in row)
            )

            start_row = max(name_header_row, size_header_row) + 1

            # Resolve or create the requested category.
            with transaction.atomic():
                category = Category.objects.filter(
                    company=company,
                    name__iexact=category_name,
                ).first()

                if category is None:
                    prefix_base = re.sub(
                        r"[^A-Z]",
                        "",
                        category_name.upper(),
                    )[:3] or "CAT"

                    used_prefixes = set(
                        Category.objects.filter(
                            company=company
                        ).values_list("prefix", flat=True)
                    )

                    prefix = prefix_base
                    counter = 1

                    while prefix in used_prefixes:
                        counter += 1
                        prefix = f"{prefix_base}{counter}"

                    category = Category.objects.create(
                        company=company,
                        name=category_name,
                        prefix=prefix,
                    )

                # Load existing products for this category once.
                existing_products = Product.objects.filter(
                    company=company,
                    category=category,
                ).only("name", "size", "code")

                existing_keys = {
                    (
                        product.name.strip().casefold(),
                        (product.size or "").strip().casefold(),
                    )
                    for product in existing_products
                }

                # Find the next product code number.
                prefix = category.prefix
                code_numbers = []

                for product in existing_products:
                    code = product.code or ""

                    if code.startswith(prefix):
                        suffix = code[len(prefix):]
                        if suffix.isdigit():
                            code_numbers.append(int(suffix))

                next_number = max(code_numbers, default=0) + 1

                pending = []

                # Start after the actual header rows.
                for row_number, row in enumerate(
                    sheet.iter_rows(
                        min_row=start_row + 1,
                        values_only=True,
                    ),
                    start=start_row + 1,
                ):
                    name = (
                        row[name_col]
                        if name_col < len(row)
                        else None
                    )

                    if name is None or not str(name).strip():
                        continue

                    name = str(name).strip()

                    if len(name) > 255:
                        failed += 1
                        self.stderr.write(
                            f"Row {row_number}: Product name too long: {name}"
                        )
                        continue

                    for column, size in size_columns.items():
                        if column >= len(row):
                            continue

                        raw_price = row[column]

                        if raw_price is None or str(raw_price).strip() == "":
                            continue

                        try:
                            price = Decimal(str(raw_price))

                            if not price.is_finite() or price < 0:
                                raise ValueError("Invalid selling price.")

                            if price.as_tuple().exponent < -2:
                                raise ValueError(
                                    "Price has more than 2 decimal places."
                                )

                            if price > Decimal("9999999999.99"):
                                raise ValueError("Price is too large.")

                            key = (name.casefold(), size.casefold())

                            if key in existing_keys:
                                skipped += 1
                                continue

                            product_code = f"{prefix}{next_number:03d}"
                            next_number += 1

                            pending.append(
                                Product(
                                    company=company,
                                    category=category,
                                    name=name,
                                    size=size,
                                    selling_price=price,
                                    purchase_price=Decimal("0.00"),
                                    code=product_code,
                                )
                            )

                            existing_keys.add(key)

                        except (InvalidOperation, ValueError, TypeError) as error:
                            failed += 1
                            self.stderr.write(
                                f"Row {row_number}, {name}, {size}: {error}"
                            )

                # Insert in batches.
                for index in range(0, len(pending), 50):
                    batch = pending[index:index + 50]
                    Product.objects.bulk_create(
                        batch,
                        batch_size=50,
                    )
                    created += len(batch)

        finally:
            workbook.close()

        self.stdout.write(
            self.style.SUCCESS(
                f"Import completed! Created: {created}, "
                f"Skipped: {skipped}, Failed: {failed}"
            )
        )
