from ai_hub.auth.api_key import ApiKeyAuth
from ai_hub.auth.chrome_cookie import ChromeCookieAuth
from ai_hub.auth.oauth_file import OAuthFileAuth
from ai_hub.auth.oauth_http import OAuthHttpAuth


def get_auth_handler(auth_type: str):
    handlers = {
        "chrome_cookie": ChromeCookieAuth(),
        "oauth_file": OAuthFileAuth(),
        "oauth_http": OAuthHttpAuth(),
        "api_key": ApiKeyAuth(),
    }
    if auth_type not in handlers:
        raise ValueError(f"Tipo de autenticación no soportado: {auth_type}")
    return handlers[auth_type]
