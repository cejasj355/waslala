import base64
import html
import hmac
import logging
import re
from decimal import Decimal
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.db import transaction

from polls.models import Descuento, Pedido, VariacionProducto
from polls.utils import enviar_notificaciones_pedido


logger = logging.getLogger(__name__)


class GetnetError(Exception):
    pass


class GetnetNotificationError(Exception):
    pass


class GetnetOrderNotFound(GetnetNotificationError):
    pass


def _required_setting(name):
    value = getattr(settings, name, "")
    if not value:
        raise GetnetError(f"Falta configurar {name}.")
    return value


def _amount_in_minor_units(amount):
    amount = Decimal(str(amount)) * 100
    if amount != amount.to_integral_value():
        raise GetnetError("El monto del pedido no tiene una precisión válida para Getnet.")
    return int(amount)


def _error_detail(response, request_kwargs):
    try:
        body = response.json()
    except ValueError:
        body = None

    details = []
    detail_keys = {
        "error_description",
        "message",
        "error",
        "detail",
        "description",
        "title",
        "error_message",
        "errormessage",
    }
    code_keys = {"code", "error_code", "errorcode", "status"}

    def collect_error_fields(value):
        if isinstance(value, dict):
            for key, nested_value in value.items():
                normalized_key = str(key).casefold()
                if normalized_key in detail_keys | code_keys and isinstance(
                    nested_value, (str, int)
                ):
                    text_value = str(nested_value).strip()
                    if text_value and text_value not in details:
                        details.append(text_value)
                collect_error_fields(nested_value)
        elif isinstance(value, (list, tuple)):
            for nested_value in value:
                collect_error_fields(nested_value)

    collect_error_fields(body)

    request_values = []

    def collect_strings(value):
        if isinstance(value, dict):
            for nested_value in value.values():
                collect_strings(nested_value)
        elif isinstance(value, (list, tuple)):
            for nested_value in value:
                collect_strings(nested_value)
        elif isinstance(value, str) and value:
            request_values.append(value)

    for key in ("data", "json", "headers"):
        collect_strings(request_kwargs.get(key))
    for value in sorted(request_values, key=len, reverse=True):
        details = [detail.replace(value, "[redacted]") for detail in details]

    text = getattr(response, "text", "")
    text = html.unescape(text) if isinstance(text, str) else ""
    if "access denied" in text.lower():
        reference = re.search(r"Reference\s*#?\s*([A-Za-z0-9._-]+)", text, re.IGNORECASE)
        if reference:
            return f"Access Denied; referencia #{reference.group(1)}"
        return "Access Denied (bloqueo del servidor)"

    if details:
        return "; ".join(details)[:300]

    plain_text = re.sub(r"<[^>]*>", " ", text)
    plain_text = re.sub(r"\s+", " ", plain_text).strip()
    for value in sorted(request_values, key=len, reverse=True):
        plain_text = plain_text.replace(value, "[redacted]")
    return plain_text[:300]


def _post(url, **kwargs):
    try:
        response = requests.post(url, timeout=20, allow_redirects=False, **kwargs)
    except requests.RequestException as exc:
        raise GetnetError("No se pudo conectar con Getnet.") from exc

    if not response.ok:
        detail = _error_detail(response, kwargs)
        parsed_url = urlsplit(url)
        safe_url = f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}"
        response_headers = getattr(response, "headers", {})
        if not isinstance(response_headers, dict):
            response_headers = {}
        content_type = response_headers.get("Content-Type", "unknown")
        request_id = next(
            (
                response_headers.get(header)
                for header in ("x-request-id", "x-correlation-id", "x-correlationid")
                if response_headers.get(header)
            ),
            "",
        )
        if not isinstance(request_id, str) or not re.fullmatch(
            r"[A-Za-z0-9._-]{1,120}", request_id
        ):
            request_id = ""
        response_text = getattr(response, "text", "")
        body_size = len(response_text) if isinstance(response_text, str) else 0
        diagnostic = detail or f"sin detalle (Content-Type: {content_type}; cuerpo: {body_size} caracteres)"
        if request_id:
            diagnostic = f"{diagnostic}; request-id: {request_id}"
        logger.error(
            "Getnet HTTP %s en %s: %s",
            response.status_code,
            safe_url,
            diagnostic,
        )
        message = f"Getnet respondió con HTTP {response.status_code}."
        if detail:
            message = f"{message} Detalle: {detail}"
        raise GetnetError(message)

    try:
        data = response.json()
    except ValueError as exc:
        raise GetnetError("Getnet devolvió una respuesta inválida.") from exc
    if not isinstance(data, dict):
        raise GetnetError("Getnet devolvió una respuesta inválida.")
    return data


def create_payment_intent(pedido, customer, success_url, error_url):
    base_url = _required_setting("URL_GETNET").rstrip("/")
    client_id = _required_setting("GETNET_CLIENT_ID")
    client_secret = _required_setting("GETNET_CLIENT_SECRET")

    token_data = _post(
        f"{base_url}/authentication/oauth2/access_token",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )
    access_token = token_data.get("access_token")
    if not access_token:
        raise GetnetError("Getnet no devolvió un token de acceso.")

    amount = _amount_in_minor_units(pedido.total)
    payload = {
        "mode": "instant",
        "order_id": str(pedido.id),
        "configurations": {
            "success_url": success_url,
            "error_url": error_url,
        },
        "payment": {
            "currency": "ARS",
            "amount": amount,
        },
        "product": [{
            "product_type": "cash_carry",
            "title": f"Pedido Waslala #{pedido.id}",
            "value": amount,
            "quantity": 1,
        }],
        "customer": {
            "customer_id": customer["document_number"],
            "first_name": pedido.nombre,
            "last_name": pedido.apellido,
            "name": f"{pedido.nombre} {pedido.apellido}".strip(),
            "email": pedido.email,
            "document_type": "DNI",
            "document_number": customer["document_number"],
            "phone_number": pedido.whatsapp,
            "billing_address": {
                "street": customer["street"],
                "number": customer["number"],
                "country": "AR",
                "postal_code": customer["postal_code"],
            },
        },
    }

    result = _post(
        f"{base_url}/dpy/web-checkout/v1/payment-intent",
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json=payload,
    )
    redirect_url = result.get("redirect_url")
    if not redirect_url:
        raise GetnetError("Getnet no devolvió la URL de checkout.")
    return redirect_url


def verify_webhook_authorization(authorization_header):
    username = getattr(settings, "GETNET_WEBHOOKS_USER", "")
    password = getattr(settings, "GETNET_WEBHOOKS_PASSWORD", "")
    if not username or not password or not authorization_header:
        return False

    expected_credentials = base64.b64encode(
        f"{username}:{password}".encode("utf-8")
    ).decode("ascii")
    expected_header = f"Basic {expected_credentials}"
    return hmac.compare_digest(authorization_header, expected_header)


def process_payment_notification(notification):
    if not isinstance(notification, dict):
        raise GetnetNotificationError("La notificación debe ser un objeto JSON.")

    order_id = notification.get("order_id")
    payment = notification.get("payment")
    result = payment.get("result") if isinstance(payment, dict) else None
    if not isinstance(result, dict):
        raise GetnetNotificationError("La notificación no contiene el resultado del pago.")

    try:
        pedido_id = int(order_id)
        amount = int(payment.get("amount"))
    except (TypeError, ValueError):
        raise GetnetNotificationError("La notificación contiene identificadores o montos inválidos.")

    status = str(result.get("status", "")).casefold()
    if status not in {"authorized", "approved", "denied"}:
        logger.info("Estado de pago Getnet no terminal para el pedido %s.", pedido_id)
        return

    try:
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().get(
                pk=pedido_id,
                metodo_pago="getnet",
            )

            expected_amount = _amount_in_minor_units(pedido.total)
            if amount != expected_amount or payment.get("currency") != "ARS":
                raise GetnetNotificationError(
                    f"El monto o la moneda de la notificación no coincide con el pedido {pedido_id}."
                )

            if pedido.estado == "pagado":
                return

            if status == "denied":
                if pedido.estado == "pendiente":
                    pedido.estado = "cancelado"
                    pedido.save(update_fields=["estado"])
                return

            if pedido.estado != "pendiente":
                logger.warning(
                    "Getnet notificó autorización para el pedido %s, que está en estado %s.",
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
                        "Stock insuficiente al confirmar pedido Getnet %s (ítem %s).",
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
        raise GetnetOrderNotFound(
            f"No se encontró el pedido Getnet {pedido_id}."
        ) from exc

    enviar_notificaciones_pedido(pedido)