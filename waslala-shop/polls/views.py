from django.shortcuts import redirect, render, get_object_or_404
from .models import *
from .carrito import Carrito
from django.http import JsonResponse
import mercadopago
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
import json
from .utils import enviar_notificaciones_pedido
# Create your views here.

from django.http import HttpResponse

def index(request):
    return render(request, 'polls/index.html')

def catalogo(request):
    productos = Producto.objects.all()

    return render(request, 'polls/catalogo.html', {'productos': productos})

def accesorios(request):
    accesorios = get_object_or_404(Categoria, slug='accesorios')
    producto_filtrado = accesorios.productos.all()
    return render(request, 'polls/accesorios.html', {'productos': producto_filtrado})


def producto(request, slug):
    # Obtengo los datos del producto seleccionado, por el slug
    producto = get_object_or_404(
        Producto.objects.prefetch_related('colores__variaciones', 'colores__imagenes_adicionales'), 
        slug=slug
    )

    return render(request, 'polls/producto.html', {
        'producto': producto,
    })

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

def checkout(request):
    carrito_sesion = request.session.get('carrito', {})
    if not carrito_sesion:
        return redirect('carrito')
        
    total = sum(float(item['total']) for item in carrito_sesion.values())

    if request.method == 'POST':
        nombre = request.POST.get('nombre', '').strip()
        apellido = request.POST.get('apellido', '').strip()
        email = request.POST.get('email', '').strip()
        whatsapp = request.POST.get('whatsapp', '').strip()
        direccion = request.POST.get('direccion', '').strip()
        metodo_pago = request.POST.get('paymentMethod')

        # 1. CREAMOS EL PEDIDO EN BASE DE DATOS (Estado Inicial: Pendiente)
        nuevo_pedido = Pedido.objects.create(
            nombre=nombre,
            apellido=apellido,
            email=email,
            whatsapp=whatsapp,
            direccion=direccion,
            metodo_pago=metodo_pago,
            total=total,
            estado='pendiente'
        )

        # 2. VOLCAMOS LOS ITEMS DEL CARRITO DE LA SESIÓN A LA BASE DE DATOS
        for item_id, item_data in carrito_sesion.items():
            variacion = get_object_or_404(VariacionProducto, id=int(item_id))
            ItemPedido.objects.create(
                pedido=nuevo_pedido,
                variacion=variacion,
                cantidad=item_data['cantidad'],
                precio_unitario=float(item_data['precio'])
            )

        # === CASO A: EFECTIVO / TRANSFERENCIA MANUAL ===
        if metodo_pago == 'efectivo':
            # Al ser manual, ya le notificamos directamente al admin la orden pendiente
            enviar_notificaciones_pedido(nuevo_pedido)
            
            # Vaciamos el carrito de compras
            request.session['carrito'] = {}
            request.session.modified = True
            
            return render(request, 'polls/index.html', {'alerta_pedido': True, 'pedido': nuevo_pedido})

        # === CASO B: MERCADO PAGO ===
        elif metodo_pago == 'mercadopago':
            sdk = mercadopago.SDK("")

            whatsapp_limpio = "".join(filter(str.isdigit, whatsapp))
            if not whatsapp_limpio:
                whatsapp_limpio = "11111111"

            # Configuramos la preferencia enviando nuestro ID como external_reference
            preference_data = {
                "items": [
                    {
                        "title": f"Pedido #{nuevo_pedido.id} en Waslala Shop",
                        "quantity": 1,
                        "currency_id": "ARS",
                        "unit_price": float(total)
                    }
                ],
                "payer": {
                    "name": nombre,
                    "surname": apellido,
                    "email": email,
                    "phone": {"number": whatsapp_limpio},
                    "address": {"street_name": direccion}
                },
                # Vinculamos Mercado Pago con el ID de nuestra base de datos
                "external_reference": str(nuevo_pedido.id),
                # URL pública de tu servidor (en producción) donde llegará el aviso IPN
                "notification_url": "https://tu-dominio-produccion.com/webhook-mp/", 
                "back_urls": {
                    "success": "http://127.0.0.1:8000/",  
                    "failure": "http://127.0.0.1:8000/",
                    "pending": "http://127.0.0.1:8000/"
                },
                "auto_return": "approved"
            }

            preference_response = sdk.preference().create(preference_data)
            preference = preference_response.get("response")

            if preference is None:
                return render(request, 'polls/checkout.html', {
                    'carrito': carrito_sesion, 'total': total, 'error': 'Error al conectar con Mercado Pago.'
                })

            init_point = preference.get("init_point") 
            if init_point:
                # Vaciamos el carrito antes de redirigir al portal de pagos
                request.session['carrito'] = {}
                request.session.modified = True
                return redirect(init_point)
            
    return render(request, 'polls/checkout.html', {'carrito': carrito_sesion, 'total': total})

@csrf_exempt
def webhook_mercadopago(request):
    if request.method == 'POST':
        sdk = mercadopago.SDK("")
        
        try:
            data = json.loads(request.body)
        except Exception:
            return HttpResponse(status=400)
            
        # Comprobamos que la notificación recibida sea sobre un pago ('payment')
        if data.get("type") == "payment":
            id_pago = data["data"]["id"]
            
            # Consultamos de forma segura el estado real de la transacción a la API de Mercado Pago
            resultado_pago = sdk.payment().get(id_pago)
            info_pago = resultado_pago.get("response")
            
            if info_pago and info_pago.get("status") == "approved":
                # Rescatamos el ID de nuestro pedido guardado en la referencia externa
                pedido_id = info_pago.get("external_reference")
                
                try:
                    pedido = Pedido.objects.get(id=pedido_id)
                    
                    # Si el pedido no fue marcado como pagado todavía (evita duplicar acciones)
                    if pedido.estado != 'pagado':
                        pedido.estado = 'pagado'
                        pedido.save()
                        
                        # Descontamos stock real de cada variación comprada en la tienda
                        for item in pedido.items.all():
                            variacion = item.variacion
                            if variacion.stock >= item.cantidad:
                                variacion.stock -= item.cantidad
                                variacion.save()
                        
                        # DISPARAMOS EL COMBO DE ALERTAS AUTOMÁTICAS (Mail + Celular)
                        enviar_notificaciones_pedido(pedido)
                        
                except Pedido.DoesNotExist:
                    return HttpResponse(status=404)
                    
        return HttpResponse(status=200) # Le respondemos 200 a MP para indicarle que recibimos el aviso
    return HttpResponse(status=400)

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
    variacion = get_object_or_404(VariacionProducto, id=variacion_id)
    carrito.delete(variacion)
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
