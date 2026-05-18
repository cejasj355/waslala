from django.shortcuts import render, get_object_or_404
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
    return render(request, 'polls/carrito.html')

def checkout(request):
    return render(request, 'polls/checkout.html')

def agregar_ajax(request, variacion_id):
    carrito = Carrito(request)
    # Buscamos la variación exacta elegida (Combinación de Color + Talle)
    variacion = get_object_or_404(VariacionProducto, id=variacion_id)
    
    # Verificamos si hay stock disponible antes de añadir
    if variacion.stock > 0:
        carrito.add(variacion=variacion)
        return JsonResponse({
            'cart_count': len(carrito.carrito),
            'message': f'{variacion.producto_color.producto.nombre} ({variacion.producto_color.color} - Talle {variacion.talle}) agregado correctamente.'
        })
    else:
        return JsonResponse({
            'error': 'Lo sentimos, esta variación se encuentra sin stock momentáneamente.'
        }, status=400)

