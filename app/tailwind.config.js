/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#09090c", 900: "#0f0f14", 850: "#14141b", 800: "#1a1a23", 700: "#262631", 600: "#363643", 500: "#55556a", 400: "#8a8aa0", 300: "#b5b5c7", 200: "#dcdce6" },
        accent: { DEFAULT: "#FFD43B", soft: "#FFE58A", deep: "#E0B000" },
      },
      fontFamily: { sans: ["Inter", "Segoe UI", "system-ui", "sans-serif"] },
    },
  },
  plugins: [],
};
