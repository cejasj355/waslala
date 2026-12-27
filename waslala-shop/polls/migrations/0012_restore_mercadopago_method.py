from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('polls', '0011_remove_mercadopago_method'),
    ]

    operations = [
        migrations.AlterField(
            model_name='pedido',
            name='metodo_pago',
            field=models.CharField(
                choices=[
                    ('efectivo', 'Efectivo / Transferencia'),
                    ('mercadopago', 'Mercado Pago'),
                ],
                max_length=20,
            ),
        ),
    ]
