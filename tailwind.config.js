/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./templates/**/*.html",
    "./apps/**/templates/**/*.html",
    "./static/**/*.js",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Sora', 'sans-serif'],
        heading: ['Matter', 'Sora', 'sans-serif'],
        title: ['Matter', 'Sora', 'sans-serif'],
        matter: ['Matter', 'Sora', 'sans-serif'],
      },
      colors: {
        brand: {
          50: '#eff4ff',
          100: '#dbe6fe',
          200: '#bfd3fe',
          500: '#1f66fb',
          600: '#0528e3',
          700: '#031b9e',
          800: '#04104a',
          900: '#020a33',
          navy: '#0528E3',
          blue: '#0528E3',
          azure: '#1F66FB',
          gold: '#FACF07',
          red: '#991B1B',
          darkred: '#7F1D1D',
          crimson: '#A51C30',
          black: '#0F172A',
        },
        gnh: {
          blue: '#0528E3',
          azure: '#1F66FB',
          gold: '#FACF07',
          deep: '#031B9E',
          navy: '#04104A',
        },
        hospice: {
          blue: '#0528E3',
          red: '#991B1B',
          darkred: '#7F1D1D',
          black: '#0F172A',
          navy: '#031B9E',
        }
      }
    }
  },
  plugins: [],
}
