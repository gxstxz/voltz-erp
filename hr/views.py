from datetime import timedelta

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.generic import DetailView, View

from accounts.mixins import CapabilityRequiredMixin
from core.crud import CreatePage, ListPage, ToggleActiveView, UpdatePage
from finance.cashflow import parse_month

from . import payroll, services
from .forms import EmployeeForm, GoalsForm
from .models import CommissionClosing, Employee, Payroll
from .payroll import PayrollError
from .services import CommissionError

# --- Funcionários --------------------------------------------------------


class EmployeeListView(ListPage):
    model = Employee
    queryset = Employee.objects.select_related("user")
    capability = "hr.view"
    manage_capability = "hr.manage"
    page_title = "Funcionários"
    page_subtitle = "Equipe da loja, salários e percentuais de comissão"
    create_label = "Novo funcionário"
    create_url = reverse_lazy("hr:employee_create")
    search_placeholder = "Nome, cargo ou CPF"
    table_template = "hr/_employee_table.html"


class EmployeeDetailView(CapabilityRequiredMixin, DetailView):
    model = Employee
    queryset = Employee.objects.select_related("user").prefetch_related("category_rates__category")
    capability = "hr.view"
    template_name = "hr/employee_detail.html"

    def get_context_data(self, **kwargs):
        closings = self.object.closings.filter(canceled_at=None).prefetch_related("entries")
        return super().get_context_data(closings=closings[:12], **kwargs)


class EmployeeCreateView(CreatePage):
    model = Employee
    form_class = EmployeeForm
    capability = "hr.manage"
    page_title = "Novo funcionário"
    success_url = reverse_lazy("hr:employee_list")


class EmployeeUpdateView(UpdatePage):
    model = Employee
    form_class = EmployeeForm
    capability = "hr.manage"

    def get_success_url(self):
        return self.object.get_absolute_url()

    get_cancel_url = get_success_url


class EmployeeToggleView(ToggleActiveView):
    model = Employee
    capability = "hr.manage"
    success_url = reverse_lazy("hr:employee_list")


# --- Comissões e metas ---------------------------------------------------


def month_context(month):
    return {
        "month": month,
        "previous_month": month - timedelta(days=1),
        "next_month": services.month_after(month),
    }


class CommissionView(CapabilityRequiredMixin, View):
    capability = "commissions.view"

    @property
    def month(self):
        data = self.request.POST if self.request.method == "POST" else self.request.GET
        return parse_month(data.get("mes", ""), timezone.localdate())


class CommissionListView(CommissionView):
    def get(self, request):
        if not request.user.can("commissions.view_all"):
            employee = Employee.objects.filter(user=request.user).first()
            if employee is None:
                return render(request, "hr/no_employee.html")
            return HttpResponseRedirect(employee.get_commission_url())
        rows = services.monthly_statements(self.month)
        context = {
            "rows": rows,
            "sold": sum(row.sold for row in rows),
            "total": sum(row.total for row in rows),
            **month_context(self.month),
        }
        return render(request, "hr/commission_list.html", context)


class CommissionDetailView(CommissionView):
    def get(self, request, pk):
        employee = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
        if not request.user.can("commissions.view_all") and employee.user != request.user:
            raise Http404
        statement = services.statement(employee, self.month)
        context = {"employee": employee, "statement": statement, **month_context(self.month)}
        return render(request, "hr/commission_detail.html", context)


class CommissionGoalsView(CommissionView):
    capability = "commissions.goals"

    def get(self, request):
        return self.show(self.build_form())

    def post(self, request):
        form = self.build_form(request.POST)
        if form.is_valid():
            try:
                services.save_goals(self.month, form.amounts(), request.user)
            except CommissionError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Metas de {self.month:%m/%Y} salvas.")
                return HttpResponseRedirect(self.list_url)
        return self.show(form)

    def build_form(self, data=None):
        return GoalsForm(data, statements=services.monthly_statements(self.month))

    @property
    def list_url(self):
        return f"{reverse('hr:commission_list')}?mes={self.month:%Y-%m}"

    def show(self, form):
        context = {"form": form, "cancel_url": self.list_url, **month_context(self.month)}
        return render(self.request, "hr/goals.html", context)


class CommissionCloseView(CommissionView):
    http_method_names = ["post"]
    capability = "commissions.close"

    def post(self, request, pk):
        employee = get_object_or_404(Employee, pk=pk)
        try:
            closing = services.close_month(employee, self.month, request.user)
        except CommissionError as error:
            messages.error(request, str(error))
        else:
            detail = (
                "A conta a pagar foi criada."
                if closing.total > 0
                else "Não há valor a pagar neste mês."
            )
            messages.success(request, f"{closing}: mês fechado. {detail}")
        return HttpResponseRedirect(employee.get_commission_url(self.month))


class CommissionReopenView(CommissionView):
    http_method_names = ["post"]
    capability = "commissions.close"

    def post(self, request, pk):
        closing = get_object_or_404(CommissionClosing.objects.select_related("employee"), pk=pk)
        try:
            services.cancel_closing(closing, request.user)
        except CommissionError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "Fechamento desfeito. O mês voltou a ficar em aberto.")
        return HttpResponseRedirect(closing.get_absolute_url())


# --- Folha de pagamento --------------------------------------------------


class PayrollView(CapabilityRequiredMixin, View):
    capability = "hr.view"

    def get(self, request):
        month = parse_month(request.GET.get("mes", ""), timezone.localdate())
        sheet = payroll.sheet(month)
        context = {
            "sheet": sheet,
            "can_generate": not sheet.payroll and sheet.items and month <= timezone.localdate(),
            "manual_entries": [] if sheet.payroll else payroll.manual_entries(month),
            "due_date": payroll.fifth_business_day(services.month_after(month)),
            **month_context(month),
        }
        return render(request, "hr/payroll.html", context)


class PayrollGenerateView(CapabilityRequiredMixin, View):
    http_method_names = ["post"]
    capability = "hr.payroll"

    def post(self, request):
        month = parse_month(request.POST.get("mes", ""), timezone.localdate())
        try:
            created = payroll.generate(month, request.user)
        except PayrollError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{created} gerada. A conta a pagar foi criada.")
        return HttpResponseRedirect(f"{reverse('hr:payroll')}?mes={month:%Y-%m}")


class PayrollCancelView(CapabilityRequiredMixin, View):
    http_method_names = ["post"]
    capability = "hr.payroll"

    def post(self, request, pk):
        current = get_object_or_404(Payroll, pk=pk)
        try:
            payroll.cancel(current, request.user)
        except PayrollError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "Folha desfeita. A conta a pagar foi cancelada.")
        return HttpResponseRedirect(current.get_absolute_url())
