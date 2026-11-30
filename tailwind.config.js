/**
 * Configuración de Tailwind para TraCoach.
 *
 * El tema (colores de marca, superficies, tipografía) está centralizado aquí.
 * Re-tematizar el producto para otro vertical es cambiar la paleta `brand`
 * y las superficies `surface`, y reconstruir el CSS.
 *
 * Marca TraCoach: el azul y el menta del icono.
 */
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './templates/**/*.html',
    './**/templates/**/*.html',
  ],
  theme: {
    extend: {
      colors: {
        // La marca son variables CSS: las de TraCoach están en static/src/input.css y
        // cada centro puede poner las suyas (Center.css_vars, en templates/base.html).
        brand: Object.fromEntries(
          [50, 100, 200, 300, 400, 500, 600, 700, 800, 900]
            .map((tone) => [tone, `rgb(var(--brand-${tone}) / <alpha-value>)`]),
        ),
        // Tema claro: fondo blanco/gris muy claro con tarjetas blancas.
        // base = fondo de app, DEFAULT = tarjetas, secondary = insets/inputs.
        surface: {
          DEFAULT: '#ffffff',    // tarjetas
          secondary: '#f3f4f6',  // inputs, insets, hovers (gray-100)
          tertiary: '#f2f5f8',   // fondo base de la app
          border: '#e5e7eb',     // borde/hairline (gray-200)
        },
        // Superficies oscuras para la barra lateral (el azul del icono).
        sidebar: {
          DEFAULT: '#0a1a2a',
          hover: '#15293f',
          border: '#1b3249',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
      },
      boxShadow: {
        soft: '0 2px 8px -2px rgba(0, 0, 0, 0.4), 0 4px 16px -4px rgba(0, 0, 0, 0.4)',
        card: '0 1px 3px rgba(0, 0, 0, 0.3), 0 1px 2px rgba(0, 0, 0, 0.4)',
        glow: '0 0 24px -6px rgb(var(--brand-500) / 0.35)',
      },
    },
  },
  plugins: [],
};
