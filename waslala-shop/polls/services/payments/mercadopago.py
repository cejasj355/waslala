import logging
from decimal import Decimal, InvalidOperation

import mercadopago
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


def _sdk():
    access_token = getattr(settings, "MERCADO_PAGO_ACCESS_TOKEN", "")
    if not access_token:
        raise MercadoPagoError("Falta configurar MERCADO_PAGO_ACCESS_TOKEN.")
    return mercadopago.SDK(access_token)


def create_checkout_preference(pedido, success_url, error_url, pending_url, notification_url):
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
        result = _sdk().preference().create(preference)
    except (requests.RequestException, ValueError) as exc:
        raise MercadoPagoError("No se pudo conectar con Mercado Pago.") from exc

    status = result.get("status") if isinstance(result, dict) else None
    if not isinstance(status, int) or status >= 400:
        raise MercadoPagoError("Mercado Pago no pudo crear la preferencia de pago.")
    response = result.get("response") if isinstance(result, dict) else None
    checkout_url = response.get("init_point") if isinstance(response, dict) else None
    if not checkout_url or not str(checkout_url).startswith("https://"):
        raise MercadoPagoError("Mercado Pago no devolvió una URL de checkout válida.")
    return checkout_url


def fetch_payment(payment_id):
    try:
        result = _sdk().payment().get(payment_id)
    except (requests.RequestException, ValueError) as exc:
        raise MercadoPagoError("No se pudo consultar el pago en Mercado Pago.") from exc

    status = result.get("status") if isinstance(result, dict) else None
    if not isinstance(status, int) or status >= 400:
        raise MercadoPagoError("Mercado Pago no pudo consultar el pago.")
    response = result.get("response") if isinstance(result, dict) else None
    if not isinstance(response, dict):
        raise MercadoPagoError("Mercado Pago devolvió una respuesta de pago inválida.")
    return response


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

            if status in {"rejected", "cancelled"}:
                if pedido.estado == "pendiente":
                    pedido.estado = "cancelado"
                    pedido.save(update_fields=["estado"])
                return

            if status != "approved" or pedido.estado == "pagado":
                return

            if pedido.estado != "pendiente":
                logger.warning(
                    "Mercado Pago notificó aprobación para el pedido %s, "
                    "que está en estado %s.",
                    pedido_id,
                    pedido.estado,
                )
                return

            items = list(pedido.items.select_related("variacion").all())
            variacion_ids = sorted({
                item.variacion_id for item in items if item.variacion_id is not None
            })
            variaciones = {
                variacion.id: variacion
                for variacion in VariacionProducto.objects.select_for_update()
                .filter(id__in=variacion_ids)
                .order_by("id")
            }

            for item in items:
                variacion = variaciones.get(item.variacion_id)
                if variacion is None or variacion.stock < item.cantidad:
                    logger.error(
                        "Stock insuficiente al confirmar pedido Mercado Pago %s "
                        "(ítem %s).",
                        pedido_id,
                        item.pk,
                    )
                    continue
                variacion.stock -= item.cantidad
                variacion.save(update_fields=["stock"])

            if pedido.codigo_descuento_id:
                descuento = Descuento.objects.select_for_update().get(
                    pk=pedido.codigo_descuento_id
                )
                descuento.usos_actuales += 1
                descuento.save(update_fields=["usos_actuales"])

            pedido.estado = "pagado"
            pedido.save(update_fields=["estado"])

    except Pedido.DoesNotExist as exc:
        raise MercadoPagoOrderNotFound(
            f"No se encontró el pedido Mercado Pago {pedido_id}."
        ) from exc

    enviar_notificaciones_pedido(pedido)
