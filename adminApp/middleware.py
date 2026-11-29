from django.http import JsonResponse

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken

from rest_framework.exceptions import AuthenticationFailed


class JWTAuthenticationMiddleware:

    PUBLIC_PATHS = {
        "/api/auth/login/",
        "/api/auth/refresh/",
        "/api/auth/logout/",
    }

    def __init__(self, get_response):
        self.get_response = get_response
        self.jwt_authentication = JWTAuthentication()

    def __call__(self, request):

        path = request.path_info

        # Protect API endpoints only
        if not path.startswith("/api/"):
            return self.get_response(request)

        # Allow CORS preflight requests
        if request.method == "OPTIONS":
            return self.get_response(request)

        # Allow public authentication endpoints
        if path in self.PUBLIC_PATHS:
            return self.get_response(request)

        try:
            auth_result = self.jwt_authentication.authenticate(request)

            if auth_result is None:
                return JsonResponse(
                    {
                        "detail": "Authentication credentials were not provided."
                    },
                    status=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )

            user, token = auth_result

            request.user = user
            request.auth = token

        except (AuthenticationFailed, InvalidToken):

            return JsonResponse(
                {
                    "detail": "Invalid or expired access token."
                },
                status=401,
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Temporarily restrict business APIs to administrators
        # Staff-level permissions will be implemented later.
        if path != "/api/auth/me/" and not request.user.is_superuser:
            return JsonResponse(
                {
                    "detail": "You do not have permission to access this resource."
                },
                status=403,
            )

        return self.get_response(request)