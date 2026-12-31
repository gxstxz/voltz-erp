from django.contrib.auth.mixins import AccessMixin
from django.core.exceptions import PermissionDenied


class CapabilityRequiredMixin(AccessMixin):
    """Exige login e a capacidade indicada; responde 403 a quem não a possui."""

    capability = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if self.capability is None:
            raise NotImplementedError(f"{type(self).__name__} não define capability.")
        if not request.user.can(self.capability):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
