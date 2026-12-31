from django.urls import path

from . import views

app_name = "hr"

urlpatterns = [
    path("funcionarios/", views.EmployeeListView.as_view(), name="employee_list"),
    path("funcionarios/novo/", views.EmployeeCreateView.as_view(), name="employee_create"),
    path("funcionarios/<int:pk>/", views.EmployeeDetailView.as_view(), name="employee_detail"),
    path("funcionarios/<int:pk>/editar/", views.EmployeeUpdateView.as_view(), name="employee_update"),
    path("funcionarios/<int:pk>/situacao/", views.EmployeeToggleView.as_view(), name="employee_toggle"),
    path("comissoes/", views.CommissionListView.as_view(), name="commission_list"),
    path("comissoes/metas/", views.CommissionGoalsView.as_view(), name="commission_goals"),
    path("comissoes/<int:pk>/", views.CommissionDetailView.as_view(), name="commission_detail"),
    path("comissoes/<int:pk>/fechar/", views.CommissionCloseView.as_view(), name="commission_close"),
    path(
        "fechamentos/<int:pk>/desfazer/", views.CommissionReopenView.as_view(), name="commission_reopen"
    ),
]
