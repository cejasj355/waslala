from django.db import models
from django.utils import timezone
from decimal import Decimal
import os
import uuid


# Create your models here.
class Categoria(models.Model):
    nombre = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100, unique=True)
    imagen = models.ImageField(upload_to='categorias/', null=True, blank=True)
    orden_inicio = models.PositiveIntegerField(default=0)
    primera_catalogo = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = 'Categorias'

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if self._state.adding and self.orden_inicio == 0:
            ultimo_orden = Categoria.objects.aggregate(
                ultimo=models.Max('orden_inicio')
            )['ultimo'] or 0
            self.orden_inicio = ultimo_orden + 1
        super().save(*args, **kwargs)
    
class Descuento(models.Model):
    codigo = models.CharField(max_length=100, unique=True)
    valor = models.DecimalField(
        max_digits=5, decimal_places=0,
        help_text="Porcentaje de descuento, de 1 a 100."
    )

    # Vigencia por fecha (ambas opcionales: si se dejan vacías, no hay límite en ese sentido)
    fecha_inicio = models.DateTimeField(null=True, blank=True, help_text="Vacío = ya está vigente")
    fecha_fin = models.DateTimeField(null=True, blank=True, help_text="Vacío = no vence")

    # Vigencia por cantidad de usos (opcional: vacío = ilimitado)
    usos_maximos = models.PositiveIntegerField(null=True, blank=True, help_text="Vacío = usos ilimitados")
    usos_actuales = models.PositiveIntegerField(default=0)

    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Código de Descuento"
        verbose_name_plural = "Códigos de Descuento"
        ordering = ['-fecha_creacion']

    def __str__(self):
        return self.codigo

    def es_valido(self):
        """
        Chequea vigencia por estado, fecha y usos.
        Devuelve una tupla (bool, mensaje_error).
        """
        if not self.activo:
            return False, "Este código no está activo."

        ahora = timezone.now()
        if self.fecha_inicio and ahora < self.fecha_inicio:
            return False, "Este código todavía no está vigente."
        if self.fecha_fin and ahora > self.fecha_fin:
            return False, "Este código ya venció."

        if self.usos_maximos is not None and self.usos_actuales >= self.usos_maximos:
            return False, "Este código alcanzó su límite de usos."

        return True, ""

    @property
    def vigente(self):
        """Versión booleana simple de es_valido(), pensada para usar directo en templates."""
        valido, _ = self.es_valido()
        return valido

    def calcular_descuento(self, subtotal):
        
        subtotal = Decimal(str(subtotal))
        descuento = (subtotal * self.valor / Decimal('100')).quantize(Decimal('1'))

        if descuento > subtotal:
            descuento = subtotal
        if descuento < 0:
            descuento = Decimal('0')
        return descuento


class Producto(models.Model):
    categoria = models.ForeignKey('Categoria', on_delete=models.CASCADE, related_name='productos')
    nombre = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True)
    descripcion = models.TextField(blank=True, null=True)
    precio = models.DecimalField(max_digits=10, decimal_places=0)

    # NUEVOS CAMPOS PARA DESCUENTO
    precio_descuento = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True,
        help_text="Precio de oferta. Dejar vacío si no tiene descuento."
    )
    descuento_activo = models.BooleanField(
        default=True,
        help_text="Permite activar o pausar la oferta sin borrar el precio."
    )

    def __str__(self):
        return self.nombre

    @property
    def tiene_descuento(self):
        """Devuelve True si hay un precio con descuento menor al precio original."""
        return (
            self.descuento_activo and 
            self.precio_descuento is not None and 
            self.precio_descuento < self.precio and 
            self.precio_descuento > 0
        )

    @property
    def precio_final(self):
        """Devuelve el precio a cobrar en el carrito y catálogo."""
        if self.tiene_descuento:
            return self.precio_descuento
        return self.precio

    @property
    def porcentaje_descuento(self):
        """Calcula el % redondeado de ahorro."""
        if self.tiene_descuento and self.precio > 0:
            porcentaje = ((self.precio - self.precio_descuento) / self.precio) * 100
            return round(porcentaje)
        return 0
    

class ProductoColor(models.Model):
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name='colores')
    color = models.CharField(max_length=50)
    imagen_principal = models.ImageField(upload_to='productos/galeria/%Y/%m/%d')

    class Meta:
        verbose_name = "Color de Producto"
        verbose_name_plural = "Colores de Productos"  # <- Corregido aquí

    def __str__(self):
        return f"{self.producto.nombre} - {self.color}"
    

def wrapper_upload_to(instance, filename):
    # Separamos el nombre original de la extensión (ej: 'jpg', 'png')
    ext = filename.split('.')[-1]
    
    # Generamos un identificador único único (UUID)
    nuevo_nombre = f"{uuid.uuid4()}.{ext}"
    
    # Retornamos la ruta estructurada por año y mes actual, pero con el nuevo nombre
    # Esto dinámicamente se convertirá en: 'productos/galeria/2026/06/abc123de-f456...'
    return os.path.join('productos/galeria/%Y/%m', nuevo_nombre)


class ImagenProducto(models.Model):
    producto_color = models.ForeignKey(
        'ProductoColor', # Asegurate de que el nombre del modelo coincida
        on_delete=models.CASCADE, 
        related_name='imagenes_adicionales'
    )
    
    # Pasamos la función como referencia (sin paréntesis) a upload_to
    imagen = models.ImageField(upload_to=wrapper_upload_to)
    
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Imagen adicional"
        verbose_name_plural = "Imágenes adicionales"
        ordering = ['orden']

    def __str__(self):
        return f"Imagen de {self.producto_color}"

class VariacionProducto(models.Model):
    producto_color = models.ForeignKey(ProductoColor, on_delete=models.CASCADE, related_name='variaciones')
    talle = models.CharField(max_length=50, blank=True, null=True)
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Variación de Producto"
        verbose_name_plural = "Variaciones de Productos"

    def __str__(self):
        # Corregido: accedemos de manera segura a través de producto_color
        return f'{self.producto_color.producto.nombre} - {self.producto_color.color} - Talle: {self.talle}'

class Pedido(models.Model):
    ESTADOS = (
        ('pendiente', 'Pendiente de Pago'),
        ('pagado', 'Pagado / En Gestión'),
        ('cancelado', 'Cancelado')
    )
    METODOS = (
        ('getnet', 'Getnet'),
        ('mercadopago', 'Mercado Pago'),
        ('efectivo', 'Efectivo / Transferencia'),
    )

    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    email = models.EmailField()
    whatsapp = models.CharField(max_length=50)
    direccion = models.CharField(max_length=250)
    
    metodo_pago = models.CharField(max_length=20, choices=METODOS)
    estado = models.CharField(max_length=20, choices=ESTADOS, default='pendiente')
    total = models.DecimalField(max_digits=10, decimal_places=0)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    # Descuento aplicado (si corresponde). Se guarda el código usado y el monto
    # ya descontado, para que quede el registro histórico aunque el código
    # después se edite, desactive o venza.
    codigo_descuento = models.ForeignKey(
        'Descuento', on_delete=models.SET_NULL, null=True, blank=True, related_name='pedidos'
    )
    descuento_aplicado = models.DecimalField(max_digits=10, decimal_places=0, default=0)

    class Meta:
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f"Pedido #{self.id} - {self.nombre} {self.apellido}"


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='items')
    variacion = models.ForeignKey(VariacionProducto, on_delete=models.SET_NULL, null=True, blank=True, related_name='items_vendidos')
    cantidad = models.PositiveIntegerField(default=1)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=0)

    def __str__(self):
        # Validamos que la variación y toda su cadena existan antes de pedir el nombre
        if self.variacion and self.variacion.producto_color and self.variacion.producto_color.producto:
            return f"{self.cantidad}x {self.variacion.producto_color.producto.nombre}"
        
        # Texto alternativo por si el producto fue eliminado del sistema
        return f"{self.cantidad}x [Producto Eliminado del Catálogo]"