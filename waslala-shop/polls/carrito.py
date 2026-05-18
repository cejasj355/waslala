class Carrito:
    def __init__(self, request):
        self.request = request
        self.session = request.session
        carrito = self.session.get('carrito')
        if not carrito:
            carrito = self.session['carrito'] = {}
        self.carrito = carrito

        def add(self, variacion, cantidad=1):
            id = str(variacion.id)
            producto_base = variacion.producto_color.producto
            color_seleccionado = variacion.producto_color.color
            imagen_url = variacion.producto_color.imagen_principal.url
            if id not in self.carrito.keys():
                self.carrito[id] = {
                    "id": variacion.id,
                    "nombre": variacion.nombre,
                    "precio": variacion.precio,
                    "color": variacion.color_seleccionado,
                    "talle": variacion.talle,
                    "imagen": variacion.imagen_url,
                    "cantidad": cantidad,
                    "total": str(producto_base.precio * cantidad)
                }
            else:
                self.carrito[id]["cantidad"] += cantidad
                precio = float(self.carrito[id]["precio"])
                nueva_cantidad = self.carrito[id]["cantidad"]
                self.carrito[id]["total"] = self.carrito[id]["total"] = str(precio * nueva_cantidad)
            self.save()
        def save(self):
            self.session["carrito"] = self.carrito
            self.session.modified = True
