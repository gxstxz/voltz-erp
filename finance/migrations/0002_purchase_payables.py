from datetime import timedelta
from decimal import Decimal

from django.db import migrations
from django.utils import timezone


def create_payables(apps, schema_editor):
    """Gera a conta a pagar das compras recebidas antes de o financeiro existir."""
    Receipt = apps.get_model("purchasing", "Receipt")
    if not Receipt.objects.exists():
        return
    ContentType = apps.get_model("contenttypes", "ContentType")
    StockMovement = apps.get_model("inventory", "StockMovement")
    Entry = apps.get_model("finance", "Entry")
    receipt_type, _ = ContentType.objects.get_or_create(app_label="purchasing", model="receipt")

    for receipt in Receipt.objects.select_related("order__supplier"):
        movements = StockMovement.objects.filter(source_type=receipt_type, source_id=receipt.pk)
        amount = sum((m.quantity * m.unit_cost for m in movements), Decimal("0"))
        if amount <= 0:
            continue
        supplier = receipt.order.supplier
        invoice = f", {receipt.invoice_number}" if receipt.invoice_number else ""
        description = f"Compra PC-{receipt.order_id:05d}{invoice}"
        Entry.objects.create(
            kind="payable",
            category="purchase",
            description=description,
            search_text=f"{description} {supplier.search_text}".lower(),
            amount=amount,
            due_date=timezone.localdate(receipt.created_at)
            + timedelta(days=supplier.payment_days),
            supplier=supplier,
            source_type=receipt_type,
            source_id=receipt.pk,
            created_by_id=receipt.user_id,
            created_at=receipt.created_at,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0001_initial"),
        ("purchasing", "0001_initial"),
        ("inventory", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_payables, migrations.RunPython.noop)]
