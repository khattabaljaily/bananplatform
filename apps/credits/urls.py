from django.urls import path
from . import payment_views, views

app_name = 'credits'

urlpatterns = [
    # User-facing
    path('my/',             views.user_credits_history, name='my_credits'),
    path('pricing/',        views.pricing,              name='pricing'),
    path('api/info/',       views.user_credits_info,    name='credits_info'),

    # Online top-up (Stripe)
    path('add-funds/',          payment_views.add_funds,         name='add_funds'),
    path('checkout/',           payment_views.start_checkout,    name='start_checkout'),
    path('checkout/success/',   payment_views.checkout_success,  name='checkout_success'),
    path('checkout/cancel/',    payment_views.checkout_cancel,   name='checkout_cancel'),
    path('stripe/webhook/',     payment_views.stripe_webhook,    name='stripe_webhook'),

    # Online top-up (PayPal)
    path('paypal/start/',       payment_views.paypal_start,      name='paypal_start'),
    path('paypal/return/',      payment_views.paypal_return,     name='paypal_return'),
    path('paypal/cancel/',      payment_views.paypal_cancel,     name='paypal_cancel'),
    path('paypal/webhook/',     payment_views.paypal_webhook,    name='paypal_webhook'),

    # Admin
    path('admin/',                      views.admin_credits,              name='admin_credits'),
    path('admin/add-points/',           views.admin_add_points,           name='admin_add_points'),
    path('admin/set-exempt/',           views.admin_set_exempt,           name='admin_set_exempt'),
    path('admin/set-free-period/',      views.admin_set_free_period,      name='admin_set_free_period'),
    path('admin/config/',               views.admin_update_config,        name='admin_update_config'),
    path('admin/service-cost/',         views.admin_update_service_cost,  name='admin_update_service_cost'),
]
