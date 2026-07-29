from .models import VariacionProducto

class Carrito:
    def __init__(self, request):
        self.request = request
        self.session = request.session
        carrito = self.session.get('carrito')
        if not carrito:
            carrito = self.session['carrito'] = {}
        self.carrito = carrito

    def add(self, variacion, cantidad=1):
        id_var = str(variacion.id)
        
        # Extraemos los datos correctos desde las relaciones del modelo
        producto_base = variacion.producto_color.producto
        color_seleccionado = variacion.producto_color.color
        imagen_url = variacion.producto_color.imagen_principal.url

        # Usamos precio_final: si el producto tiene un descuento activo, este
        # devuelve precio_descuento; si no, devuelve el precio normal.
        precio_a_cobrar = producto_base.precio_final

        if id_var not in self.carrito.keys():
            self.carrito[id_var] = {
                "id": variacion.id,
                "nombre": producto_base.nombre, # <- Corregido
                "precio": str(precio_a_cobrar), # <- Corregido (respeta el descuento)
                "color": color_seleccionado, # <- Corregido
                "talle": variacion.talle,
                "imagen": imagen_url, # <- Corregido
                "cantidad": cantidad,
                "total": str(precio_a_cobrar * cantidad)
            }
        else:
            self.carrito[id_var]["cantidad"] += cantidad
            precio = float(self.carrito[id_var]["precio"])
            nueva_cantidad = self.carrito[id_var]["cantidad"]
            self.carrito[id_var]["total"] = str(precio * nueva_cantidad)
            
        self.save()
        
    def delete(self, variacion):
        id_var = str(variacion.id)
        if id_var in self.carrito:
            del self.carrito[id_var]
            self.save()

    def update_carrito(self, variacion, nueva_cantidad):
        id_var = str(variacion.id)
        if id_var in self.carrito:
            if nueva_cantidad <= 0:
                del self.carrito[id_var]
            else:
                self.carrito[id_var]["cantidad"] = nueva_cantidad
                precio_unitario = float(self.carrito[id_var]["precio"])
                self.carrito[id_var]["total"] = str(precio_unitario * nueva_cantidad)
            self.save()
    def limpiar(self):
        """Vacía completamente el carrito (se usa luego de confirmar un pedido)."""
        self.session["carrito"] = {}
        self.carrito = self.session["carrito"]
        self.save()


    def save(self):
        self.session["carrito"] = self.carrito
        self.session.modified = True