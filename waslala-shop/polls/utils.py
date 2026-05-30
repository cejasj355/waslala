import requests
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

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
            subject=f"Tu pedido #{pedido.id} está en gestión - Waslala Shop",
            body=f"Hola {pedido.nombre}, recibimos tu pedido con éxito y está siendo procesado.",
            from_email='Waslala Shop <tu-email-de-gmail@gmail.com>',
            to=[pedido.email]
        )
        mail_cliente.attach_alternative(html_content, "text/html")
        mail_cliente.send()
    except Exception as e:
        print("Error al enviar el mail al cliente:", e)
