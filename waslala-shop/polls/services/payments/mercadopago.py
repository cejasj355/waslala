import logging
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import transaction

from polls.models import Descuento, Pedido, VariacionProducto
from polls.utils import enviar_notificaciones_pedido


logger = logging.getLogger(__name__)


class MercadoPagoError(Exception):
    pass


class MercadoPagoNotificationError(Exception):
    pass


class MercadoPagoOrderNotFound(MercadoPagoNotificationError):
    pass


def create_checkout_preference(pedido, success_url, error_url, pending_url, notification_url):
    access_token = getattr(settings, "MERCADO_PAGO_ACCESS_TOKEN", "")
    if not access_token:
        raise MercadoPagoError("Falta configurar MERCADO_PAGO_ACCESS_TOKEN.")

    preference = {
        "items": [{
            "title": f"Pedido Waslala #{pedido.id}",
            "quantity": 1,
            "unit_price": float(pedido.total),
            "currency_id": "ARS",
        }],
        "payer": {"email": pedido.email},
        "external_reference": str(pedido.id),
        "back_urls": {
            "success": success_url,
            "failure": error_url,
            "pending": pending_url,
        },
        "auto_return": "approved",
        "notification_url": notification_url,
    }

    try:
        response = requests.post(
            "https://api.mercadopago.com/checkout/preferences",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=preference,
            timeout=15,
        )
        if not response.ok:
            logger.error(
                "MP %s | req_id=%s body=%s",
                response.status_code,
                response.headers.get("x-request-id"),
                response.text,
            )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise MercadoPagoError("No se pudo iniciar el pago con Mercado Pago.") from exc

    checkout_url = data.get("init_point") if isinstance(data, dict) else None
    if not checkout_url or not str(checkout_url).startswith("https://"):
        raise MercadoPagoError("Mercado Pago no devolvió una URL de checkout válida.")
    return checkout_url


def fetch_payment(payment_id):
    access_token = getattr(settings, "MERCADO_PAGO_ACCESS_TOKEN", "")
    if not access_token:
        raise MercadoPagoError("Falta configurar MERCADO_PAGO_ACCESS_TOKEN.")

    try:
        response = requests.get(
            f"https://api.mercadopago.com/v1/payments/{payment_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise MercadoPagoError("No se pudo consultar el pago en Mercado Pago.") from exc


def process_payment_notification(payment):
    if not isinstance(payment, dict):
        raise MercadoPagoNotificationError("El pago debe ser un objeto JSON.")

    try:
        pedido_id = int(payment.get("external_reference"))
        amount = Decimal(str(payment.get("transaction_amount")))
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise MercadoPagoNotificationError(
            "El pago contiene una referencia o un monto inválido."
        ) from exc

    status = payment.get("status")

    try:
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().get(
                pk=pedido_id,
                metodo_pago="mercadopago",
            )

            if amount != pedido.total or payment.get("currency_id") != "ARS":
                raise MercadoPagoNotificationError(
                    f"El monto o la moneda no coincide con el pedido {pedido_id}."
                )

            # Un pago rechazado no cancela el pedido: el cliente puede reintentar.
            if status == "cancelled":
                if pedido.estado == "pendiente":
                    pedido.estado = "cancelado"
                    pedido.save(update_fields=["estado"])
                return

            if status != "approved" or pedido.estado == "pagado":
                return

            if not pedido.stock_descontado:
                items = list(pedido.items.all())
                variaciones = VariacionProducto.objects.select_for_update().in_bulk(
                    [item.variacion_id for item in items]
                )
                hay_stock = all(
                    item.variacion_id in variaciones
                    and variaciones[item.variacion_id].stock >= item.cantidad
                    for item in items
                )
                if hay_stock:
                    for item in items:
                        variacion = variaciones[item.variacion_id]
                        variacion.stock -= item.cantidad
                        variacion.save(update_fields=["stock"])
                    pedido.stock_descontado = True
                else:
                    logger.error(
                        "REVISAR: pedido %s pagado sin stock suficiente.", pedido_id
                    )

            if pedido.codigo_descuento_id:
                descuento = Descuento.objects.select_for_update().get(
                    pk=pedido.codigo_descuento_id
                )
                descuento.usos_actuales += 1
                descuento.save(update_fields=["usos_actuales"])

            pedido.estado = "pagado"
            pedido.save(update_fields=["estado", "stock_descontado"])

    except Pedido.DoesNotExist as exc:
        raise MercadoPagoOrderNotFound(
            f"No se encontró el pedido Mercado Pago {pedido_id}."
        ) from exc

    enviar_notificaciones_pedido(pedido)