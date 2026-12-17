import base64
import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    Categoria,
    ItemPedido,
    Pedido,
    Producto,
    ProductoColor,
    VariacionProducto,
)
from .services.payments.getnet import (
    GetnetError,
    _post,
    create_payment_intent,
    verify_webhook_authorization,
)
from .services.payments.mercadopago import (
    MercadoPagoNotificationError,
    create_checkout_preference,
    process_payment_notification as process_mercadopago_notification,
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


class GetnetPaymentTests(TestCase):
    def setUp(self):
        self.pedido = Pedido.objects.create(
            nombre="Ana",
            apellido="Pérez",
            email="ana@example.com",
            whatsapp="3511234567",
            direccion="Calle 123, Córdoba",
            metodo_pago="getnet",
            estado="pendiente",
            total=Decimal("1234"),
        )

    @override_settings(
        URL_GETNET="https://api.pre.globalgetnet.com",
        GETNET_CLIENT_ID="client",
        GETNET_CLIENT_SECRET="secret",
    )
    @patch("polls.services.payments.getnet.requests.post")
    def test_create_payment_intent_uses_getnet_web_checkout_endpoint(self, post):
        token_response = Mock(ok=True)
        token_response.json.return_value = {"access_token": "access-token"}
        intent_response = Mock(ok=True)
        intent_response.json.return_value = {
            "redirect_url": "https://checkout.example/intent-123",
        }
        post.side_effect = [token_response, intent_response]

        redirect_url = create_payment_intent(
            self.pedido,
            {
                "document_number": "12345678",
                "street": "Calle",
                "number": "123",
                "postal_code": "5000",
            },
            "https://store.example/pedido-exito-getnet/?pedido_id=1",
            "https://store.example/pedido-cancelado-getnet/?pedido_id=1",
        )

        self.assertEqual(redirect_url, "https://checkout.example/intent-123")
        self.assertTrue(
            post.call_args_list[0].args[0].endswith(
                "/authentication/oauth2/access_token"
            )
        )
        intent_call = post.call_args_list[1]
        self.assertTrue(
            intent_call.args[0].endswith("/dpy/web-checkout/v1/payment-intent")
        )
        self.assertEqual(intent_call.kwargs["json"]["payment"], {
            "currency": "ARS",
            "amount": 123400,
        })

    @patch("polls.views.create_payment_intent")
    def test_checkout_creates_getnet_order_and_redirects(self, create_intent):
        create_intent.return_value = "https://checkout.example/intent-123"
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
                "talle": "38",
                "cantidad": 1,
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
                "paymentMethod": "getnet",
                "document_number": "12345678",
                "billing_street": "Calle",
                "billing_number": "123",
                "postal_code": "5000",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://checkout.example/intent-123")
        pedido = Pedido.objects.filter(metodo_pago="getnet").latest("id")
        self.assertEqual(pedido.estado, "pendiente")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 2)
        self.assertEqual(
            create_intent.call_args.args[1]["document_number"],
            "12345678",
        )

    @patch("polls.services.payments.getnet.requests.post")
    def test_api_error_detail_redacts_oauth_secret(self, post):
        response = Mock(ok=False, status_code=403)
        response.json.return_value = {"error_description": "Rejected secret"}
        post.return_value = response

        with self.assertRaises(GetnetError) as error:
            _post(
                "https://api.pre.globalgetnet.com/authentication/oauth2/access_token",
                data={"client_secret": "secret"},
            )

        self.assertIn("HTTP 403", str(error.exception))
        self.assertNotIn("secret", str(error.exception))

    @patch("polls.services.payments.getnet.requests.post")
    def test_api_error_reads_nested_error_fields_and_redacts_customer_data(self, post):
        response = Mock(ok=False, status_code=403)
        response.json.return_value = {
            "errors": [{
                "errorCode": "WEB_CHECKOUT_DISABLED",
                "message": "Web Checkout disabled for ana@example.com",
            }]
        }
        post.return_value = response

        with self.assertRaises(GetnetError) as error:
            _post(
                "https://api.globalgetnet.com/dpy/web-checkout/v1/payment-intent",
                json={"customer": {"email": "ana@example.com"}},
            )

        self.assertIn("WEB_CHECKOUT_DISABLED", str(error.exception))
        self.assertIn("[redacted]", str(error.exception))
        self.assertNotIn("ana@example.com", str(error.exception))

    @patch("polls.services.payments.getnet.requests.post")
    def test_api_error_includes_access_denied_reference(self, post):
        response = Mock(ok=False, status_code=403)
        response.json.side_effect = ValueError
        response.text = (
            "<HTML><BODY><H1>Access Denied</H1>"
            "Reference&#32;&#35;18&#46;abc123&#46;40</BODY></HTML>"
        )
        post.return_value = response

        with self.assertRaises(GetnetError) as error:
            _post("https://api.pre.globalgetnet.com/authentication/oauth2/access_token")

        self.assertIn("Access Denied", str(error.exception))
        self.assertIn("#18.abc123.40", str(error.exception))

    @override_settings(
        GETNET_WEBHOOKS_USER="webhook-user",
        GETNET_WEBHOOKS_PASSWORD="webhook-password",
    )
    def test_webhook_authorization_requires_matching_basic_credentials(self):
        encoded = base64.b64encode(
            b"webhook-user:webhook-password"
        ).decode("ascii")

        self.assertTrue(verify_webhook_authorization(f"Basic {encoded}"))
        self.assertFalse(verify_webhook_authorization("Basic invalid"))

    @override_settings(
        GETNET_WEBHOOKS_USER="webhook-user",
        GETNET_WEBHOOKS_PASSWORD="webhook-password",
    )
    def test_webhook_endpoint_rejects_unauthenticated_requests(self):
        response = self.client.post(
            reverse("webhook_getnet"),
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Basic invalid",
        )

        self.assertEqual(response.status_code, 401)

    @override_settings(
        GETNET_WEBHOOKS_USER="webhook-user",
        GETNET_WEBHOOKS_PASSWORD="webhook-password",
    )
    @patch("polls.services.payments.getnet.enviar_notificaciones_pedido")
    def test_authorized_webhook_marks_order_paid_once(self, send_notification):
        encoded = base64.b64encode(
            b"webhook-user:webhook-password"
        ).decode("ascii")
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
        ItemPedido.objects.create(
            pedido=self.pedido,
            variacion=variacion,
            cantidad=1,
            precio_unitario=Decimal("1234"),
        )
        notification = {
            "order_id": str(self.pedido.id),
            "payment": {
                "amount": 123400,
                "currency": "ARS",
                "result": {"status": "Authorized"},
            },
        }

        for _ in range(2):
            response = self.client.post(
                reverse("webhook_getnet"),
                data=json.dumps(notification),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Basic {encoded}",
            )
            self.assertEqual(response.status_code, 200)

        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "pagado")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 1)
        send_notification.assert_called_once_with(self.pedido)

    @override_settings(
        GETNET_WEBHOOKS_USER="webhook-user",
        GETNET_WEBHOOKS_PASSWORD="webhook-password",
    )
    def test_webhook_rejects_mismatched_amount(self):
        encoded = base64.b64encode(
            b"webhook-user:webhook-password"
        ).decode("ascii")
        notification = {
            "order_id": str(self.pedido.id),
            "payment": {
                "amount": 1,
                "currency": "ARS",
                "result": {"status": "Approved"},
            },
        }

        with self.assertLogs("polls.views", level="ERROR"):
            response = self.client.post(
                reverse("webhook_getnet"),
                data=json.dumps(notification),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Basic {encoded}",
            )

        self.assertEqual(response.status_code, 400)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "pendiente")


class MercadoPagoPaymentTests(TestCase):
    def setUp(self):
        self.pedido = Pedido.objects.create(
            nombre="Ana",
            apellido="Pérez",
            email="ana@example.com",
            whatsapp="3511234567",
            direccion="Calle 123, Córdoba",
            metodo_pago="mercadopago",
            estado="pendiente",
            total=Decimal("1234"),
        )

    @override_settings(MERCADO_PAGO_ACCESS_TOKEN="access-token")
    @patch("polls.services.payments.mercadopago.mercadopago.SDK")
    def test_create_checkout_preference_returns_secure_checkout_url(self, sdk_factory):
        sdk = sdk_factory.return_value
        sdk.preference.return_value.create.return_value = {
            "status": 201,
            "response": {"init_point": "https://checkout.mercadopago.com/test"},
        }

        checkout_url = create_checkout_preference(
            self.pedido,
            "https://store.example/pedido-exito/?pedido_id=1",
            "https://store.example/pedido-cancelado/?pedido_id=1",
            "https://store.example/pedido-pendiente/?pedido_id=1",
            "https://store.example/webhook-mp/",
        )

        self.assertEqual(
            checkout_url,
            "https://checkout.mercadopago.com/test",
        )
        sdk.preference.return_value.create.assert_called_once_with({
            "items": [{
                "title": f"Pedido Waslala #{self.pedido.id}",
                "quantity": 1,
                "unit_price": 1234.0,
                "currency_id": "ARS",
            }],
            "payer": {"email": "ana@example.com"},
            "external_reference": str(self.pedido.id),
            "back_urls": {
                "success": "https://store.example/pedido-exito/?pedido_id=1",
                "failure": "https://store.example/pedido-cancelado/?pedido_id=1",
                "pending": "https://store.example/pedido-pendiente/?pedido_id=1",
            },
            "auto_return": "approved",
            "notification_url": "https://store.example/webhook-mp/",
        })

    @patch("polls.views.create_checkout_preference")
    def test_checkout_creates_mercado_pago_order_and_redirects(self, create_preference):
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
                "talle": "38",
                "cantidad": 1,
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

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://checkout.mercadopago.com/test")
        pedido = Pedido.objects.filter(metodo_pago="mercadopago").latest("id")
        self.assertEqual(pedido.estado, "pendiente")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 2)
        self.assertEqual(create_preference.call_args.args[0], pedido)
        self.assertIn(f"pedido_id={pedido.id}", create_preference.call_args.args[1])

    @override_settings(MERCADO_PAGO_WEBHOOK_SECRET="webhook-secret")
    @patch("polls.services.payments.mercadopago.enviar_notificaciones_pedido")
    @patch("polls.services.payments.mercadopago.mercadopago.SDK")
    def test_signed_approved_webhook_marks_order_paid_once(
        self,
        sdk_factory,
        send_notification,
    ):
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
        ItemPedido.objects.create(
            pedido=self.pedido,
            variacion=variacion,
            cantidad=1,
            precio_unitario=Decimal("1234"),
        )
        sdk = sdk_factory.return_value
        sdk.payment.return_value.get.return_value = {
            "status": 200,
            "response": {
                "external_reference": str(self.pedido.id),
                "transaction_amount": 1234,
                "currency_id": "ARS",
                "status": "approved",
            },
        }
        request_id = "request-123"
        timestamp = "1700000000"
        manifest = (
            f"id:payment-123;request-id:{request_id};ts:{timestamp};"
        )
        signature = hmac.new(
            b"webhook-secret",
            manifest.encode(),
            hashlib.sha256,
        ).hexdigest()

        for _ in range(2):
            response = self.client.post(
                f"{reverse('webhook_mercadopago')}?data.id=payment-123",
                data=json.dumps({"type": "payment", "data": {"id": "payment-123"}}),
                content_type="application/json",
                HTTP_X_SIGNATURE=f"ts={timestamp},v1={signature}",
                HTTP_X_REQUEST_ID=request_id,
            )
            self.assertEqual(response.status_code, 200)

        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "pagado")
        variacion.refresh_from_db()
        self.assertEqual(variacion.stock, 1)
        send_notification.assert_called_once_with(self.pedido)

    @override_settings(MERCADO_PAGO_WEBHOOK_SECRET="")
    def test_webhook_rejects_requests_when_secret_is_not_configured(self):
        response = self.client.post(
            f"{reverse('webhook_mercadopago')}?data.id=payment-123",
            data=json.dumps({"type": "payment", "data": {"id": "payment-123"}}),
            content_type="application/json",
            HTTP_X_SIGNATURE="ts=1,v1=invalid",
            HTTP_X_REQUEST_ID="request-123",
        )

        self.assertEqual(response.status_code, 401)

    @override_settings(MERCADO_PAGO_WEBHOOK_SECRET="webhook-secret")
    def test_webhook_rejects_invalid_signature(self):
        response = self.client.post(
            f"{reverse('webhook_mercadopago')}?data.id=payment-123",
            data=json.dumps({"type": "payment", "data": {"id": "payment-123"}}),
            content_type="application/json",
            HTTP_X_SIGNATURE="ts=1,v1=invalid",
            HTTP_X_REQUEST_ID="request-123",
        )

        self.assertEqual(response.status_code, 401)

    def test_notification_rejects_amount_that_does_not_match_order(self):
        with self.assertRaises(MercadoPagoNotificationError):
            process_mercadopago_notification({
                "external_reference": str(self.pedido.id),
                "transaction_amount": 1,
                "currency_id": "ARS",
                "status": "approved",
            })

        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "pendiente")

    def test_return_url_does_not_delete_order_before_webhook(self):
        response = self.client.get(
            reverse("pedido_error_mp"),
            {"pedido_id": self.pedido.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Pedido.objects.filter(pk=self.pedido.id).exists())
        self.assertEqual(Pedido.objects.get(pk=self.pedido.id).estado, "pendiente")
