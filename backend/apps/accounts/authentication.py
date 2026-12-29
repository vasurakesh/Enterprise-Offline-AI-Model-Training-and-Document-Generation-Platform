from drf_spectacular.authentication import SessionScheme as SessionScheme_
from rest_framework import authentication


class SessionAuthentication(authentication.SessionAuthentication):
    """Session cookies with CSRF checks, answering 401 (not 403) when nobody is signed in."""

    def authenticate_header(self, request):
        return "Session"


class SessionScheme(SessionScheme_):
    """Describes the class above to the API schema generator."""

    target_class = "apps.accounts.authentication.SessionAuthentication"
