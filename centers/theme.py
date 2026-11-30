"""
Del color de marca de un centro a todos los que hacen falta.

El centro elige uno solo. De él salen los tonos de la web y de la app, ajustados
para que el texto siempre se lea (contraste AA, 4,5:1) elija el color que elija.
"""
import re

# Fondos de la app sobre los que se pinta la marca (src/constants/theme.ts).
APP_DARK_SURFACE = '#0d1e30'
APP_LIGHT_SURFACE = '#ffffff'
BLACK, WHITE = '#000000', '#ffffff'
AA = 4.5

HEX = re.compile(r'^#[0-9a-f]{6}$')


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def mix(color, other, amount):
    """`color` con `amount` (0–1) de `other`."""
    return '#' + ''.join(f'{round(a + (b - a) * amount):02x}' for a, b in zip(rgb(color), rgb(other), strict=True))


def luminance(color):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def readable(color, background, toward):
    """`color`, acercado a `toward` lo justo para leerse sobre `background`."""
    for step in range(101):
        candidate = mix(color, toward, step / 100)
        if contrast(candidate, background) >= AA:
            return candidate
    return toward


def text_on(color):
    """Blanco o un tono casi negro de la propia marca, lo que mejor se lea encima."""
    dark = mix(color, BLACK, 0.85)
    return WHITE if contrast(WHITE, color) >= contrast(dark, color) else dark


def web_scale(color):
    """Escala `brand` de Tailwind. El 600 (botones y enlaces) se lee con blanco."""
    strong = readable(color, WHITE, BLACK)
    return {
        50: mix(color, WHITE, 0.94), 100: mix(color, WHITE, 0.86), 200: mix(color, WHITE, 0.72),
        300: mix(color, WHITE, 0.5), 400: mix(color, WHITE, 0.25), 500: color, 600: strong,
        700: mix(strong, BLACK, 0.18), 800: mix(strong, BLACK, 0.34), 900: mix(strong, BLACK, 0.48),
    }


def web_css_vars(color):
    """Variables CSS de la escala, en el formato «r g b» que usa Tailwind."""
    return {f'--brand-{k}': ' '.join(map(str, rgb(v))) for k, v in web_scale(color).items()}


def app_theme(color):
    """Los colores de marca de la app en sus dos temas; None = los de TraCoach."""
    if not color:
        return None
    # La marca se lee también sobre su propio fondo suave (chips y avatares).
    dark_soft = mix(APP_DARK_SURFACE, color, 0.24)
    dark = readable(readable(color, APP_DARK_SURFACE, WHITE), dark_soft, WHITE)
    light_soft = mix(APP_LIGHT_SURFACE, color, 0.14)
    light = readable(readable(color, APP_LIGHT_SURFACE, BLACK), light_soft, BLACK)
    return {
        'dark': {'brand': dark, 'onBrand': text_on(dark), 'brandSoft': dark_soft},
        'light': {'brand': light, 'onBrand': text_on(light), 'brandSoft': light_soft},
    }
