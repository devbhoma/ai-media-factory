/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#e7e1d4",
        card: "#fbf7ef",
        ink: "#1b2430",
        muted: "#5e6874",
        line: "#d9d0c1",
        accent: "#d4532b",
        sidebar: "#17202b",
        good: "#1f7a4d",
        warn: "#9a6700",
        bad: "#9f2d3a",
      },
      fontFamily: {
        sans: ["var(--font-sans)", "sans-serif"],
        display: ["var(--font-display)", "serif"],
      },
      boxShadow: {
        desk: "0 16px 40px rgba(23, 32, 43, 0.08)",
      },
    },
  },
  plugins: [],
};
