from django.shortcuts import redirect

class RedireccionarAdminMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Si el usuario ya se logueó con éxito en Django e intenta cargar el panel /admin/
        if request.path.startswith('/admin/') and request.user.is_authenticated:
            # Si el usuario está intentando cerrar sesión, lo dejamos pasar para que no se rompa
            if not request.path.startswith('/admin/logout/'):
                return redirect('/sistema/inventario/')
        
        response = self.get_response(request)
        return response