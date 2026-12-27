from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import (
    Categoria,
    ItemPedido,
    Pedido,
    Producto,
    ProductoColor,
    VariacionProducto,
)


class CategoryOrderingTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="admin",
            password="password",
        )
        self.client.force_login(user)
        self.calzado = Categoria.objects.create(
            nombre="Calzado", slug="calzado"
        )
        self.botas = Categoria.objects.create(
            nombre="Botas", slug="botas"
        )
        self.accesorios = Categoria.objects.create(
            nombre="ACCESORIOS", slug="accesorios"
        )

    def test_admin_can_save_home_order_and_catalog_priority(self):
        response = self.client.post(
            reverse("actualizar_orden_categorias"),
            {
                f"orden_{self.calzado.id}": "2",
                f"orden_{self.botas.id}": "1",
                f"orden_{self.accesorios.id}": "3",
                "categoria_catalogo": str(self.calzado.id),
            },
        )

        self.assertRedirects(response, reverse("panel_categorias"))
        self.calzado.refresh_from_db()
        self.botas.refresh_from_db()
        self.assertEqual(self.botas.orden_inicio, 1)
        self.assertEqual(self.calzado.orden_inicio, 2)
        self.assertTrue(self.calzado.primera_catalogo)

        response = self.client.get(reverse("index"))
        self.assertEqual(
            list(response.context["categorias"]),
            [self.botas, self.calzado, self.accesorios],
        )

    def test_catalog_shows_selected_category_first_in_filters(self):
        self.calzado.primera_catalogo = True
        self.calzado.save(update_fields=["primera_catalogo"])

        response = self.client.get(reverse("catalogo"))

        self.assertEqual(
            list(response.context["categorias_filtro"]),
            [self.calzado, self.botas],
        )

    def test_catalog_products_follow_home_category_order(self):
        self.botas.orden_inicio = 1
        self.botas.save(update_fields=["orden_inicio"])
        self.calzado.orden_inicio = 2
        self.calzado.save(update_fields=["orden_inicio"])
        calzado = Producto.objects.create(
            categoria=self.calzado,
            nombre="Zapato",
            slug="zapato",
            precio=Decimal("100"),
        )
        botas = Producto.objects.create(
            categoria=self.botas,
            nombre="Bota",
            slug="bota",
            precio=Decimal("100"),
        )

        response = self.client.get(reverse("catalogo"))

        self.assertEqual(list(response.context["productos"]), [botas, calzado])

    def test_admin_rejects_duplicate_home_positions(self):
        response = self.client.post(
            reverse("actualizar_orden_categorias"),
            {
                f"orden_{self.calzado.id}": "1",
                f"orden_{self.botas.id}": "1",
                f"orden_{self.accesorios.id}": "3",
                "categoria_catalogo": str(self.calzado.id),
            },
        )

        self.assertRedirects(response, reverse("panel_categorias"))
        self.calzado.refresh_from_db()
        self.assertFalse(self.calzado.primera_catalogo)
        self.assertEqual(self.calzado.orden_inicio, 1)


class ProductPurchaseTests(TestCase):
    def test_product_shows_available_colors_and_sizes_for_online_purchase(self):
        categoria = Categoria.objects.create(nombre="Calzado", slug="calzado")
        producto = Producto.objects.create(
            categoria=categoria,
            nombre="Zapatilla",
            slug="zapatilla",
            precio=Decimal("1234"),
        )
        color = ProductoColor.objects.create(
            producto=producto,
            color="Negro",
            imagen_principal="producto.jpg",
        )
        VariacionProducto.objects.create(
            producto_color=color,
            talle="38",
            stock=2,
        )
        VariacionProducto.objects.create(
            producto_color=color,
            talle="39",
            stock=0,
        )

        response = self.client.get(reverse("producto", args=[producto.slug]))

        self.assertContains(response, "Negro")
        self.assertContains(response, "Selecciona Talle")
        self.assertContains(response, 'data-stock="2"')
        self.assertContains(response, "38")
        self.assertNotContains(response, 'data-stock="0"')
        self.assertContains(response, "Comprar online")


class CheckoutTests(TestCase):
    def test_checkout_displays_both_payment_methods(self):
        categoria = Categoria.objects.create(nombre="Calzado", slug="calzado")
        producto = Producto.objects.create(
            categoria=categoria,
            nombre="Zapatilla",
            slug="zapatilla",
            precio=Decimal("1234"),
        )
        color = ProductoColor.objects.create(
            producto=producto,
            color="Negro",
            imagen_principal="producto.jpg",
        )
        variacion = VariacionProducto.objects.create(
            producto_color=color,
            talle="38",
            stock=2,
        )
        session = self.client.session
        session["carrito"] = {
            str(variacion.id): {
                "id": variacion.id,
                "nombre": "Zapatilla",
                "precio": "1234",
                "color": "Negro",
                "talle": "38",
                "cantidad": 1,
                "total": "1234",
            }
        }
        session.save()

        response = self.client.get(reverse("checkout"))

        self.assertContains(response, "Efectivo / Transferencia")
        self.assertContains(response, "Mercado Pago")

    @patch("polls.views.create_checkout_preference")
    def test_checkout_creates_pending_mercado_pago_order(self, create_preference):
        create_preference.return_value = "https://checkout.mercadopago.com/test"
        categoria = Categoria.objects.create(nombre="Calzado", slug="calzado")
        producto = Producto.objects.create(
            categoria=categoria,
            nombre="Zapatilla",
            slug="zapatilla",
            precio=Decimal("1234"),
        )
        color = ProductoColor.objects.create(
            producto=producto,
            color="Negro",
            imagen_principal="producto.jpg",
        )
        variacion = VariacionProducto.objects.create(
            producto_color=color,
            talle="38",
            stock=2,
        )
        session = self.client.session
        session["carrito"] = {
            str(variacion.id): {
                "id": variacion.id,
                "nombre": "Zapatilla",
                "precio": "1234",
                "color": "Negro",
                "talle": "38",
                "cantidad": 1,
                "total": "1234",
            }
        }
        session.save()

        response = self.client.post(
            reverse("checkout"),
            {
                "nombre": "Ana",
                "apellido": "Pérez",
                "email": "ana@example.com",
                "whatsapp": "3511234567",
                "direccion": "Calle 123, Córdoba",
                "paymentMethod": "mercadopago",
            },
        )

        self.assertRedirects(
            response,
            "https://checkout.mercadopago.com/test",
            fetch_redirect_response=False,
        )
        pedido = Pedido.objects.latest("id")
        self.assertEqual(pedido.metodo_pago, "mercadopago")
        self.assertEqual(pedido.estado, "pendiente")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 2)
        create_preference.assert_called_once()

    @patch("polls.views.enviar_notificaciones_pedido")
    def test_checkout_creates_cash_transfer_order(self, send_notification):
        categoria = Categoria.objects.create(nombre="Calzado", slug="calzado")
        producto = Producto.objects.create(
            categoria=categoria,
            nombre="Zapatilla",
            slug="zapatilla",
            precio=Decimal("1234"),
        )
        color = ProductoColor.objects.create(
            producto=producto,
            color="Negro",
            imagen_principal="producto.jpg",
        )
        variacion = VariacionProducto.objects.create(
            producto_color=color,
            talle="38",
            stock=2,
        )

        session = self.client.session
        session["carrito"] = {
            str(variacion.id): {
                "id": variacion.id,
                "nombre": "Zapatilla",
                "precio": "1234",
                "color": "Negro",
                "talle": "38",
                "cantidad": 1,
                "total": "1234",
            }
        }
        session.save()

        response = self.client.post(
            reverse("checkout"),
            {
                "nombre": "Ana",
                "apellido": "Pérez",
                "email": "ana@example.com",
                "whatsapp": "3511234567",
                "direccion": "Calle 123, Córdoba",
            },
        )

        self.assertEqual(response.status_code, 200)
        pedido = Pedido.objects.latest("id")
        self.assertEqual(pedido.metodo_pago, "efectivo")
        self.assertEqual(pedido.estado, "pendiente")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 1)
        send_notification.assert_called_once_with(pedido)
        self.assertFalse(self.client.session["carrito"])


