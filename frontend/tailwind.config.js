/** @type {import('tailwindcss').Config} */

// Palette de la marque Mizan, alignée sur le site vitrine (mizan-web) :
// marine profond « ink », gris bleutés « mist », primaire turquoise, accent or.
// Les mêmes valeurs des deux côtés évitent que le produit et la vitrine
// dérivent l'un de l'autre au fil des retouches.
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Fonds sombres
        ink: {
          1000: '#02040a',
          950: '#04070f',
          900: '#070c17',
          850: '#0b1220',
          800: '#10192b',
          700: '#182339',
          600: '#24314c',
        },
        // Textes et surfaces claires
        mist: {
          50: '#f4f8fd',
          100: '#e4ecf7',
          200: '#d2ddee',
          300: '#b1bfd4',
          500: '#7b8aa4',
          600: '#5d6b83',
          700: '#44506a',
        },
        // Primaire
        brand: {
          50: '#f0fdfa',
          100: '#ccfbf1',
          200: '#99f6e4',
          300: '#5eead4',
          400: '#2dd4bf',
          500: '#14b8a6',
          600: '#0d9488',
          700: '#0f766e',
          800: '#115e59',
        },
        // Accent
        gold: {
          200: '#ffeab8',
          300: '#ffdd8a',
          400: '#ffc94a',
          500: '#f5b125',
          600: '#d2900f',
        },
        // Conservé : de nombreuses pages référencent encore `primary`.
        primary: {
          50: '#f0fdfa',
          500: '#14b8a6',
          600: '#0d9488',
          700: '#0f766e',
        },
      },
      fontFamily: {
        // Sora pour les titres, Inter pour le texte — comme la vitrine.
        display: ['Sora', 'Inter', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        card: '0 1px 2px rgba(11, 18, 32, 0.04), 0 1px 3px rgba(11, 18, 32, 0.06)',
        'card-hover': '0 4px 14px rgba(11, 18, 32, 0.10)',
      },
    },
  },
  plugins: [],
}
