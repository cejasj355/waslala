from django.shortcuts import redirect, render, get_object_or_404
from .models import *
from .carrito import Carrito
from django.http import JsonResponse
import mercadopago
from django.conf import settings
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
    # Traemos el carrito de la sesión
    carrito_sesion = request.session.get('carrito', {})
    
    # Calculamos el total dinámico real sumando los totales de cada ítem
    total = sum(float(item['total']) for item in carrito_sesion.values())

    if request.method == 'POST':
        # Capturamos y limpiamos los valores para asegurar que no sean None
        nombre = request.POST.get('nombre', '').strip()
        apellido = request.POST.get('apellido', '').strip()
        whatsapp = request.POST.get('whatsapp', '').strip()
        direccion = request.POST.get('direccion', '').strip()
        metodo_pago = request.POST.get('paymentMethod')

        # Si eligen efectivo o transferencia manual
        if metodo_pago == 'efectivo' or metodo_pago == 'transferencia':
            return redirect('orden_creada_manual')

        # --- SI ELIGEN MERCADO PAGO / TARJETAS ---
        elif metodo_pago == 'mercadopago':
            sdk = mercadopago.SDK("APP_USR-4754667850619623-052822-2c4347c07dabc450fd876754ea2662e0-3434911252")

            # Limpieza estricta del número de WhatsApp (Mercado Pago solo quiere dígitos)
            whatsapp_limpio = "".join(filter(str.isdigit, whatsapp))
            if not whatsapp_limpio:
                whatsapp_limpio = "11111111" # Valor por defecto si mandan texto puro

            # Construimos la preferencia SIN la propiedad auto_return para entorno Localhost
            preference_data = {
                "items": [
                    {
                        "title": "Pedido en Waslala Shop",
                        "quantity": 1,
                        "currency_id": "ARS",
                        "unit_price": float(total) if total > 0 else 100.0
                    }
                ],
                "payer": {
                    "name": nombre if nombre else "Cliente",
                    "surname": apellido if apellido else "Waslala",
                    "phone": {
                        "number": whatsapp_limpio
                    },
                    "address": {
                        "street_name": direccion if direccion else "Direccion no especificada"
                    }
                },
                "back_urls": {
                    "success": "http://127.0.0.1:8000/",  # Puedes cambiarlo a tus vistas de éxito definitivas
                    "failure": "http://127.0.0.1:8000/",
                    "pending": "http://127.0.0.1:8000/"
                }
                # Se removió "auto_return": "approved" para evitar el error 400 en pruebas locales
            }

            # Enviar la solicitud a la API de Mercado Pago
            preference_response = sdk.preference().create(preference_data)
            preference = preference_response.get("response")

            # Si la respuesta es inválida o nula, evitamos que rompa el servidor
            if preference is None:
                print("--- ERROR: La API de Mercado Pago no devolvió una respuesta válida ---")
                print("Código de estado HTTP:", preference_response.get("status"))
                return render(request, 'polls/checkout.html', {
                    'carrito': carrito_sesion, 
                    'total': total,
                    'error': 'Error de comunicación con la pasarela de pagos.'
                })

            # Leemos el init_point con .get() de forma totalmente segura
            init_point = preference.get("init_point") 

            if init_point:
                # Si todo está bien, redirige al checkout de Mercado Pago
                return redirect(init_point)
            else:
                # Si falla por cualquier otra cosa, lo imprime en terminal
                print("\n❌ --- DETALLE DEL RECHAZO DE MERCADO PAGO ---")
                print("Respuesta completa de la API:", preference)
                print("---------------------------------------------\n")
                
                return render(request, 'polls/checkout.html', {
                    'carrito': carrito_sesion, 
                    'total': total,
                    'error': 'Mercado Pago rechazó los datos del formulario. Revisa los campos ingresados.'
                })

    return render(request, 'polls/checkout.html', {'carrito': carrito_sesion, 'total': total})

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
