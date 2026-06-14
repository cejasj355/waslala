from django.urls import path
from . import views
from django.conf import settings # Importante
from django.conf.urls.static import static # Importante
urlpatterns = [
    path("", views.index, name="index"),
    path('catalogo/', views.catalogo, name='catalogo'),
    path('accesorios/', views.accesorios, name='accesorios'),
    path('producto/<slug:slug>/', views.producto, name='producto'),
    path('login/', views.login, name='login'),
    path('carrito/', views.carrito, name='carrito'),
    path('checkout/', views.checkout, name='checkout'),
    path('agregar/<int:variacion_id>/', views.agregar_ajax, name='agregar_ajax'),
    path('eliminar/<int:variacion_id>/', views.eliminar_del_carrito, name='eliminar_del_carrito'),
    # 1. RUTAS AJAX (Ponelas juntas para evitar conflictos de parámetros)
    path('carrito/actualizar/<int:variacion_id>/', views.actualizar_carrito_ajax, name='actualizar_carrito_ajax'),
    path('webhook-mp/', views.webhook_mercadopago, name='webhook_mercadopago'),
    path('sistema/inventario/', views.panel_inventario, name='panel_inventario'),
    path('sistema/inventario/update/<int:variacion_id>/', views.cambiar_stock_ajax, name='cambiar_stock_ajax'),
    path('sistema/inventario/nuevo/', views.crear_producto_unificado, name='crear_producto_unificado'),
    # RUTAS PARA PEDIDOS
    path('sistema/pedidos/', views.panel_pedidos, name='panel_pedidos'),
    
    # RUTAS PARA CATEGORÍAS
    path('sistema/categorias/', views.panel_categorias, name='panel_categorias'),
    path('sistema/categorias/guardar/', views.guardar_categoria, name='guardar_categoria'),
    path('sistema/categorias/eliminar/<int:categoria_id>/', views.eliminar_categoria, name='eliminar_categoria'),
    path('sistema/inventario/eliminar_producto/<int:producto_id>', views.eliminar_producto, name='eliminar_producto'),

    path('pedido-cancelado/', views.pedido_failure, name='pedido_failure'),
    path('pedido-pendiente/', views.pedido_pending, name='pedido_pending'),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)