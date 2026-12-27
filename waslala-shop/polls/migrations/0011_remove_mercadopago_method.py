from django.db import migrations, models


def convertir_pedidos_mercadopago(apps, schema_editor):
    Pedido = apps.get_model('polls', 'Pedido')
    Pedido.objects.filter(metodo_pago='mercadopago').update(metodo_pago='efectivo')


class Migration(migrations.Migration):

    dependencies = [
        ('polls', '0010_remove_getnet_payment_method'),
    ]

    operations = [
        migrations.RunPython(convertir_pedidos_mercadopago, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='pedido',
            name='metodo_pago',
            field=models.CharField(
                choices=[('efectivo', 'Efectivo / Transferencia')],
                max_length=20,
            ),
        ),
    ]
