from django.shortcuts import redirect, render, get_object_or_404
from .models import *
from .carrito import Carrito
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.conf import settings
from django.urls import reverse
import random
import logging
from django.utils.text import slugify as django_slugify
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
import json
from django.utils.text import slugify as django_slugify
from django.db import transaction
from .utils import enviar_notificaciones_pedido, convertir_a_webp
from decimal import InvalidOperation, Decimal
from django.utils import timezone
from django.utils.dateparse import parse_datetime
import json
import hmac
import hashlib
from .services.payments.getnet import (
    GetnetError,
    GetnetNotificationError,
    GetnetOrderNotFound,
    create_payment_intent,
    process_payment_notification,
    verify_webhook_authorization,
)
from .services.payments.mercadopago import (
    MercadoPagoError,
    MercadoPagoNotificationError,
    MercadoPagoOrderNotFound,
    create_checkout_preference,
    fetch_payment,
    process_payment_notification as process_mercadopago_notification,
)
# Create your views here.

logger = logging.getLogger(__name__)

def index(request):
    categorias = Categoria.objects.order_by('orden_inicio', 'nombre')

    return render(request, 'polls/index.html', {'categorias':categorias})

# polls/views.py

def catalogo(request):
    """
    Vista del catálogo principal con filtros dinámicos de Categorías,
    Talles (trayendo solo los existentes en la BD con stock) y Precios.
    """
    productos = Producto.objects.exclude(categoria__slug='accesorios').order_by(
        'categoria__orden_inicio', 'id'
    )

    # 1. Capturamos los filtros de la URL
    cat_urls = request.GET.getlist('categoria')
    talles_urls = request.GET.getlist('talle')
    precio_max = request.GET.get('precio_max', '').strip()

    # 2. Excluimos accesorios (como hacías originalmente) y filtramos por categorías
    if cat_urls:
        productos = productos.filter(categoria__slug__in=cat_urls)

    # 3. Aplicamos el filtro de Talles seleccionados por el usuario
    if talles_urls:
        productos = productos.filter(
            colores__variaciones__talle__in=talles_urls,
            colores__variaciones__stock__gt=0
        ).distinct()

    # 4. Aplicamos el filtro de Precio Máximo
    if precio_max:
        try:
            productos = productos.filter(precio__lte=float(precio_max))
        except ValueError:
            pass

    # =========================================================================
    # 🔥 MAGIA ACÁ: TRAER SOLO LOS TALLES EXISTENTES Y CON STOCK REAL EN LA BD
    # =========================================================================
    # Buscamos en VariacionProducto todos los talles donde el stock sea mayor a 0,
    # sacamos los valores de la columna 'talle' y usamos distinct() para que no se repitan.
    talles_en_bd = VariacionProducto.objects.filter(stock__gt=0)\
                                             .exclude(producto_color__producto__categoria__slug='accesorios')\
                                             .values_list('talle', flat=True)\
                                             .distinct()
    
    # Ordenamos la lista de talles para que quede impecable en el HTML
    talles_filtro = sorted(list(talles_en_bd))
    # 5. Traemos las categorías para el filtro lateral
    categorias_filtro = Categoria.objects.exclude(slug="accesorios").order_by(
        '-primera_catalogo', 'nombre'
    )

    context = {
        'productos': productos,
        'categorias_filtro': categorias_filtro,
        'talles_filtro': talles_filtro,  # <-- Ahora viajan solo los talles reales de tu BD
        'categorias_seleccionadas': cat_urls,
        'talles_seleccionados': talles_urls,
        'precio_max_seleccionado': precio_max,
    }
    return render(request, 'polls/catalogo.html', context)

# polls/views.py
def pedido_exito_mp(request):
    """
    Se ejecuta cuando Mercado Pago redirige con éxito al usuario.
    Solo muestra la pantalla; el estado 'pagado' lo actualiza el webhook.
    """
    carrito = Carrito(request)
    carrito.limpiar()

    pedido_id = request.GET.get('pedido_id')
    pedido = None

    if pedido_id:
        pedido = get_object_or_404(Pedido, id=int(pedido_id))

    return render(request, 'polls/pedido_exito.html', {'pedido': pedido})


def pedido_error_mp(request):
    """Muestra el resultado de vuelta; el webhook es quien cambia el estado."""
    pedido_id = request.GET.get('pedido_id')
    pedido = None
    if pedido_id:
        try:
            pedido = Pedido.objects.get(
                id=int(pedido_id),
                metodo_pago='mercadopago',
            )
        except (Pedido.DoesNotExist, ValueError):
            pass

    return render(request, 'polls/pedido_error.html', {'pedido': pedido})


def pedido_pendiente_mp(request):
    """
    Se ejecuta si el pago quedó retenido o es un medio en efectivo diferido (Rapipago/Pago Fácil).
    """
    carrito = Carrito(request)
    carrito.limpiar()  # Se limpia porque el pedido ya fue procesado por la pasarela
    
    pedido_id = request.GET.get('pedido_id')
    pedido = None
    if pedido_id:
        pedido = get_object_or_404(Pedido, id=int(pedido_id))
        
    return render(request, 'polls/pedido_pendiente.html', {'pedido': pedido})


def pedido_exito_getnet(request):
    pedido = get_object_or_404(
        Pedido,
        id=request.GET.get('pedido_id'),
        metodo_pago='getnet',
    )
    Carrito(request).limpiar()
    return render(request, 'polls/pedido_exito.html', {'pedido': pedido})


def pedido_cancelado_getnet(request):
    pedido_id = request.GET.get('pedido_id')
    pedido = None
    if pedido_id:
        pedido = get_object_or_404(
            Pedido,
            id=pedido_id,
            metodo_pago='getnet',
        )
    return render(request, 'polls/pedido_error.html', {'pedido': pedido})


@csrf_exempt
def webhook_getnet(request):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not verify_webhook_authorization(request.headers.get('Authorization', '')):
        return HttpResponse(status=401)

    try:
        notification = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)

    try:
        process_payment_notification(notification)
    except GetnetOrderNotFound:
        logger.exception("Getnet notificó un pedido inexistente.")
        return HttpResponse(status=404)
    except GetnetNotificationError:
        logger.exception("Se rechazó una notificación inválida de Getnet.")
        return HttpResponse(status=400)

    return HttpResponse(status=200)


def accesorios(request):
    """
    Vista exclusiva para Accesorios con soporte para filtros dinámicos 
    de Talles cargados en la BD y Rango de Precios.
    """
    # 1. Obtenemos la categoría base de accesorios o tiramos un 404 si no existe
    categoria_accesorios = get_object_or_404(Categoria, slug='accesorios')
    productos = categoria_accesorios.productos.all()

    # 2. Capturamos los parámetros de filtrado desde la URL (Método GET)
    talles_urls = request.GET.getlist('talle')
    precio_max = request.GET.get('precio_max', '').strip()

    # 3. Aplicamos el filtro de Talles en caso de que se seleccionen
    # Evaluamos que las variaciones correspondan al talle y tengan stock disponible (> 0)
    if talles_urls:
        productos = productos.filter(
            colores__variaciones__talle__in=talles_urls,
            colores__variaciones__stock__gt=0
        ).distinct()

    # 4. Aplicamos el filtro de Precio Máximo
    if precio_max:
        try:
            productos = productos.filter(precio__lte=float(precio_max))
        except ValueError:
            pass

    # 5. Mágia de Talles Dinámicos: Traemos SOLO los talles existentes en la BD con stock real
    # Pero acá los filtramos para que pertenezcan únicamente a la categoría accesorios
    talles_en_bd = VariacionProducto.objects.filter(
        stock__gt=0,
        producto_color__producto__categoria=categoria_accesorios
    ).values_list('talle', flat=True).distinct()
    
    # Los ordenamos de forma prolija (alfabética o numérica)
    talles_filtro = sorted(list(talles_en_bd))

    # Contexto para renderizar la plantilla de accesorios
    context = {
        'productos': productos,
        'talles_filtro': talles_filtro,
        'talles_seleccionados': talles_urls,
        'precio_max_seleccionado': precio_max,
        # Dejamos 'categorias_filtro' vacío o no lo iteramos, ya que estamos fijos en Accesorios
        'categorias_filtro': [], 
        'categorias_seleccionadas': []
    }
    return render(request, 'polls/accesorios.html', context)

def producto(request, slug):
    # Obtengo los datos del producto seleccionado, por el slug
    producto = get_object_or_404(
        Producto.objects.prefetch_related('colores__variaciones', 'colores__imagenes_adicionales'), 
        slug=slug
    )
    productos_sugeridos = (
        Producto.objects.exclude(pk=producto.pk)
        .prefetch_related('colores')
        .order_by('?')[:8]
    )

    return render(request, 'polls/producto.html', {
        'producto': producto,
        'productos_sugeridos': productos_sugeridos,
    })
def nosotros(request):
    return render(request, 'polls/nosotros.html')

def login(request):
    return render(request, 'polls/login.html')

def carrito(request):
    carrito_sesion = request.session.get('carrito', {})
    total = 0
    
    # Recorremos cada elemento del carrito para sumar sus subtotales
    for item in carrito_sesion.values():
        total += float(item['total'])
        
    return render(request, 'polls/carrito.html', {
        'total_carrito': f"{total:,.0f}" # Formatea el número sin decimales (Ej: 15000)
    })

def _validar_codigo_descuento(codigo_str, subtotal):
    """
    Busca y valida un código de descuento contra un subtotal dado.
    Devuelve una tupla (descuento_obj_o_None, monto_descuento, mensaje_error).
    Nunca lanza excepción: si algo falla, devuelve (None, Decimal('0'), 'mensaje').
    """
    codigo_str = (codigo_str or '').strip().upper()
    if not codigo_str:
        return None, Decimal('0'), None  # No se ingresó código: no es un error, simplemente no hay descuento

    try:
        descuento = Descuento.objects.get(codigo__iexact=codigo_str)
    except Descuento.DoesNotExist:
        return None, Decimal('0'), 'El código ingresado no existe.'

    valido, mensaje = descuento.es_valido()
    if not valido:
        return None, Decimal('0'), mensaje

    monto_descuento = descuento.calcular_descuento(subtotal)
    return descuento, monto_descuento, None


def _prorratear_descuento(carrito_items, descuento_total):
    """
    Distribuye el monto de descuento proporcionalmente entre los ítems del
    carrito, devolviendo un dict {item_id: precio_unitario_ajustado}.
    Esto permite reflejar el descuento tanto en los ItemPedido guardados en
    la base como en los ítems que se envían a la preferencia de Mercado Pago
    (que no admite un ítem de descuento con precio negativo).
    """
    subtotal = sum(Decimal(str(item['precio'])) * item['cantidad'] for item in carrito_items.values())
    ajustados = {}

    if descuento_total <= 0 or subtotal <= 0:
        for item_id, item in carrito_items.items():
            ajustados[item_id] = Decimal(str(item['precio']))
        return ajustados

    restante = descuento_total
    items_ids = list(carrito_items.keys())
    for idx, item_id in enumerate(items_ids):
        item = carrito_items[item_id]
        precio = Decimal(str(item['precio']))
        cantidad = item['cantidad']
        item_subtotal = precio * cantidad

        if idx == len(items_ids) - 1:
            # El último ítem se lleva lo que quede, para evitar diferencias de redondeo
            descuento_item = restante
        else:
            proporcion = item_subtotal / subtotal
            descuento_item = (descuento_total * proporcion).quantize(Decimal('1'))
            restante -= descuento_item

        nuevo_precio_unitario = precio - (descuento_item / cantidad)
        if nuevo_precio_unitario < 0:
            nuevo_precio_unitario = Decimal('0')
        ajustados[item_id] = nuevo_precio_unitario.quantize(Decimal('1'))

    return ajustados


def aplicar_codigo_descuento_ajax(request):
    """
    Endpoint AJAX usado por el botón "Aplicar" del checkout.
    Solo valida y muestra una vista previa del descuento; NO consume el uso
    del código (eso pasa recién cuando el pedido/pago se confirma).
    """
    carrito = Carrito(request)
    if not carrito.carrito:
        return JsonResponse({'valido': False, 'error': 'El carrito está vacío.'}, status=400)

    codigo_str = request.GET.get('codigo') or request.POST.get('codigo', '')
    subtotal = sum(Decimal(str(item['precio'])) * item['cantidad'] for item in carrito.carrito.values())

    descuento_obj, monto_descuento, error = _validar_codigo_descuento(codigo_str, subtotal)

    if error:
        return JsonResponse({'valido': False, 'error': error}, status=400)
    if descuento_obj is None:
        return JsonResponse({'valido': False, 'error': 'Ingresá un código.'}, status=400)

    nuevo_total = subtotal - monto_descuento
    return JsonResponse({
        'valido': True,
        'codigo': descuento_obj.codigo,
        'descuento': f"{monto_descuento:,.0f}",
        'subtotal': f"{subtotal:,.0f}",
        'nuevo_total': f"{nuevo_total:,.0f}",
    })


def checkout(request):
    carrito = Carrito(request)
    if not carrito.carrito or len(carrito.carrito) == 0:
        return redirect('carrito')

    # Calculamos totales y cantidades para el resumen lateral
    subtotal = sum(Decimal(str(item['precio'])) * item['cantidad'] for item in carrito.carrito.values())
    envio = Decimal('0')  # Cambiar si tenés costo de envío calculable
    total_pedido = subtotal + envio

    cantidad_total = sum(item['cantidad'] for item in carrito.carrito.values())

    if request.method == 'POST':
        nombre = request.POST.get('nombre', '').strip()
        apellido = request.POST.get('apellido', '').strip()
        email = request.POST.get('email', '').strip()
        whatsapp = request.POST.get('whatsapp', '').strip()
        direccion = request.POST.get('direccion', '').strip()
        metodo_pago = request.POST.get('paymentMethod')
        codigo_str = request.POST.get('codigo_descuento', '').strip()
        datos_getnet = {
            'document_number': request.POST.get('document_number', '').strip(),
            'street': request.POST.get('billing_street', '').strip(),
            'number': request.POST.get('billing_number', '').strip(),
            'postal_code': request.POST.get('postal_code', '').strip(),
        }

        if not all([nombre, apellido, email, whatsapp, direccion, metodo_pago]):
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': 'Todos los campos son obligatorios.'
            })
        if metodo_pago not in {'mercadopago', 'getnet', 'efectivo'}:
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': 'Seleccioná un método de pago válido.'
            })
        if metodo_pago == 'getnet' and not all(datos_getnet.values()):
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': 'Completá tu DNI y domicilio de facturación para pagar con Getnet.'
            })

        # --- Validamos el código de descuento en el servidor (nunca confiar en lo que mandó el JS) ---
        descuento_obj, monto_descuento, error_codigo = _validar_codigo_descuento(codigo_str, subtotal)
        if error_codigo:
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': error_codigo, 'codigo_descuento': codigo_str
            })

        total_pedido = subtotal - monto_descuento + envio

        # Prorrateamos el descuento entre los ítems del pedido.
        precios_ajustados = _prorratear_descuento(carrito.carrito, monto_descuento)

        pedido = None
        try:
            with transaction.atomic():
                # 1. Creamos el registro del Pedido en la Base de Datos
                pedido = Pedido.objects.create(
                    nombre=nombre,
                    apellido=apellido,
                    email=email,
                    whatsapp=whatsapp,
                    direccion=direccion,
                    metodo_pago=metodo_pago,
                    total=total_pedido,
                    estado='pendiente',
                    codigo_descuento=descuento_obj,
                    descuento_aplicado=monto_descuento
                )

                # 2. Guardamos los ítems del carrito asociados a este pedido
                for item_id, item in carrito.carrito.items():
                    variacion = get_object_or_404(VariacionProducto, id=int(item_id))
                    
                    # Validación de stock físico (siempre se valida, sin importar el método de pago)
                    if variacion.stock < item['cantidad']:
                        raise ValueError(f"Stock insuficiente para {item['nombre']} (Talle: {variacion.talle.talle})")

                    # Payment providers confirm payment by webhook; stock is deducted only then.
                    if metodo_pago == 'efectivo':
                        variacion.stock -= item['cantidad']
                        variacion.save()

                    ItemPedido.objects.create(
                        pedido=pedido,
                        variacion=variacion,
                        cantidad=item['cantidad'],
                        precio_unitario=precios_ajustados[item_id]
                    )

                # Provider discount usage is consumed only after payment confirmation.
                if descuento_obj and metodo_pago == 'efectivo':
                    descuento_bloqueado = Descuento.objects.select_for_update().get(id=descuento_obj.id)
                    descuento_bloqueado.usos_actuales += 1
                    descuento_bloqueado.save()

            if metodo_pago == 'getnet':
                success_url = (
                    f"{request.build_absolute_uri(reverse('pedido_exito_getnet'))}"
                    f"?pedido_id={pedido.id}"
                )
                error_url = (
                    f"{request.build_absolute_uri(reverse('pedido_cancelado_getnet'))}"
                    f"?pedido_id={pedido.id}"
                )
                checkout_url = create_payment_intent(
                    pedido,
                    datos_getnet,
                    success_url,
                    error_url,
                )
                return redirect(checkout_url)

            if metodo_pago == 'mercadopago':
                success_url = (
                    f"{request.build_absolute_uri(reverse('pedido_exito_mp'))}"
                    f"?pedido_id={pedido.id}"
                )
                error_url = (
                    f"{request.build_absolute_uri(reverse('pedido_error_mp'))}"
                    f"?pedido_id={pedido.id}"
                )
                pending_url = (
                    f"{request.build_absolute_uri(reverse('pedido_pendiente_mp'))}"
                    f"?pedido_id={pedido.id}"
                )
                checkout_url = create_checkout_preference(
                    pedido,
                    success_url,
                    error_url,
                    pending_url,
                    request.build_absolute_uri(reverse('webhook_mercadopago')),
                )
                return redirect(checkout_url)

            enviar_notificaciones_pedido(pedido)
            carrito.limpiar()
            return render(request, 'polls/pedido_exito.html', {'pedido': pedido})

        except MercadoPagoError:
            logger.exception(
                "No se pudo iniciar el checkout de Mercado Pago para el pedido %s.",
                pedido.id if pedido else 'sin asignar',
            )
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': 'No se pudo iniciar el pago con Mercado Pago. El pedido quedó pendiente; contactanos antes de volver a intentarlo.'
            })
        except GetnetError:
            logger.exception(
                "No se pudo iniciar el checkout de Getnet para el pedido %s.",
                pedido.id if pedido else 'sin asignar',
            )
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': 'No se pudo iniciar el pago con Getnet. El pedido quedó pendiente; no reintentes si llegaste a ver el checkout. Contactanos para revisar el estado.'
            })
        except ValueError as e:
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': str(e)
            })
        except Exception as e:
            return render(request, 'polls/checkout.html', {
                'carrito': carrito, 'total': total_pedido, 'cantidad_total': cantidad_total,
                'error': f"Ocurrió un error inesperado: {str(e)}"
            })

    return render(request, 'polls/checkout.html', {
        'carrito': carrito,
        'total': total_pedido,
        'cantidad_total': cantidad_total
    })

def _validar_firma_mercadopago(request):
    """
    Valida que la notificación recibida realmente provenga de Mercado Pago,
    siguiendo el algoritmo oficial de validación por firma HMAC-SHA256
    (header x-signature). Devuelve True si la firma es válida.
    """
    x_signature = request.headers.get('x-signature', '')
    x_request_id = request.headers.get('x-request-id', '')
    data_id = request.GET.get('data.id', '')
    secret = getattr(settings, 'MERCADO_PAGO_WEBHOOK_SECRET', '')

    if not x_signature or not x_request_id or not data_id or not secret:
        return False

    # Según la doc oficial: si el data.id es alfanumérico, debe ir en minúsculas
    if data_id.isalnum():
        data_id = data_id.lower()

    # El header viene como "ts=...,v1=..." -> lo separamos
    ts = None
    v1 = None
    for parte in x_signature.split(','):
        if '=' not in parte:
            continue
        clave, valor = parte.split('=', 1)
        clave = clave.strip()
        valor = valor.strip()
        if clave == 'ts':
            ts = valor
        elif clave == 'v1':
            v1 = valor

    if not ts or not v1:
        return False

    # Armamos el manifest exacto que pide Mercado Pago y calculamos el HMAC
    manifest = f"id:{data_id};request-id:{x_request_id};ts:{ts};"
    firma_calculada = hmac.new(
        secret.encode(),
        msg=manifest.encode(),
        digestmod=hashlib.sha256
    ).hexdigest()

    # Comparación segura (evita timing attacks)
    return hmac.compare_digest(firma_calculada, v1)

@csrf_exempt
def webhook_mercadopago(request):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _validar_firma_mercadopago(request):
        return HttpResponse(status=401)

    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    if data.get('type') != 'payment':
        return HttpResponse(status=200)

    payment_data = data.get('data')
    payment_id = payment_data.get('id') if isinstance(payment_data, dict) else None
    if not payment_id:
        return HttpResponse(status=400)

    try:
        payment = fetch_payment(payment_id)
        process_mercadopago_notification(payment)
    except MercadoPagoOrderNotFound:
        logger.exception("Mercado Pago notificó un pedido inexistente.")
        return HttpResponse(status=404)
    except MercadoPagoNotificationError:
        logger.exception("Se rechazó una notificación inválida de Mercado Pago.")
        return HttpResponse(status=400)
    except MercadoPagoError:
        logger.exception("No se pudo consultar la notificación de Mercado Pago.")
        return HttpResponse(status=502)

    return HttpResponse(status=200)






def agregar_ajax(request, variacion_id):
    carrito = Carrito(request)
    # Buscamos la combinación exacta de Color + Talle
    variacion = get_object_or_404(VariacionProducto, id=variacion_id)
    
    # Capturamos la cantidad (si no se especifica, por defecto sumamos 1)
    cantidad_a_agregar = int(request.GET.get('cantidad', 1))
    
    id_var_str = str(variacion.id)
    # Validación estricta de Stock real en Base de Datos
    cantidad_en_carrito = 0

    if id_var_str in carrito.carrito:
        cantidad_en_carrito = carrito.carrito[id_var_str]['cantidad']

    cantidad_solicitada = cantidad_en_carrito + cantidad_a_agregar

    if variacion.stock >= cantidad_solicitada:
        carrito.add(variacion=variacion, cantidad=cantidad_a_agregar)
        return JsonResponse({
            'cart_count': len(carrito.carrito),
            'message': f'{variacion.producto_color.producto.nombre} ({variacion.producto_color.color} - Talle {variacion.talle}) x{cantidad_a_agregar} añadido con éxito.'
        })
    else:
        if cantidad_en_carrito > 0:
            return JsonResponse({
                'error': f'No puedes agregar mas unidades. el stock maximo disponible es {variacion.stock}'
            }, status=400)
        else:
            return JsonResponse({
                'error': f'Stock insuficiente. Solo quedan {variacion.stock} unidades de esta variante.'
            }, status=400)
        
def eliminar_del_carrito(request, variacion_id):
    carrito = Carrito(request)
    id_var_str = str(variacion_id)
    
    try:
        # Intentamos buscar la variación en la base de datos
        variacion = VariacionProducto.objects.get(id=variacion_id)
        # Si existe, la eliminamos usando el método normal de tu clase Carrito
        carrito.delete(variacion)
    except VariacionProducto.DoesNotExist:
        # ¡Acá está la solución! Si el objeto ya no existe en la DB,
        # lo removemos directamente de la sesión para limpiar el "fantasma"
        if 'carrito' in request.session:
            carrito_sesion = request.session['carrito']
            if id_var_str in carrito_sesion:
                del carrito_sesion[id_var_str]
                request.session['carrito'] = carrito_sesion
                # Forzamos a Django a guardar la sesión modificada
                request.session.modified = True
                
    return redirect('carrito')

def actualizar_carrito_ajax(request, variacion_id):
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        carrito = Carrito(request)
        variacion = get_object_or_404(VariacionProducto, id=variacion_id)
        
        nueva_cantidad = int(request.GET.get('cantidad', 1))
        
        if nueva_cantidad < 1:
            return JsonResponse({'error': 'La cantidad mínima es 1 unidad.'}, status=400)
            
        # Validación de Stock
        if nueva_cantidad > variacion.stock:
            return JsonResponse({
                'error': f'Lo sentimos, solo quedan {variacion.stock} unidades en talle {variacion.talle}.',
                'stock_disponible': variacion.stock
            }, status=400)
            
        # Actualizamos la sesión usando tu método nativo de carrito.py
        carrito.update_carrito(variacion=variacion, nueva_cantidad=nueva_cantidad)
        
        # --- CÁLCULO DE VALORES EN TIEMPO REAL ---
        id_var_str = str(variacion.id)
        nuevo_subtotal = 0
        nuevo_total_general = 0
        
        # Obtenemos el subtotal recién calculado del producto modificado
        if id_var_str in carrito.carrito:
            nuevo_subtotal = float(carrito.carrito[id_var_str]['total'])
            
        # Sumamos el total de todo el carrito actual para mandárselo al frontend
        for item in carrito.carrito.values():
            nuevo_total_general += float(item['total'])
        
        return JsonResponse({
            'success': True,
            'cart_count': len(carrito.carrito),
            'nuevo_subtotal': nuevo_subtotal,
            'nuevo_total_general': nuevo_total_general
        })
        
    return JsonResponse({'error': 'Solicitud no válida.'}, status=400)

@login_required
def panel_inventario(request):
    # Traemos los productos, sus colores y sus talles optimizados de una sola vez
    productos_color = ProductoColor.objects.select_related('producto', 'producto__categoria').prefetch_related('variaciones').all()
    return render(request, 'polls/inventario_sistema.html', {'productos_color': productos_color})

@login_required
def cambiar_stock_ajax(request, variacion_id):
    """ Modifica el stock sumando o restando desde los botones + y - """
    if request.method == 'POST':
        variacion = get_object_or_404(VariacionProducto, id=variacion_id)
        nuevo_stock = request.POST.get('stock')
        if nuevo_stock is not None:
            variacion.stock = int(nuevo_stock)
            variacion.save()
            return JsonResponse({'status': 'success', 'nuevo_stock': variacion.stock})
    return JsonResponse({'status': 'error'}, status=400)

def crear_producto_unificado(request):
    categorias = Categoria.objects.all()

    if request.method == 'POST':
        nombre = request.POST.get('nombre')
        categoria_id = request.POST.get('categoria')
        precio_raw = request.POST.get('precio', '').strip()
        precio_descuento_raw = request.POST.get('precio_descuento', '').strip()
        descuento_activo = request.POST.get('descuento_activo') == 'on'
        descripcion = request.POST.get('descripcion', '')
        
        colores = request.POST.getlist('colores[]')
        talles = request.POST.getlist('talles[]')
        stocks = request.POST.getlist('stocks[]')

        # 1. --- VALIDACIÓN DEL PRECIO ---
        try:
            precio_raw = precio_raw.replace(',', '.')
            precio = Decimal(precio_raw) if precio_raw else Decimal('0')
        except InvalidOperation:
            precio = Decimal('0') 

        # 1.b --- VALIDACIÓN DEL PRECIO DE OFERTA (opcional: vacío = sin oferta) ---
        precio_descuento = None
        if precio_descuento_raw:
            try:
                precio_descuento_raw = precio_descuento_raw.replace(',', '.')
                precio_descuento = Decimal(precio_descuento_raw)
            except InvalidOperation:
                precio_descuento = None

        # 2. --- CREACIÓN AUTOMÁTICA DEL SLUG (SEGURO) 🚀 ---
        slug_generado = django_slugify(nombre)
        
        # Seguro anti-duplicados por si se repite el nombre del producto
        if Producto.objects.filter(slug=slug_generado).exists():
            slug_generado = f"{slug_generado}-{random.randint(100, 999)}"

        try:
            with transaction.atomic():
                # 3. Creamos el Producto Padre
                categoria = Categoria.objects.get(id=categoria_id) if categoria_id else None
                producto = Producto.objects.create(
                    nombre=nombre,
                    slug=slug_generado,
                    categoria=categoria,
                    precio=precio,
                    precio_descuento=precio_descuento,
                    descuento_activo=descuento_activo,
                    descripcion=descripcion
                )

                # 4. Iteramos cada color enviado desde el formulario unificado
                for i in range(len(colores)):
                    nombre_color = colores[i].strip().upper()
                    if not nombre_color:
                        continue

                    # Capturamos los archivos de imagen subidos para este bloque de color
                    archivos_imagenes = request.FILES.getlist(f'imagenes_{i}[]')
                    
                    # Determinamos la imagen principal (obligatoria en tu modelo ProductoColor)
                    foto_principal = None
                    if archivos_imagenes:
                        # Sacamos la primera imagen de la lista para usarla como portada
                        # y la convertimos a WebP para que pese menos en el servidor
                        foto_principal = convertir_a_webp(archivos_imagenes.pop(0))
                        
                    prod_color = ProductoColor.objects.create(
                        producto=producto,
                        color=nombre_color,
                        imagen_principal=foto_principal  # <-- Asignada de forma segura
                    )

                    # --- PROCESAR LAS IMÁGENES ADICIONALES RESTANTES ---
                    for orden_index, archivo in enumerate(archivos_imagenes):
                        ImagenProducto.objects.create(
                            producto_color=prod_color,
                            imagen=convertir_a_webp(archivo),
                            orden=orden_index + 1
                        )

                    # 5. Procesamos las curvas de talles y stock para este color
                    lista_talles = talles[i].split(',')
                    lista_stocks = stocks[i].split(',')

                    for t, s in zip(lista_talles, lista_stocks):
                        talle_limpio = t.strip()
                        stock_limpio = s.strip()
                        if talle_limpio:
                            VariacionProducto.objects.create(
                                producto_color=prod_color,
                                talle=talle_limpio,
                                stock=int(stock_limpio) if stock_limpio else 0
                            )
                
                return redirect('panel_inventario')
                
        except Exception as e:
            print(f"Error crítico al guardar en la Base de Datos: {e}")

    return render(request, 'polls/crear_producto.html', {'categorias': categorias})

@login_required
def editar_producto_unificado(request, producto_id):
    producto = get_object_or_404(Producto.objects.prefetch_related('colores__variaciones', 'colores__imagenes_adicionales'), id=producto_id)
    categorias = Categoria.objects.all()

    if request.method == 'POST':
        nombre = request.POST.get('nombre')
        categoria_id = request.POST.get('categoria')
        precio_raw = request.POST.get('precio', '').strip()
        precio_descuento_raw = request.POST.get('precio_descuento', '').strip()
        descuento_activo = request.POST.get('descuento_activo') == 'on'
        descripcion = request.POST.get('descripcion', '')
        
        colores = request.POST.getlist('colores[]')
        talles = request.POST.getlist('talles[]')
        stocks = request.POST.getlist('stocks[]')

        # 1. Validación del precio
        try:
            precio_raw = precio_raw.replace(',', '.')
            precio = Decimal(precio_raw) if precio_raw else Decimal('0')
        except InvalidOperation:
            precio = Decimal('0')

        # 1.b Validación del precio de descuento (opcional: vacío = sin oferta)
        precio_descuento = None
        if precio_descuento_raw:
            try:
                precio_descuento_raw = precio_descuento_raw.replace(',', '.')
                precio_descuento = Decimal(precio_descuento_raw)
            except InvalidOperation:
                precio_descuento = None

        try:
            with transaction.atomic():
                # 2. MODIFICADO: Respaldar las RUTAS en texto (.name) en lugar de los objetos Django completos
                colores_viejos_dict = {}
                for col_viejo in producto.colores.all():
                    nombre_limpio = col_viejo.color.strip().upper()
                    colores_viejos_dict[nombre_limpio] = {
                        # Guardamos el string de la ruta para que no le afecte el delete()
                        'imagen_principal_path': col_viejo.imagen_principal.name if col_viejo.imagen_principal else None,
                        'imagenes_adicionales_paths': [img.imagen.name for img in col_viejo.imagenes_adicionales.all()]
                    }

                # 3. Actualizar los datos del Producto Padre
                categoria = Categoria.objects.get(id=categoria_id) if categoria_id else None
                producto.nombre = nombre
                producto.categoria = categoria
                producto.precio = precio
                producto.precio_descuento = precio_descuento
                producto.descuento_activo = descuento_activo
                producto.descripcion = descripcion
                
                if producto.nombre != nombre:
                    slug_generado = django_slugify(nombre)
                    if Producto.objects.filter(slug=slug_generado).exclude(id=producto.id).exists():
                        slug_generado = f"{slug_generado}-{random.randint(100, 999)}"
                    producto.slug = slug_generado
                producto.save()

                # 4. Ahora sí, limpiamos las relaciones viejas de manera segura en la transacción
                producto.colores.all().delete()

                # 5. Iterar y reconstruir la estructura modificada
                for i in range(len(colores)):
                    nombre_color = colores[i].strip().upper()
                    if not nombre_color:
                        continue

                    # Capturar archivos nuevos si es que el usuario los subió
                    archivos_imagenes = request.FILES.getlist(f'imagenes_{i}[]')
                    
                    foto_principal = None
                    imagenes_extra_a_crear = []

                    if archivos_imagenes:
                        # Si subió archivos nuevos, la primera se vuelve la principal
                        # y convertimos TODAS a WebP antes de guardarlas
                        archivos_imagenes = [convertir_a_webp(a) for a in archivos_imagenes]
                        foto_principal = archivos_imagenes.pop(0)
                        imagenes_extra_a_crear = archivos_imagenes
                    else:
                        # MODIFICADO: Si no subió archivos, heredamos la RUTA en texto del archivo existente
                        if nombre_color in colores_viejos_dict:
                            foto_principal = colores_viejos_dict[nombre_color]['imagen_principal_path']

                    # Crear el nuevo contenedor de color
                    prod_color = ProductoColor.objects.create(
                        producto=producto,
                        color=nombre_color,
                        imagen_principal=foto_principal
                    )

                    # Si hay imágenes adicionales nuevas, las guardamos
                    if archivos_imagenes:
                        for orden_index, archivo in enumerate(imagenes_extra_a_crear):
                            ImagenProducto.objects.create(
                                producto_color=prod_color,
                                imagen=archivo,
                                orden=orden_index + 1
                            )
                    else:
                        # MODIFICADO: Si conservamos el color viejo y tenía adicionales, re-asociamos usando las rutas de texto
                        if nombre_color in colores_viejos_dict:
                            for orden_index, img_path in enumerate(colores_viejos_dict[nombre_color]['imagenes_adicionales_paths']):
                                ImagenProducto.objects.create(
                                    producto_color=prod_color,
                                    imagen=img_path, # Django asigna el archivo existente basándose en esta ruta string
                                    orden=orden_index + 1
                                )

                    # Procesar curvas de talles y stock
                    lista_talles = talles[i].split(',')
                    lista_stocks = stocks[i].split(',')

                    for t, s in zip(lista_talles, lista_stocks):
                        talle_limpio = t.strip()
                        stock_limpio = s.strip()
                        if talle_limpio:
                            VariacionProducto.objects.create(
                                producto_color=prod_color,
                                talle=talle_limpio,
                                stock=int(stock_limpio) if stock_limpio else 0
                            )
                
                return redirect('panel_inventario')
                
        except Exception as e:
            print(f"Error crítico al editar el Producto: {e}")

    return render(request, 'polls/editar_producto.html', {
        'producto': producto,
        'categorias': categorias
    })

@login_required
def panel_pedidos(request):
    """ Muestra el listado de todas las compras ordenadas por las más recientes """
    # Usamos prefetch_related si es necesario, optimizando la consulta
    pedidos = Pedido.objects.all().order_by('-fecha_creacion')
    return render(request, 'polls/pedidos.html', {'pedidos': pedidos})

@login_required
def panel_descuentos(request):
    """ Muestra la pantalla de gestión de códigos de descuento (Formulario + Tabla) """
    descuentos = Descuento.objects.all().order_by('-fecha_creacion')
    return render(request, 'polls/descuentos.html', {'descuentos': descuentos})


def _armar_datos_descuento_desde_post(request):
    """
    Helper interno: lee y normaliza los campos del formulario de descuento
    (compartido entre alta y edición) y devuelve (datos_dict, error_o_None).
    """
    def _parsear_fecha(valor_str):
        """Parsea el valor de un <input type="datetime-local"> a un datetime con timezone."""
        if not valor_str:
            return None
        dt = parse_datetime(valor_str)
        if dt is None:
            return None
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt)
        return dt

    codigo = request.POST.get('codigo', '').strip().upper()
    valor_raw = request.POST.get('valor', '').strip()
    fecha_inicio_raw = request.POST.get('fecha_inicio', '').strip()  # datetime-local
    fecha_fin_raw = request.POST.get('fecha_fin', '').strip()
    usos_maximos_raw = request.POST.get('usos_maximos', '').strip()
    activo = request.POST.get('activo') == 'on'

    fecha_inicio = _parsear_fecha(fecha_inicio_raw)
    fecha_fin = _parsear_fecha(fecha_fin_raw)

    if fecha_inicio_raw and fecha_inicio is None:
        return None, 'La fecha de inicio ingresada no es válida.'
    if fecha_fin_raw and fecha_fin is None:
        return None, 'La fecha de fin ingresada no es válida.'
    if fecha_inicio and fecha_fin and fecha_fin <= fecha_inicio:
        return None, 'La fecha de fin debe ser posterior a la fecha de inicio.'

    if not codigo:
        return None, 'El código es obligatorio.'

    try:
        valor = Decimal(valor_raw)
    except (InvalidOperation, ValueError):
        return None, 'El porcentaje ingresado no es un número válido.'

    if valor <= 0 or valor > 100:
        return None, 'El porcentaje debe ser un número entre 1 y 100.'

    usos_maximos = None
    if usos_maximos_raw:
        try:
            usos_maximos = int(usos_maximos_raw)
            if usos_maximos <= 0:
                return None, 'La cantidad de usos máximos debe ser mayor a cero.'
        except ValueError:
            return None, 'La cantidad de usos máximos no es un número válido.'

    return {
        'codigo': codigo,
        'valor': valor,
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'usos_maximos': usos_maximos,
        'activo': activo,
    }, None


@login_required
def guardar_descuento(request):
    """ Procesa el formulario para crear un nuevo código de descuento """
    if request.method == 'POST':
        datos, error = _armar_datos_descuento_desde_post(request)
        if datos and not Descuento.objects.filter(codigo__iexact=datos['codigo']).exists():
            Descuento.objects.create(**datos)
        # Si hubo error o el código ya existía, simplemente no se crea nada;
        # (podés pasar `error` al template vía messages si querés mostrar el motivo)

    return redirect('panel_descuentos')


@login_required
def editar_descuento(request, descuento_id):
    """ Procesa el formulario para editar un código de descuento existente """
    descuento = get_object_or_404(Descuento, id=descuento_id)
    if request.method == 'POST':
        datos, error = _armar_datos_descuento_desde_post(request)
        if datos:
            # Evitamos colisión de código con OTRO descuento
            if not Descuento.objects.exclude(id=descuento.id).filter(codigo__iexact=datos['codigo']).exists():
                for campo, valor in datos.items():
                    setattr(descuento, campo, valor)
                descuento.save()
    return redirect('panel_descuentos')


@login_required
def eliminar_descuento(request, descuento_id):
    if request.method == 'POST':
        descuento = get_object_or_404(Descuento, id=descuento_id)
        descuento.delete()
    return redirect('panel_descuentos')

@login_required
def detalle_pedido(request, pedido_id):
    """ Muestra el detalle completo de un pedido puntual: datos del cliente e ítems comprados """
    pedido = get_object_or_404(
        Pedido.objects.prefetch_related('items__variacion__producto_color__producto'),
        id=pedido_id
    )
    return render(request, 'polls/detalle_pedido.html', {'pedido': pedido})

@login_required
def panel_categorias(request):
    """ Muestra la pantalla de gestión de categorías (Formulario + Tabla) """
    categorias = Categoria.objects.order_by('orden_inicio', 'nombre')
    return render(request, 'polls/categorias.html', {'categorias': categorias})

@login_required
def actualizar_orden_categorias(request):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    categorias = list(Categoria.objects.all())
    try:
        posiciones = {
            categoria.id: int(request.POST[f'orden_{categoria.id}'])
            for categoria in categorias
        }
    except (KeyError, ValueError):
        messages.error(request, 'No se pudo guardar: revisá las posiciones ingresadas.')
        return redirect('panel_categorias')

    if any(posicion < 1 for posicion in posiciones.values()):
        messages.error(request, 'Las posiciones deben ser mayores que cero.')
        return redirect('panel_categorias')

    if len(set(posiciones.values())) != len(posiciones):
        messages.error(request, 'Cada categoría debe tener una posición distinta.')
        return redirect('panel_categorias')

    categoria_primera_id = request.POST.get('categoria_catalogo', '')
    if categoria_primera_id:
        categoria_primera = next(
            (
                categoria for categoria in categorias
                if str(categoria.id) == categoria_primera_id
                and categoria.slug != 'accesorios'
            ),
            None,
        )
        if categoria_primera is None:
            messages.error(request, 'La categoría elegida para el catálogo no es válida.')
            return redirect('panel_categorias')
    else:
        categoria_primera = None

    with transaction.atomic():
        for categoria in categorias:
            categoria.orden_inicio = posiciones[categoria.id]
            categoria.save(update_fields=['orden_inicio'])

        Categoria.objects.update(primera_catalogo=False)
        if categoria_primera:
            Categoria.objects.filter(id=categoria_primera.id).update(
                primera_catalogo=True
            )

    messages.success(request, 'Se guardaron las preferencias de categorías.')
    return redirect('panel_categorias')

@login_required
def guardar_categoria(request):
    """ Procesa el formulario para crear una nueva categoría """
    if request.method == 'POST':
        nombre_cat = request.POST.get('nombre', '').strip()
        imagen_cat = request.FILES.get('imagen')
        if nombre_cat:
            # Creamos el slug automáticamente a partir del nombre
            slug_cat = django_slugify(nombre_cat)
            
            # Control anti-duplicados por seguridad
            if not Categoria.objects.filter(slug=slug_cat).exists():
                Categoria.objects.create(
                    nombre=nombre_cat,
                    slug=slug_cat,
                    imagen=imagen_cat,
                )
                
    return redirect('panel_categorias')

@login_required
def editar_categoria(request, categoria_id):
    """ Procesa el formulario para editar el nombre (y slug) de una categoría existente """
    categoria = get_object_or_404(Categoria, id=categoria_id)
    if request.method == 'POST':
        nombre_cat = request.POST.get('nombre', '').strip()
        if nombre_cat:
            slug_cat = django_slugify(nombre_cat)
            # Evitamos colisión de slug con OTRA categoría (excluyendo la actual, que obviamente ya tiene su propio slug)
            if not Categoria.objects.exclude(id=categoria.id).filter(slug=slug_cat).exists():
                categoria.nombre = nombre_cat
                categoria.slug = slug_cat
                if 'imagen' in request.FILES:
                    categoria.imagen = request.FILES['imagen']
                categoria.save()
    return redirect('panel_categorias')

@login_required
def eliminar_categoria(request, categoria_id):
    if request.method == 'POST':
        categoria = get_object_or_404(Categoria, id=categoria_id)
        categoria.delete()
    return redirect('panel_categorias')

@login_required
def eliminar_producto(request, producto_id):
    print("cargo", producto_id)
    if request.method == 'GET':
        print('paso?')
        producto = get_object_or_404(Producto, id=producto_id)
        producto.delete()
    return redirect('panel_inventario')
@login_required
def actualizar_estado_pedido(request, pedido_id):
    if request.method == 'POST':
        pedido = get_object_or_404(Pedido, id=pedido_id)
        nuevo_estado = request.POST.get('nuevo_estado')
        estado_anterior = pedido.estado

        # Lista de estados válidos en tu modelo (ajustalos si difieren)
        # Asumo que manejas 'pendiente', 'pagado' y 'cancelado'
        if nuevo_estado in ['pendiente', 'pagado', 'cancelado']:
            try:
                with transaction.atomic():
                    # CASO 1: El pedido SE CANCELA ahora, pero antes NO estaba cancelado -> DEVOLVER STOCK
                    if nuevo_estado == 'cancelado' and estado_anterior != 'cancelado':
                        for item in pedido.items.all():
                            if item.variacion:  # Verificamos que la variación todavía exista en la DB
                                item.variacion.stock += item.cantidad
                                item.variacion.save()

                    # CASO 2: El pedido estaba cancelado y lo vuelven a activar -> RE-DESCONTAR STOCK
                    elif estado_anterior == 'cancelado' and nuevo_estado != 'cancelado':
                        # Primero validamos si hay stock suficiente para todos los ítems antes de guardar nada
                        for item in pedido.items.all():
                            if item.variacion and item.variacion.stock < item.cantidad:
                                raise ValueError(f"No hay stock suficiente en la variante {item.variacion} para reactivar el pedido.")
                        
                        # Si hay stock para todo, procedemos a descontar
                        for item in pedido.items.all():
                            if item.variacion:
                                item.variacion.stock -= item.cantidad
                                item.variacion.save()

                    # Guardamos el nuevo estado en el pedido
                    pedido.estado = nuevo_estado
                    pedido.save()
                    
            except ValueError as e:
                print(f"Error de stock: {e}")
                
    return redirect('detalle_pedido', pedido_id=pedido_id)