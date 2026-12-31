from django.urls import reverse_lazy
from django.views.generic import DetailView

from accounts.mixins import CapabilityRequiredMixin
from core.crud import CreatePage, ListPage, ToggleActiveView, UpdatePage

from .forms import CustomerForm, SupplierForm
from .models import Customer, Supplier


class PartnerDetailView(CapabilityRequiredMixin, DetailView):
    template_name = "partners/detail.html"
    manage_capability = None

    def get_sales(self):
        """Últimas compras, para clientes."""
        return None

    def get_context_data(self, **kwargs):
        name = self.model._meta.model_name
        return super().get_context_data(
            can_manage=self.request.user.can(self.manage_capability),
            sales=self.get_sales(),
            list_url=reverse_lazy(f"partners:{name}_list"),
            list_label=self.list_label,
            update_url_name=f"partners:{name}_update",
            **kwargs,
        )


class PartnerUpdatePage(UpdatePage):
    def get_success_url(self):
        return self.object.get_absolute_url()

    get_cancel_url = get_success_url


class CustomerListView(ListPage):
    model = Customer
    capability = "customers.view"
    manage_capability = "customers.manage"
    page_title = "Clientes"
    page_subtitle = "Pessoas e empresas que compram na loja"
    create_label = "Novo cliente"
    create_url = reverse_lazy("partners:customer_create")
    search_placeholder = "Nome, CPF/CNPJ, telefone ou e-mail"
    table_template = "partners/_customer_table.html"

    def get_choice_filters(self):
        return [("tipo", "Tipo", Customer.PersonType.choices, "person_type")]


class CustomerDetailView(PartnerDetailView):
    model = Customer
    capability = "customers.view"
    manage_capability = "customers.manage"
    list_label = "Clientes"

    def get_sales(self):
        user = self.request.user
        if not user.can("sales.view"):
            return None
        sales = self.object.sales.visible_to(user)
        return sales.select_related("seller", "customer").prefetch_related("payments")[:10]


class CustomerCreateView(CreatePage):
    model = Customer
    form_class = CustomerForm
    capability = "customers.manage"
    page_title = "Novo cliente"
    success_url = reverse_lazy("partners:customer_list")


class CustomerUpdateView(PartnerUpdatePage):
    model = Customer
    form_class = CustomerForm
    capability = "customers.manage"


class CustomerToggleView(ToggleActiveView):
    model = Customer
    capability = "customers.manage"
    success_url = reverse_lazy("partners:customer_list")


class SupplierListView(ListPage):
    model = Supplier
    capability = "suppliers.view"
    manage_capability = "suppliers.manage"
    page_title = "Fornecedores"
    page_subtitle = "Empresas que abastecem a loja"
    create_label = "Novo fornecedor"
    create_url = reverse_lazy("partners:supplier_create")
    search_placeholder = "Nome, CNPJ, contato ou e-mail"
    table_template = "partners/_supplier_table.html"


class SupplierDetailView(PartnerDetailView):
    model = Supplier
    capability = "suppliers.view"
    manage_capability = "suppliers.manage"
    list_label = "Fornecedores"


class SupplierCreateView(CreatePage):
    model = Supplier
    form_class = SupplierForm
    capability = "suppliers.manage"
    page_title = "Novo fornecedor"
    success_url = reverse_lazy("partners:supplier_list")


class SupplierUpdateView(PartnerUpdatePage):
    model = Supplier
    form_class = SupplierForm
    capability = "suppliers.manage"


class SupplierToggleView(ToggleActiveView):
    model = Supplier
    capability = "suppliers.manage"
    success_url = reverse_lazy("partners:supplier_list")
