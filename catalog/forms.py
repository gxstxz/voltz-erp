from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Q

from core.forms import SectionedFormMixin

from .models import Brand, Category, Product

MAX_PHOTO_SIZE = 4 * 1024 * 1024


class CategoryForm(SectionedFormMixin, forms.ModelForm):
    fieldsets = [("Categoria", ["name"])]

    class Meta:
        model = Category
        fields = ["name"]


class BrandForm(SectionedFormMixin, forms.ModelForm):
    fieldsets = [("Marca", ["name"])]

    class Meta:
        model = Brand
        fields = ["name"]


class ProductForm(SectionedFormMixin, forms.ModelForm):
    fieldsets = [
        ("Identificação", ["name", "sku", "barcode", "category", "brand", "description", "photo"]),
        ("Preço e estoque", ["cost", "price", "min_stock"]),
    ]

    class Meta:
        model = Product
        fields = [
            "name",
            "sku",
            "barcode",
            "category",
            "brand",
            "description",
            "photo",
            "cost",
            "price",
            "min_stock",
        ]
        localized_fields = ["cost", "price"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("cost", "price"):
            self.fields[name].widget.attrs["inputmode"] = "decimal"
        # Oferece só opções ativas, sem perder a que o produto já usa.
        for name in ("category", "brand"):
            field = self.fields[name]
            current = getattr(self.instance, f"{name}_id")
            field.queryset = field.queryset.filter(Q(is_active=True) | Q(pk=current))

        if self.instance.pk and self.instance.movements.exists():
            self.fields["cost"].disabled = True
            self.fields["cost"].help_text = "Custo médio, calculado pelas entradas de estoque."

    def save(self, commit=True):
        if not commit or self.instance.pk is None:
            return super().save(commit)
        # Grava só os campos do formulário: uma venda ou compra pode ter mudado
        # o saldo e o custo depois que este produto foi carregado.
        names = [name for name, field in self.fields.items() if not field.disabled]
        self.instance.save(update_fields=names)
        return self.instance

    def clean_sku(self):
        sku = self.cleaned_data["sku"].upper()
        if Product.objects.filter(sku=sku).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe um produto com este SKU.")
        return sku

    def clean_photo(self):
        photo = self.cleaned_data["photo"]
        if isinstance(photo, UploadedFile) and photo.size > MAX_PHOTO_SIZE:
            raise forms.ValidationError("A foto deve ter no máximo 4 MB.")
        return photo
