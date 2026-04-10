from django.urls import path
from . import views

app_name = 'credits'

urlpatterns = [
    # User-facing
    path('my/',             views.user_credits_history, name='my_credits'),
    path('api/info/',       views.user_credits_info,    name='credits_info'),

    # Admin
    path('admin/',                      views.admin_credits,              name='admin_credits'),
    path('admin/add-points/',           views.admin_add_points,           name='admin_add_points'),
    path('admin/set-exempt/',           views.admin_set_exempt,           name='admin_set_exempt'),
    path('admin/set-free-period/',      views.admin_set_free_period,      name='admin_set_free_period'),
    path('admin/config/',               views.admin_update_config,        name='admin_update_config'),
    path('admin/service-cost/',         views.admin_update_service_cost,  name='admin_update_service_cost'),
]
