from django.utils import timezone

from .models import AuditLog

SENSITIVE_FIELDS = {"password", "password1", "password2", "new_password"}


def record(user, action, obj, changes=None, *, when=None, ip=None):
    return AuditLog.objects.create(
        user=user,
        action=action,
        entity=str(obj._meta.verbose_name),
        object_id=str(obj.pk),
        object_label=str(obj)[:200],
        changes=changes or {},
        created_at=when or timezone.now(),
        ip=ip,
    )


def form_changes(form):
    """Campos alterados em um ModelForm, como {rótulo: [antes, depois]}.

    Deve ser chamado depois de form.is_valid() e antes de form.save(), pois lê
    os valores antigos do banco.
    """
    previous = type(form.instance).objects.filter(pk=form.instance.pk).first()
    changes = {}
    for name in form.changed_data:
        label = str(form.fields[name].label or name)
        if name in SENSITIVE_FIELDS:
            changes[label] = ["***", "***"]
        elif name in form._meta.fields:
            changes[label] = [_display(previous, name), _display(form.instance, name)]
    # Campos que não pertencem ao modelo, como as comissões por categoria.
    if hasattr(form, "extra_changes"):
        changes.update(form.extra_changes())
    return changes


def _display(obj, name):
    if obj is None:
        return ""
    getter = getattr(obj, f"get_{name}_display", None)
    value = getter() if getter else getattr(obj, name)
    return "" if value is None else str(value)
