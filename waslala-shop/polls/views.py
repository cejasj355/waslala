from django.shortcuts import redirect, render, get_object_or_404
from .models import *
from .carrito import Carrito
from django.http import JsonResponse
import mercadopago
from django.conf import settings
import random
from django.utils.text import slugify as django_slugify
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
import json
from django.utils.text import slugify as django_slugify
from django.db import transaction
from .utils import enviar_notificaciones_pedido
from decimal import InvalidOperation, Decimal
# Create your views here.

from django.http import HttpResponse

def index(request):
    return render(request, 'polls/index.html')

# polls/views.py

def catalogo(request):
    """
    Vista del catálogo principal con filtros dinámicos de Categorías,
    Talles (trayendo solo los existentes en la BD con stock) y Precios.
    """
    productos = Producto.objects.all()

    # 1. Capturamos los filtros de la URL
    cat_urls = request.GET.getlist('categoria')
    talles_urls = request.GET.getlist('talle')
    precio_max = request.GET.get('precio_max', '').strip()

    # 2. Excluimos accesorios (como hacías originalmente) y filtramos por categorías
    productos = productos.exclude(categoria__slug='accesorios')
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
    categorias_filtro = Categoria.objects.exclude(slug="accesorios").order_by('nombre')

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
def pedido_exito(request):
    """ 
    Vista de retorno de Mercado Pago cuando el pago fue exitoso.
    Mercado Pago nos devuelve variables por GET, entre ellas 'external_reference' si la configuraste,
    o podemos pasarle el ID del pedido nosotros en las back_urls de la vista checkout.
    """
    # 1. Limpiamos el carrito de la sesión ya que la compra se completó
    if 'carrito' in request.session:
        del request.session['carrito']
        request.session.modified = True

    # 2. Intentamos recuperar el pedido para mostrárselo al cliente en la plantilla
    # Como Mercado Pago te envía de vuelta, lo ideal es que en la vista checkout (en las back_urls) 
    # le pases el ID del pedido como parámetro, por ejemplo: /pedido-exito/?pedido_id=123
    pedido_id = request.GET.get('pedido_id')
    pedido = None
    
    if pedido_id:
        pedido = get_object_or_404(Pedido, id=pedido_id)
        # Opcional: Podés actualizar el estado del pedido acá si no usás Webhook para el cambio inmediato
        if pedido.estado == 'pendiente':
            pedido.estado = 'pagado'
            pedido.save()

    return render(request, 'polls/pedido_exito.html', {'pedido': pedido})


def pedido_failure(request):
    """ Vista de retorno cuando el pago falló o se canceló """
    # En caso de falla NO borramos el carrito, así el cliente puede intentar pagar de nuevo
    return render(request, 'polls/pedido_error.html')


def pedido_pending(request):
    """ Vista de retorno cuando el pago quedó pendiente (Rapipago/Pago Fácil) """
    # Si quedó pendiente de acreditación, sí le limpiamos el carrito
    if 'carrito' in request.session:
        del request.session['carrito']
        request.session.modified = True
        
    return render(request, 'polls/pedido_pendiente.html')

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
            
            return render(request, 'polls/pedido_exito.html', {'alerta_pedido': True, 'pedido': nuevo_pedido})

        # === CASO B: MERCADO PAGO ===
        elif metodo_pago == 'mercadopago':
            sdk = mercadopago.SDK(settings.MERCADO_PAGO_ACCESS_TOKEN)

            whatsapp_limpio = "".join(filter(str.isdigit, whatsapp))
            if not whatsapp_limpio:
                whatsapp_limpio = "11111111"

            # Configuramos la preferencia enviando nuestro ID como external_reference
            preference_data = {
                "items": [
                    {
                        "title": f"Pedido #{nuevo_pedido.id} en Waslala Shoes",
                        "quantity": 1,
                        "currency_id": "ARS",
                        "unit_price": int(total)
                    }
                ],
                # "payer": {
                #     "name": nombre,
                #     "surname": apellido,
                #     "email": email,
                #     "phone": {"number": whatsapp_limpio},
                #     "address": {"street_name": direccion}
                # },
                # Vinculamos Mercado Pago con el ID de nuestra base de datos
                "external_reference": str(nuevo_pedido.id),
                # URL pública de tu servidor (en producción) donde llegará el aviso IPN
                "notification_url": "https://paocejas.pythonanywhere.com/webhook-mp/", 
                "back_urls": {
                    "success": "https://paocejas.pythonanywhere.com/pedido-exito/?pedido_id={pedido.id}", # Asumiendo que tu ruta de éxito se llama así o apunta a la confirmación
                    "failure": "https://paocejas.pythonanywhere.com/pedido-cancelado/",
                    "pending": "https://paocejas.pythonanywhere.com/pedido-pendiente/?pedido_id={pedido.id}"
                },
                "auto_return": "approved"
            }

            preference_response = sdk.preference().create(preference_data)
            preference = preference_response.get("response")
            print(preference_response)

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
        sdk = mercadopago.SDK(settings.MERCADO_PAGO_ACCESS_TOKEN)
        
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
                        foto_principal = archivos_imagenes.pop(0) 
                        
                    prod_color = ProductoColor.objects.create(
                        producto=producto,
                        color=nombre_color,
                        imagen_principal=foto_principal  # <-- Asignada de forma segura
                    )

                    # --- PROCESAR LAS IMÁGENES ADICIONALES RESTANTES ---
                    for orden_index, archivo in enumerate(archivos_imagenes):
                        ImagenProducto.objects.create(
                            producto_color=prod_color,
                            imagen=archivo,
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
def panel_pedidos(request):
    """ Muestra el listado de todas las compras ordenadas por las más recientes """
    # Usamos prefetch_related si es necesario, optimizando la consulta
    pedidos = Pedido.objects.all().order_by('-fecha_creacion')
    return render(request, 'polls/pedidos.html', {'pedidos': pedidos})

@login_required
def panel_categorias(request):
    """ Muestra la pantalla de gestión de categorías (Formulario + Tabla) """
    categorias = Categoria.objects.all().order_by('nombre')
    return render(request, 'polls/categorias.html', {'categorias': categorias})

@login_required
def guardar_categoria(request):
    """ Procesa el formulario para crear una nueva categoría """
    if request.method == 'POST':
        nombre_cat = request.POST.get('nombre', '').strip()
        if nombre_cat:
            # Creamos el slug automáticamente a partir del nombre
            slug_cat = django_slugify(nombre_cat)
            
            # Control anti-duplicados por seguridad
            if not Categoria.objects.filter(slug=slug_cat).exists():
                Categoria.objects.create(nombre=nombre_cat, slug=slug_cat)
                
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