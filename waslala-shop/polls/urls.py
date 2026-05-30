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
    path('agregar/<int:variacion_id>/', views.agregar_ajax, name='agregar_ajax'),
    path('webhook-mp/', views.webhook_mercadopago, name='webhook_mercadopago')
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)