import requests
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

import requests
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.core.files.base import ContentFile
from PIL import Image
from io import BytesIO
import uuid


def convertir_a_webp(archivo, calidad=80, ancho_maximo=1600):
    """
    Convierte una imagen subida por el usuario (JPG, PNG, etc.) a formato WebP,
    redimensionándola si es muy grande, para que pese mucho menos en el servidor.
    Devuelve un ContentFile listo para asignarse directamente a un ImageField.
    Si algo falla en la conversión, devuelve el archivo original sin tocar
    (mejor subir la imagen "pesada" que romper la carga del producto).
    """
    try:
        imagen = Image.open(archivo)

        # WebP no soporta el modo "P" (paleta) de forma confiable, así que normalizamos:
        # si tiene transparencia la pasamos a RGBA, si no, a RGB.
        if imagen.mode in ('RGBA', 'LA') or (imagen.mode == 'P' and 'transparency' in imagen.info):
            imagen = imagen.convert('RGBA')
        else:
            imagen = imagen.convert('RGB')

        # Redimensionamos si es más ancha que el máximo (no tiene sentido guardar
        # fotos de producto en 4000px de ancho para mostrarlas en una card de 300px)
        if imagen.width > ancho_maximo:
            ratio = ancho_maximo / float(imagen.width)
            nuevo_alto = int(imagen.height * ratio)
            imagen = imagen.resize((ancho_maximo, nuevo_alto), Image.LANCZOS)

        buffer = BytesIO()
        imagen.save(buffer, format='WEBP', quality=calidad, method=6)
        buffer.seek(0)

        nombre_nuevo = f"{uuid.uuid4()}.webp"
        return ContentFile(buffer.read(), name=nombre_nuevo)

    except Exception as e:
        print(f"Error al convertir imagen a WebP, se sube el archivo original: {e}")
        archivo.seek(0)
        return archivo


def enviar_notificaciones_pedido(pedido):
    """
    Se encarga de disparar el correo de confirmación al cliente
    y la alerta instantánea al celular del administrador.
    """
    items = pedido.items.all()
    context = {'pedido': pedido, 'items': items}
    
    # 1. Enviar Mail al Cliente
    try:
        html_content = render_to_string('polls/emails/detalle_pedido.html', context)
        
        mail_cliente = EmailMultiAlternatives(
            subject=f"Tu pedido #{pedido.id} está en gestión - Waslala Shoes",
            body=f"Hola {pedido.nombre}, recibimos tu pedido con éxito y está siendo procesado.",
            from_email='Waslala Shoes <waslalastyle@gmail.com>',
            to=[pedido.email]
        )
        mail_cliente.attach_alternative(html_content, "text/html")
        mail_cliente.send()
    except Exception as e:
        print("Error al enviar el mail al cliente:", e)