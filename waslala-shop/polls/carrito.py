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

        if id_var not in self.carrito.keys():
            self.carrito[id_var] = {
                "id": variacion.id,
                "nombre": producto_base.nombre, # <- Corregido
                "precio": str(producto_base.precio), # <- Corregido
                "color": color_seleccionado, # <- Corregido
                "talle": variacion.talle,
                "imagen": imagen_url, # <- Corregido
                "cantidad": cantidad,
                "total": str(producto_base.precio * cantidad)
            }
        else:
            self.carrito[id_var]["cantidad"] += cantidad
            precio = float(self.carrito[id_var]["precio"])
            nueva_cantidad = self.carrito[id_var]["cantidad"]
            self.carrito[id_var]["total"] = str(precio * nueva_cantidad)
            
        self.save()

    def save(self):
        self.session["carrito"] = self.carrito
        self.session.modified = True
