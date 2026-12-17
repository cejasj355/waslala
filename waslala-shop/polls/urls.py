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
    path('checkout/aplicar-codigo/', views.aplicar_codigo_descuento_ajax, name='aplicar_codigo_descuento_ajax'),
    path('agregar/<int:variacion_id>/', views.agregar_ajax, name='agregar_ajax'),
    path('eliminar/<int:variacion_id>/', views.eliminar_del_carrito, name='eliminar_del_carrito'),
    path('carrito/actualizar/<int:variacion_id>/', views.actualizar_carrito_ajax, name='actualizar_carrito_ajax'),
    path('webhook-mp/', views.webhook_mercadopago, name='webhook_mercadopago'),
    path('webhook-getnet/', views.webhook_getnet, name='webhook_getnet'),
    path('sistema/inventario/', views.panel_inventario, name='panel_inventario'),
    path('sistema/inventario/update/<int:variacion_id>/', views.cambiar_stock_ajax, name='cambiar_stock_ajax'),
    path('sistema/inventario/nuevo/', views.crear_producto_unificado, name='crear_producto_unificado'),
    path('sistema/pedidos/', views.panel_pedidos, name='panel_pedidos'),
    path('sistema/pedidos/<int:pedido_id>/', views.detalle_pedido, name='detalle_pedido'),
    path('sistema/categorias/', views.panel_categorias, name='panel_categorias'),
    path('sistema/categorias/guardar/', views.guardar_categoria, name='guardar_categoria'),
    path('sistema/categorias/orden/', views.actualizar_orden_categorias, name='actualizar_orden_categorias'),
    path('sistema/categorias/editar/<int:categoria_id>/', views.editar_categoria, name='editar_categoria'),
    path('sistema/categorias/eliminar/<int:categoria_id>/', views.eliminar_categoria, name='eliminar_categoria'),
    path('sistema/inventario/eliminar_producto/<int:producto_id>/', views.eliminar_producto, name='eliminar_producto'),
    path('sistema/inventario/editar_producto/<int:producto_id>/', views.editar_producto_unificado, name='editar_producto'),
    path('sistema/descuentos/', views.panel_descuentos, name='panel_descuentos'),
    path('sistema/descuentos/guardar/', views.guardar_descuento, name='guardar_descuento'),
    path('sistema/descuentos/editar/<int:descuento_id>/', views.editar_descuento, name='editar_descuento'),
    path('sistema/descuentos/eliminar/<int:descuento_id>/', views.eliminar_descuento, name='eliminar_descuento'),
    path('pedido-exito/', views.pedido_exito_mp, name='pedido_exito_mp'),
    path('pedido-cancelado/', views.pedido_error_mp, name='pedido_error_mp'),
    path('pedido-pendiente/', views.pedido_pendiente_mp, name='pedido_pendiente_mp'),
    path('pedido-exito-getnet/', views.pedido_exito_getnet, name='pedido_exito_getnet'),
    path('pedido-cancelado-getnet/', views.pedido_cancelado_getnet, name='pedido_cancelado_getnet'),
    path('sistema/inventario/editar/<int:producto_id>/', views.editar_producto_unificado, name='editar_producto_unificado'),
    path('sistema/pedidos/<int:pedido_id>/actualizar-estado/', views.actualizar_estado_pedido, name='actualizar_estado_pedido'),
    path('nosotros/', views.nosotros, name='nosotros')
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)