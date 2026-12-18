import os
import requests

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()


def enviar_aviso(titulo: str, mensaje: str) -> bool:
    """Envía alerta opcional a Telegram o Discord sin interrumpir nunca el flujo del bot."""
    texto = f"{titulo}\n\n{mensaje}".strip()[:3800]
    enviado = False

    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": texto,
                    "disable_web_page_preview": True,
                },
                timeout=10,
            )
            if r.status_code == 200:
                enviado = True
        except Exception:
            pass

    if DISCORD_WEBHOOK_URL:
        try:
            r = requests.post(
                DISCORD_WEBHOOK_URL,
                json={"content": texto[:1900]},
                timeout=10,
            )
            if r.status_code in (200, 204):
                enviado = True
        except Exception:
            pass

    return enviado