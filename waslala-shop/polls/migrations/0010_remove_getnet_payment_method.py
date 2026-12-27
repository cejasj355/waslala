from django.db import migrations, models


def remove_getnet_orders(apps, schema_editor):
    Pedido = apps.get_model('polls', 'Pedido')
    Pedido.objects.filter(metodo_pago='getnet').update(metodo_pago='efectivo')


class Migration(migrations.Migration):

    dependencies = [
        ('polls', '0009_categoria_orden_inicio_categoria_primera_catalogo'),
    ]

    operations = [
        migrations.RunPython(remove_getnet_orders, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='pedido',
            name='metodo_pago',
            field=models.CharField(
                choices=[
                    ('mercadopago', 'Mercado Pago'),
                    ('efectivo', 'Efectivo / Transferencia'),
                ],
                max_length=20,
            ),
        ),
    ]
