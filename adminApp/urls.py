
from django.urls import path
from . import views

from .auth_views import (
    LoginView,
    CurrentUserView,
    ChangePasswordView,
    LogoutView, 
    ForgotPasswordView,
    ResetPasswordView,
)

from rest_framework_simplejwt.views import TokenRefreshView

urlpatterns = [
    # AUTH
    path("auth/login/", LoginView.as_view(), name="auth_login"),
    path("auth/me/", CurrentUserView.as_view(), name="auth_me"),
    path(
        "auth/logout/",
        LogoutView.as_view(),
        name="auth_logout"
    ),
    path(
        "auth/change-password/",
        ChangePasswordView.as_view(),
        name="change_password"
    ),
    path(
        "auth/token/refresh/",
        TokenRefreshView.as_view(),
        name="token_refresh"
    ),

    path(
    "auth/forgot-password/",
    ForgotPasswordView.as_view(),
    name="forgot_password",
    ),
    path(
        "auth/reset-password/",
        ResetPasswordView.as_view(),
        name="reset_password",
    ),

    # CUSTOMERS
    path("customers/", views.customers, name="customers"),
    path(
        "customers/<int:customer_id>/",
        views.customer_detail,
        name="customer_detail"
    ),

    # CATEGORIES
    path("categories/", views.categories, name="categories"),
    path(
        "categories/<int:category_id>/",
        views.category_detail,
        name="category_detail"
    ),

    # PRODUCTS
    path("products/", views.products, name="products"),
    path("products/bulk-upload/",views.bulk_upload_products,name="bulk_upload_products"),
    path("products/<int:product_id>/",views.product_detail,name="product_detail"),

    # SUPPLIERS
    path("suppliers/", views.suppliers, name="suppliers"),
    path(
        "suppliers/<int:supplier_id>/",
        views.supplier_detail,
        name="supplier_detail"
    ),

    # PRODUCT BATCHES
    path("batches/", views.get_all_batches, name="get_all_batches"),
    path("batches/create/", views.create_batch, name="create_batch"),
    path(
        "batches/<int:batch_id>/",
        views.get_batch,
        name="get_batch"
    ),

    # PURCHASES
    path(
        "purchases/create/",
        views.create_purchase_view,
        name="create_purchase"
    ),

    path(
        "purchases/<int:purchase_id>/receive/",
        views.receive_purchase_view,
        name="receive_purchase"
    ),
    path(
        "purchases/<int:purchase_id>/cancel/",
        views.cancel_purchase_view,
        name="cancel_purchase"
    ),
    path(
        "purchases/",
        views.get_all_purchases,
        name="get_all_purchases"
    ),

    path(
        "purchases/<int:purchase_id>/",
        views.get_purchase_detail,
        name="get_purchase_detail"
    ),


    # ========================================================
    # SALES
    # ========================================================

    path(
        "sales/",
        views.sales,
        name="sales"
    ),

    path(
        "sales/<int:sale_id>/",
        views.sale_detail,
        name="sale_detail"
    ),

    path(
        "sales/<int:sale_id>/confirm/",
        views.confirm_sale_view,
        name="confirm_sale"
    ),

    path(
        "sales/<int:sale_id>/cancel/",
        views.cancel_sale_view,
        name="cancel_sale"
    ),

    path(
        "sales/<int:sale_id>/payments/",
        views.sale_payment_history,
        name="sale_payment_history"
    ),

    path(
        "sales/<int:sale_id>/payments/record/",
        views.record_sale_payment_view,
        name="record_sale_payment"
    ),

    path(
        "sales/<int:sale_id>/refunds/",
        views.refund_sale_payment_view,
        name="refund_sale_payment"
    ),
    # COMPANY GST SETTINGS
    path(
        "company/gst-settings/",
        views.company_gst_settings,
        name="company_gst_settings"
    ),

    path(
        "sales/<int:sale_id>/invoice/",
        views.generate_sale_invoice,
        name="generate_sale_invoice",
    ),

        # FINANCIAL MANAGEMENT
    path(
        "finance/profit/",
        views.get_profit,
        name="get_profit"
    ),
    path(
        "finance/expense-categories/",
        views.expense_categories,
        name="expense_categories"
    ),
    path(
        "finance/expenses/",
        views.get_all_expenses,
        name="get_all_expenses"
    ),
    path(
        "finance/expenses/add/",
        views.add_expense,
        name="add_expense"
    ),
    path(
        "finance/dashboard/",
        views.get_financial_dashboard_data,
        name="financial_dashboard"
    ),
    path(
        "finance/export/",
        views.export_monthly_data,
        name="export_financial_data"
    ),

]
