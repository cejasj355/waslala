from django.shortcuts import redirect, render, get_object_or_404
from .models import *
from .carrito import Carrito
from django.http import JsonResponse
# Create your views here.

from django.http import HttpResponse

def index(request):
    return render(request, 'polls/index.html')

def catalogo(request):
    productos = Producto.objects.all()

    return render(request, 'polls/catalogo.html', {'productos': productos})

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
    return render(request, 'polls/checkout.html')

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
